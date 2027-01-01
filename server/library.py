"""The student's files for each class, kept so Claude never has to reread them.

Adding a file saves its text page by page, which uses no Claude usage. Claude then adds
a summary and topic list once, and these build one overview per class. Later work starts
from an overview, searches the saved text, and reads only the pages it needs.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path

import bundle as bundles
import versions
from programs import program
from search_index import SearchIndex, words
from storage import read_json, write_json

OFFICE = {".pptx", ".ppt", ".odp", ".docx", ".doc", ".odt", ".rtf"}
SLIDES = {".pptx", ".ppt", ".odp"}
IMAGES = {".png", ".jpg", ".jpeg"}
TEXT = {".txt", ".md"}
ALLOWED = {".pdf", *OFFICE, *IMAGES, *TEXT}
MAX_FILE_BYTES = 200_000_000
MAX_IMPORT_BYTES = 8_000_000_000
MAX_IMPORT_PAGES = 200_000
ORIGINAL_PDF = "source.pdf"  # The PDF a text file was made from, beside it for the student to open.
EXPORT_FORMAT = 1
EXPORT_MANIFEST = "library-export.json"
MIN_PAGE_WORDS = 12  # A page with a picture and fewer words than this is probably a scan.
TEXT_PART_CHARS = 3000
MAX_READ_PAGES = 40
OUTLINE_CHARS = 80
CONVERT_SECONDS = 180
KEEP_REPLACED_DAYS = 30  # How long a replaced file can be brought back.
UNSORTED = "Unsorted"  # Where files wait until Claude reads them and picks a topic.
FIGURE_NAME = r"\d{4,}\.(?:png|jpg|jpeg)"
DETAILS = ("class_name", "class_number", "subject", "doc_type")


class LibraryError(Exception):
    """Something to show the student, not a bug."""


def _run(command: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([program(command[0]), *command[1:]], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        raise LibraryError(f"This needs {command[0]}, which isn't installed.")
    except subprocess.TimeoutExpired:
        raise LibraryError(f"{command[0]} took too long on that file.")


def _to_pdf(original: Path, folder: Path) -> Path:
    """Office files become PDFs, so they have real page numbers and a page to link to."""
    with tempfile.TemporaryDirectory() as profile:
        # Its own profile, so this works while LibreOffice is open.
        _run(["soffice", "--headless", f"-env:UserInstallation={Path(profile).as_uri()}", "--convert-to", "pdf",
              "--outdir", str(folder), str(original)], CONVERT_SECONDS)
    made = folder / f"{original.stem}.pdf"
    if not made.exists():
        raise LibraryError(f"LibreOffice couldn't convert {original.name}.")
    view = folder / "view.pdf"
    made.replace(view)
    return view


def _pdf_pages(pdf: Path) -> list[str]:
    done = _run(["pdftotext", str(pdf), "-"], CONVERT_SECONDS)
    if done.returncode != 0:
        raise LibraryError("That PDF couldn't be read. It may be damaged or password-protected.")
    pages = done.stdout.decode(errors="replace").split("\f")
    return pages[:-1] if pages and not pages[-1].strip() else pages


def _pages_with_pictures(pdf: Path) -> set[int] | None:
    done = _run(["pdfimages", "-list", str(pdf)], 60)
    if done.returncode != 0:
        return None
    return {int(line.split()[0]) for line in done.stdout.decode(errors="replace").splitlines()[2:] if line.split()}


def _text_parts(text: str) -> list[str]:
    parts, current = [], ""
    for paragraph in re.split(r"\n\s*\n", text):
        if current and len(current) + len(paragraph) > TEXT_PART_CHARS:
            parts.append(current)
            current = ""
        current += paragraph + "\n\n"
    return [*parts, current] if current.strip() else parts or [""]


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def class_label(details: dict) -> str:
    return " ".join(part for part in (details.get("class_number", ""), details.get("class_name", "")) if part)


class Library:
    def __init__(self, data: Path):
        self.root = Path(data) / "library"
        self.lock = threading.RLock()
        self.index: SearchIndex | None = None  # Built by the first search.

    # --- Paths ---------------------------------------------------------------

    def _folder(self, file_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{12}", str(file_id)):
            raise LibraryError("That isn't a library file.")
        return self.root / "files" / file_id

    def _page_path(self, file_id: str, page: int, description: bool = False) -> Path:
        return self._folder(file_id) / "pages" / f"{page:05d}{'.desc' if description else ''}.txt"

    def get(self, file_id: str) -> dict:
        path = self._folder(file_id) / "meta.json"
        if not path.exists():
            newer = self.replaced().get(file_id)
            raise LibraryError(f"That file was replaced by {newer['name']} (file id {newer['id']}), so use that one." if newer
                               else "That file isn't in the library anymore.")
        return read_json(path, None)

    def _save(self, entry: dict) -> None:
        write_json(self._folder(entry["id"]) / "meta.json", entry)

    def all(self) -> list[dict]:
        folder = self.root / "files"
        if not folder.exists():
            return []
        found = [read_json(meta, None) for meta in folder.glob("*/meta.json")]
        return sorted(found, key=lambda entry: -entry["added_at"])

    def view_path(self, file_id: str) -> Path | None:
        """The file to show the student: the PDF if there's one, or else the original."""
        try:
            folder = self._folder(file_id)
        except LibraryError:
            return None
        if not (folder / "meta.json").exists():
            # A replaced file still opens from what cites it, until that's updated.
            folder = self._set_aside(file_id)
            if not (folder / "meta.json").exists():
                return None
        entry = read_json(folder / "meta.json", None)
        view = folder / "view.pdf"
        return view if view.exists() else folder / f"original{entry['ext']}"

    # --- The PDF a text copy came from ---------------------------------------

    def originals(self) -> list[str]:
        """The files with their original PDF beside them, replaced ones too, since old work still cites those."""
        return [path.parent.name for folder in ("files", "replaced") for path in (self.root / folder).glob(f"*/{ORIGINAL_PDF}")]

    def original_path(self, file_id: str) -> Path | None:
        try:
            places = (self._folder(file_id), self._set_aside(file_id))
        except LibraryError:
            return None
        return next((place / ORIGINAL_PDF for place in places if (place / ORIGINAL_PDF).is_file()), None)

    def attach_original(self, source: Path, file_id: str, name: str) -> dict:
        """Keeps a PDF beside the text copy Claude reads. source is moved in, and Claude never reads it."""
        entry = self.get(file_id)
        if entry["ext"] not in TEXT:
            raise LibraryError(f"{entry['name']} isn't a text copy, so it opens as it is.")
        if Path(name).suffix.lower() != ".pdf":
            raise LibraryError("Choose a PDF.")
        pages = len(_pdf_pages(source))
        shutil.move(str(source), self._folder(file_id) / ORIGINAL_PDF)
        return {**entry, "attached": True, "original_pages": pages, "pages_differ": entry["unit"] == "page" and pages != entry["pages"]}

    def remove_original(self, file_id: str) -> None:
        (self._folder(file_id) / ORIGINAL_PDF).unlink(missing_ok=True)

    def _text_copy(self, names: set[str], details: dict, count) -> dict | None:
        """The text file here that a PDF is the original of, if its name says so and its pages agree."""
        label, same, close = class_label(details), [], []
        for entry in self.all():
            if entry["ext"] not in TEXT or label not in (class_label(entry), UNSORTED):
                continue
            pairs = [(name, known) for name in names for known in {entry["name"], entry.get("uploaded_as") or entry["name"]}]
            if any(versions.same_document(*pair) for pair in pairs):
                same.append(entry)
            elif entry["unit"] == "page" and any(versions.mentions(*pair) for pair in pairs):
                close.append(entry)
        found = same or close
        if len(found) != 1 or (found[0]["unit"] == "page" and count() != found[0]["pages"]):
            return None
        return found[0]

    def join(self, file_id: str) -> dict | None:
        """A PDF that came in as a file of its own goes beside its text copy, once its name or topic shows
        which that is. It's set aside like a replaced file, so Bring back undoes it, and then it stays apart."""
        with self.lock:
            pdf = self.get(file_id)
            if pdf["ext"] != ".pdf" or pdf.get("own"):
                return None
            copy = self._text_copy({pdf["name"], pdf.get("uploaded_as") or pdf["name"]}, pdf, lambda: pdf["pages"])
            if not copy:
                return None
            beside = self._folder(copy["id"]) / ORIGINAL_PDF
            if not beside.is_file():
                shutil.copyfile(self._folder(file_id) / "original.pdf", beside)
            self._replace([pdf], copy)
            return copy

    def join_all(self) -> int:
        return sum(self.join(entry["id"]) is not None for entry in self.all() if entry["ext"] == ".pdf")

    # --- Adding --------------------------------------------------------------

    @staticmethod
    def _clean_details(details: dict) -> dict:
        clean = {key: str(details.get(key) or "").strip() for key in DETAILS}
        if not clean["class_name"] and not clean["class_number"]:
            raise LibraryError("Give the topic a name.")
        return clean

    def add(self, source: Path, name: str, details: dict, bundle=None, at: str = "", batch: str = "") -> dict:
        """source is moved in. A file already in that class is reported, not stored twice. One that came
        in a bundle says where it was in it, and brings the pictures its text shows. A new version of a
        file that's here takes its place, and batch names what was added together, which never does that
        to each other."""
        clean = self._clean_details(details)
        name = Path(str(name).replace("\\", "/")).name or "file"
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED:
            raise LibraryError(f"{name}: {ext or 'this type'} isn't supported. Use PDF, Word, PowerPoint, an image or a text file.")
        size = source.stat().st_size
        if size == 0:
            raise LibraryError(f"{name} is empty.")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        folder_in = Path(at).parent.as_posix()[:300] if "/" in at else ""
        with self.lock:
            old = []
            for entry in self.all():
                # Claude may have filed an earlier copy anywhere, so an unsorted one is looked for everywhere.
                if entry["sha256"] == digest and class_label(clean) in (class_label(entry), UNSORTED):
                    if not self._says_more(source, ext, entry, bundle, at):
                        return {**entry, "duplicate": True}
                    old = [entry]
            copy = self._text_copy({name}, clean, lambda: len(_pdf_pages(source))) if ext == ".pdf" else None
            if copy:
                return self.attach_original(source, copy["id"], name)
            old = old or self._older_versions(name, clean, folder_in, batch)
        if old and class_label(clean) == UNSORTED:
            clean = {key: old[0][key] for key in DETAILS}  # It goes where the one it replaces was filed.
        label = class_label(clean)
        file_id = uuid.uuid4().hex[:12]
        folder = self._folder(file_id)
        (folder / "pages").mkdir(parents=True)
        try:
            original = folder / f"original{ext}"
            shutil.move(str(source), original)
            pages, needs_reading, unit = self._extract(original, ext, folder)
            figures = self._attach(pages, bundle, at, folder) if bundle and ext in TEXT else []
            for number, text in enumerate(pages, 1):
                self._page_path(file_id, number).write_text(text)
            entry = {
                "id": file_id, "name": name, "ext": ext, "sha256": digest, "size": size, "added_at": time.time(), **clean,
                "unit": unit, "pages": len(pages),
                "needs_reading": needs_reading, "summary": "", "topics": [], "indexed_at": None,
                **({"folder": folder_in} if folder_in else {}), **({"batch": batch} if batch else {}), **({"figures": len(figures)} if figures else {}),
            }
            self._save(entry)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        replaced = self._replace(old, entry)
        self._write_overview(label)
        return {**entry, **({"replaced": replaced} if replaced else {})}

    # --- New versions --------------------------------------------------------

    def _set_aside(self, file_id: str) -> Path:
        return self.root / "replaced" / self._folder(file_id).name

    def replaced(self) -> dict[str, dict]:
        """Each replaced file's id, and the file that took its place."""
        return {old["id"]: entry for entry in self.all() for old in entry.get("replaces") or []}

    @staticmethod
    def _says_more(source: Path, ext: str, entry: dict, bundle, at: str) -> bool:
        """The same text can be worth adding again: with its pictures, or once its page marks are understood."""
        if ext not in TEXT:
            return False
        text = source.read_text(errors="replace")
        if entry["unit"] == "part" and bundles.marked_pages(text):
            return True
        if not bundle:
            return False
        found = bundles.Figures(at, {name for name in bundle.sizes if Path(name).suffix.lower() in IMAGES})
        found.page(text, 1)
        return len(found.shown) > 0 and not entry.get("figures")

    def _older_versions(self, name: str, details: dict, folder: str, batch: str, skip: str = "") -> list[dict]:
        """What a file with this name replaces. An edition that's older than what's here is refused."""
        label, found = class_label(details), []
        if Path(name).suffix.lower() in IMAGES:
            return []  # Cameras and scanners reuse names.
        for entry in self.all():
            if entry["id"] == skip or entry["ext"] in IMAGES or (batch and entry.get("batch") == batch):
                continue
            known = dict.fromkeys((entry["name"], entry.get("uploaded_as") or entry["name"]))
            how = next(filter(None, (versions.compare(name, each) for each in known)), "")
            # Under Unsorted nothing says which topic a plain name belongs to, but a standard's number is enough.
            filed = class_label(entry) == label != UNSORTED or (label == UNSORTED and versions.designation(Path(name).stem))
            if not how or not filed or (how == "same" and folder and entry.get("folder") and folder != entry["folder"]):
                continue
            if how == "older":
                if skip:
                    return []
                raise LibraryError(f"{name}: you already have a newer version, {entry['name']}, so this one was left out. "
                                   "To keep both, add it under a different topic.")
            found.append(entry)
        if label == UNSORTED and len({class_label(entry) for entry in found}) > 1:
            return []  # It could belong to either topic, so that waits until Claude files it.
        return found

    def _replace(self, old: list[dict], entry: dict) -> list[str]:
        """Takes the old files out of the library. They're set aside for a while, so this can be undone."""
        if not old:
            return []
        with self.lock:
            # Pictures once added one by one are part of the new file now, if they're exactly the same.
            inside = {hashlib.sha256(path.read_bytes()).hexdigest() for path in (self._folder(entry["id"]) / "figures").glob("*")}
            labels = {class_label(gone) for gone in old}
            old = old + [e for e in self.all() if e["ext"] in IMAGES and e["sha256"] in inside and class_label(e) in labels]
            entry["replaces"] = list(entry.get("replaces") or [])
            for gone in old:
                entry["replaces"] += [*(gone.get("replaces") or []), {"id": gone["id"], "name": gone["name"], "at": time.time()}]
                kept = self._folder(gone["id"]) / ORIGINAL_PDF
                if kept.is_file() and entry["ext"] in TEXT and versions.same_document(f"{Path(gone['name']).stem}.pdf", entry["name"]):
                    shutil.copyfile(kept, self._folder(entry["id"]) / ORIGINAL_PDF)
                self._set_aside(gone["id"]).parent.mkdir(exist_ok=True)
                self._folder(gone["id"]).rename(self._set_aside(gone["id"]))
            self._save(entry)
            for label in labels:
                self._write_overview(label)
        return [gone["name"] for gone in old]

    def settle(self, file_id: str) -> list[str]:
        """Once Claude has filed an unsorted file, the older versions under that topic can be told."""
        with self.lock:
            entry = self.get(file_id)
            old = self._older_versions(entry.get("uploaded_as") or entry["name"], entry, entry.get("folder", ""), entry.get("batch", ""), file_id)
            return self._replace([e for e in old if e["added_at"] < entry["added_at"]], entry)

    def can_undo(self, entry: dict) -> list[str]:
        return [old["name"] for old in entry.get("replaces") or [] if (self._set_aside(old["id"]) / "meta.json").exists()]

    def undo_replace(self, file_id: str) -> None:
        """Brings back what a file replaced, beside it."""
        with self.lock:
            entry = self.get(file_id)
            if not self.can_undo(entry):
                raise LibraryError("The replaced files have been deleted since, so they can't be brought back.")
            kept, labels = [], set()
            for old in entry["replaces"]:
                aside = self._set_aside(old["id"])
                if (aside / "meta.json").exists():
                    aside.rename(self._folder(old["id"]))
                    back = self.get(old["id"])
                    if back["ext"] == ".pdf" and entry["ext"] in TEXT:
                        self._save({**back, "own": True})
                    labels.add(class_label(back))
                else:
                    kept.append(old)
            entry["replaces"] = kept
            self._save(entry)
            for label in labels:
                self._write_overview(label)

    def purge(self, used: set[str]) -> None:
        """Deletes what was replaced a while ago, unless something still cites it."""
        since = {old["id"]: old["at"] for entry in self.all() for old in entry.get("replaces") or []}
        for file_id, at in since.items():
            if file_id not in used and time.time() - at > KEEP_REPLACED_DAYS * 86400:
                shutil.rmtree(self._set_aside(file_id), ignore_errors=True)

    @staticmethod
    def _extract(original: Path, ext: str, folder: Path) -> tuple[list[str], list[int], str]:
        """The text of each page, the pages that are only pictures, and what this kind of file calls a page."""
        if ext in IMAGES:
            return [""], [1], "page"
        if ext in TEXT:
            text = original.read_text(errors="replace")
            marked = bundles.marked_pages(text)
            return (marked, [], "page") if marked else (_text_parts(text), [], "part")
        pdf = _to_pdf(original, folder) if ext in OFFICE else original
        pages = _pdf_pages(pdf)
        pictures = _pages_with_pictures(pdf)
        # With no way to see pictures, a nearly empty page still might be a scan.
        return pages, [number for number, text in enumerate(pages, 1) if len(_words(text)) < MIN_PAGE_WORDS
                       and (pictures is None or number in pictures)], "slide" if ext in SLIDES else "page"

    def _attach(self, pages: list[str], bundle, at: str, folder: Path) -> list[dict]:
        """Keeps the pictures a text file shows beside it, and leaves each one's caption in the text."""
        found = bundles.Figures(at, {name for name in bundle.sizes if Path(name).suffix.lower() in IMAGES})
        for number, text in enumerate(pages, 1):
            pages[number - 1] = found.page(text, number)
        if found.names:
            (folder / "figures").mkdir()
            for source, name in found.names.items():
                bundle.copy(source, folder / "figures" / name)
            write_json(folder / "figures.json", found.shown)
        return found.shown

    def add_bundle(self, bundle, details: dict) -> dict:
        """Every document in a zip or folder, as a file of its own. What can't be used is reported
        and doesn't stop the rest."""
        self._clean_details(details)
        if len(bundle.sizes) > bundles.MAX_FILES:
            raise LibraryError(f"That has {len(bundle.sizes)} files, and the most at once is {bundles.MAX_FILES}. Add it in smaller pieces.")
        if sum(bundle.sizes.values()) > MAX_IMPORT_BYTES:
            raise LibraryError("That's too large to unpack.")
        self.root.mkdir(parents=True, exist_ok=True)
        added, duplicates, skipped, replaced, originals, unused, batch = [], [], [], [], [], 0, uuid.uuid4().hex[:12]
        # Text first, so a PDF that comes with its text copy finds it here.
        kinds = {name: Path(name).suffix.lower() for name in sorted(bundle.sizes, key=lambda n: (Path(n).suffix.lower() not in TEXT, n))}
        pictures = {name for name, ext in kinds.items() if ext in IMAGES}
        shown: set[str] = set()

        def take(name: str) -> None:
            base = Path(name).name
            if bundle.sizes[name] > MAX_FILE_BYTES:
                skipped.append({"name": base, "why": f"over {MAX_FILE_BYTES // 1_000_000} MB"})
                return
            handle, temporary = tempfile.mkstemp(dir=self.root.parent, prefix="upload", suffix=".tmp")
            os.close(handle)
            try:
                bundle.copy(name, Path(temporary))
                if kinds[name] in TEXT:
                    # Noted even if this document turns out to be here already, so its pictures aren't added alone.
                    links = bundles.Figures(name, pictures)
                    links.page(Path(temporary).read_text(errors="replace"), 1)
                    shown.update(links.names)
                entry = self.add(Path(temporary), base, details, bundle, name, batch)
                if entry.get("duplicate"):
                    duplicates.append(base)
                elif entry.get("attached"):
                    originals.append(base)
                else:
                    replaced.extend({"name": gone, "by": base} for gone in entry.get("replaced") or [])
                    added.append({key: entry.get(key, 0) for key in ("id", "name", "pages", "unit", "figures")})
            except (LibraryError, bundles.BundleError) as reason:
                skipped.append({"name": base, "why": str(reason).removeprefix(f"{base}: ")})
            finally:
                Path(temporary).unlink(missing_ok=True)

        for name, ext in kinds.items():
            if ext in ALLOWED and ext not in IMAGES:
                take(name)
            elif ext not in IMAGES:
                skipped.append({"name": Path(name).name, "why": f"{ext or 'this type'} isn't supported"})
        beside = {Path(name).parent for name in shown}
        for name in sorted(pictures - shown):
            if Path(name).parent in beside:
                unused += 1  # In a document's picture folder, but the document never shows it.
            else:
                take(name)
        return {"bundle": True, "added": added, "duplicates": duplicates, "skipped": skipped, "replaced": replaced, "originals": originals, "pictures_not_used": unused}

    def add_packed(self, path: Path, details: dict, folder: bool) -> dict:
        """What the page sent: a folder, a library export, or any other zip."""
        try:
            bundle = bundles.FolderBundle(path) if folder else bundles.ZipBundle(path)
        except bundles.BundleError as reason:
            raise LibraryError(str(reason))
        try:
            return self.import_zip(path) if EXPORT_MANIFEST in bundle.sizes and not folder else self.add_bundle(bundle, details)
        finally:
            bundle.close()

    def figures(self, file_id: str) -> list[dict]:
        """The pictures kept with a file: which page shows each one, its caption, and where it is."""
        folder = self._folder(file_id)
        return [{**figure, "path": str(folder / "figures" / figure["file"])} for figure in read_json(folder / "figures.json", [])]

    # --- Moving files between libraries ---------------------------------------

    def copy_from(self, other: Library, label: str) -> int:
        """Copies another library's files on one topic. Each copy gets an id of its own, so the two can't be confused."""
        copied = 0
        with self.lock:
            here = {entry["sha256"]: entry["id"] for entry in self.all() if class_label(entry) == label}
            for entry in other.all():
                if class_label(entry) != label:
                    continue
                if entry["sha256"] in here:
                    # Copied earlier, but its original PDF may have been added since.
                    beside, pdf = self._folder(here[entry["sha256"]]) / ORIGINAL_PDF, other._folder(entry["id"]) / ORIGINAL_PDF
                    if pdf.is_file() and not beside.is_file():
                        shutil.copyfile(pdf, beside)
                        copied += 1
                    continue
                file_id = uuid.uuid4().hex[:12]
                shutil.copytree(other._folder(entry["id"]), self._folder(file_id))
                self._save({**{key: value for key, value in entry.items() if key not in ("replaces", "own")}, "id": file_id})
                copied += 1
            if copied:
                self._write_overview(label)
        return copied

    def export(self, file_ids: list[str]) -> str:
        """A zip of these files and their saved text and index. Returns its one-time name."""
        entries = [self.get(file_id) for file_id in file_ids]
        if not entries:
            raise LibraryError("There's nothing to export. Check your filters.")
        folder = self.root / "exports"
        shutil.rmtree(folder, ignore_errors=True)  # Anything left from an unfinished download.
        folder.mkdir(parents=True)
        name = f"{uuid.uuid4().hex}.zip"
        with zipfile.ZipFile(folder / name, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            archive.writestr(EXPORT_MANIFEST, json.dumps({"format": EXPORT_FORMAT, "files": entries}, indent=1))
            for entry in entries:
                source = self._folder(entry["id"])
                for path in sorted(source.rglob("*")):
                    if path.is_file() and path.name != "meta.json":
                        archive.write(path, f"files/{entry['id']}/{path.relative_to(source).as_posix()}")
        return name

    def export_path(self, name: str) -> Path | None:
        if not re.fullmatch(r"[0-9a-f]{32}\.zip", name):
            return None
        path = self.root / "exports" / name
        return path if path.is_file() else None

    @staticmethod
    def _imported_entry(raw: dict) -> tuple[dict, str]:
        """Only known fields of the expected kinds, since the zip came from somewhere else."""
        if not isinstance(raw, dict):
            raise LibraryError("That isn't a library export.")
        ext = str(raw.get("ext", "")).lower()
        pages = raw.get("pages")
        if ext not in ALLOWED or not isinstance(pages, int) or not 1 <= pages <= MAX_IMPORT_PAGES:
            raise LibraryError("That export has a file this library can't use.")
        details = {key: str(raw.get(key) or "").strip()[:200] for key in DETAILS}
        if not details["class_name"] and not details["class_number"]:
            raise LibraryError("That export has a file with no class.")
        unit = raw.get("unit") if raw.get("unit") in ("page", "slide", "part") else "page"
        reading = [page for page in raw.get("needs_reading") or [] if isinstance(page, int) and 1 <= page <= pages]
        topics = [{"topic": str(topic.get("topic", ""))[:300], "pages": str(topic.get("pages", ""))[:60]}
                  for topic in raw.get("topics") or [] if isinstance(topic, dict)]
        indexed = raw.get("indexed_at") if isinstance(raw.get("indexed_at"), (int, float)) else None
        return {"name": Path(str(raw.get("name") or f"file{ext}").replace("\\", "/")).name[:200] or f"file{ext}", "ext": ext, **details,
                "unit": unit, "pages": pages, "needs_reading": reading, "summary": str(raw.get("summary") or "")[:5000],
                "topics": topics, "indexed_at": indexed,
                **({"folder": str(raw["folder"])[:300]} if raw.get("folder") else {})}, str(raw.get("id", ""))

    def import_zip(self, source: Path) -> dict:
        """Nothing in the zip chooses where anything is written. Each name is matched, then built here."""
        try:
            archive = zipfile.ZipFile(source)
        except zipfile.BadZipFile:
            raise LibraryError("That isn't a library export. Choose a .zip made with Export.")
        added, skipped, failed = [], [], []
        with archive:
            sizes = {info.filename: info.file_size for info in archive.infolist()}
            if sum(sizes.values()) > MAX_IMPORT_BYTES:
                raise LibraryError("That export is too large to unpack.")
            try:
                manifest = json.loads(archive.read(EXPORT_MANIFEST))
            except (KeyError, ValueError):
                raise LibraryError("That isn't a library export. Choose a .zip made with Export.")
            if not isinstance(manifest, dict) or manifest.get("format") != EXPORT_FORMAT or not isinstance(manifest.get("files"), list):
                raise LibraryError("That export is from a version this library can't read.")
            for raw in manifest["files"]:
                try:
                    entry = self._import_one(archive, sizes, raw)
                    (skipped if entry.get("duplicate") else added).append(entry["name"])
                except LibraryError as reason:
                    failed.append(str(reason))
        return {"added": added, "skipped": skipped, "failed": failed}

    def _import_one(self, archive: zipfile.ZipFile, sizes: dict, raw: dict) -> dict:
        entry, old_id = self._imported_entry(raw)
        prefix = f"files/{old_id}/"
        original = f"{prefix}original{entry['ext']}"
        if not re.fullmatch(r"[0-9a-f]{12}", old_id) or original not in sizes or sizes[original] > MAX_FILE_BYTES:
            raise LibraryError(f"{entry['name']}: this file is missing from the export.")
        digest = hashlib.sha256()
        with archive.open(original) as data:
            for chunk in iter(lambda: data.read(1_048_576), b""):
                digest.update(chunk)
        entry["sha256"] = digest.hexdigest()
        label = class_label(entry)
        with self.lock:
            for existing in self.all():
                if existing["sha256"] == entry["sha256"] and class_label(existing) == label:
                    return {**existing, "duplicate": True}
            # Keeping the id means source links still work when restoring your own export.
            file_id = old_id if not self._folder(old_id).exists() else uuid.uuid4().hex[:12]
            folder = self._folder(file_id)
            (folder / "pages").mkdir(parents=True)
            try:
                wanted = {original: f"original{entry['ext']}"}
                if entry["ext"] in OFFICE and f"{prefix}view.pdf" in sizes:
                    wanted[f"{prefix}view.pdf"] = "view.pdf"
                if entry["ext"] in TEXT and sizes.get(f"{prefix}{ORIGINAL_PDF}", MAX_FILE_BYTES + 1) <= MAX_FILE_BYTES:
                    wanted[f"{prefix}{ORIGINAL_PDF}"] = ORIGINAL_PDF
                for name in sizes:
                    match = re.fullmatch(re.escape(prefix) + r"pages/(\d{5})(\.desc)?\.txt", name)
                    if match and 1 <= int(match.group(1)) <= entry["pages"]:
                        wanted[name] = f"pages/{match.group(1)}{match.group(2) or ''}.txt"
                figures = self._imported_figures(archive, sizes, prefix, entry["pages"])
                if figures:
                    (folder / "figures").mkdir()
                    wanted.update({f"{prefix}figures/{figure['file']}": f"figures/{figure['file']}" for figure in figures})
                    write_json(folder / "figures.json", figures)
                    entry["figures"] = len(figures)
                for name, target in wanted.items():
                    with archive.open(name) as data, open(folder / target, "wb") as out:
                        shutil.copyfileobj(data, out)
                entry.update({"id": file_id, "added_at": time.time(), "size": sizes[original]})
                self._save(entry)
            except Exception:
                shutil.rmtree(folder, ignore_errors=True)
                raise
            self._write_overview(label)
        return entry

    @staticmethod
    def _imported_figures(archive: zipfile.ZipFile, sizes: dict, prefix: str, pages: int) -> list[dict]:
        """Only pictures that are really in the zip, under the names this library gives them."""
        try:
            listed = json.loads(archive.read(f"{prefix}figures.json"))
        except (KeyError, ValueError):
            return []
        return [{"file": figure["file"], "page": figure["page"], "caption": str(figure.get("caption") or "")[:300]}
                for figure in (listed if isinstance(listed, list) else [])
                if isinstance(figure, dict) and isinstance(figure.get("page"), int) and 1 <= figure["page"] <= pages
                and re.fullmatch(FIGURE_NAME, str(figure.get("file"))) and f"{prefix}figures/{figure['file']}" in sizes]

    def update(self, file_id: str, details: dict) -> dict:
        with self.lock:
            entry = self.get(file_id)
            before = class_label(entry)
            entry.update(self._clean_details(details))
            self._save(entry)
            for label in {before, class_label(entry)}:
                self._write_overview(label)
        return entry

    def delete(self, file_id: str) -> None:
        with self.lock:
            entry = self.get(file_id)
            shutil.rmtree(self._folder(file_id))
            self._write_overview(class_label(entry))

    # --- For Claude ----------------------------------------------------------

    def in_class(self, class_name: str) -> list[dict]:
        return self._files_in(class_name) if class_name.strip() else []

    def _files_in(self, class_name: str = "", file_id: str = "") -> list[dict]:
        if file_id:
            return [self.get(file_id)]
        wanted = _slug(class_name)
        return [entry for entry in self.all() if not wanted or wanted in (_slug(class_label(entry)), _slug(entry["class_name"]), _slug(entry["class_number"]))]

    def _page_text(self, file_id: str, page: int) -> str:
        text = self._page_path(file_id, page).read_text() if self._page_path(file_id, page).exists() else ""
        description = self._page_path(file_id, page, True)
        if description.exists():
            text += f"\n[Claude's description of this page's picture or handwriting]\n{description.read_text()}"
        return text

    def stored_text(self, file_id: str, page: int) -> str:
        """Only the file's own words, so a citation can't be checked against Claude's notes."""
        path = self._page_path(file_id, page)
        return path.read_text() if path.exists() else ""

    def outline(self, file_id: str) -> list[dict]:
        """The first line of each page. On slides that's the title, at almost no cost."""
        lines = []
        for page in range(1, self.get(file_id)["pages"] + 1):
            text = self.stored_text(file_id, page)
            filled = [line.strip() for line in text.splitlines() if line.strip()]
            first = next((line for line in filled if not line.startswith("[Figure:")), filled[0] if filled else "")
            lines.append({"page": page, "first_line": first[:OUTLINE_CHARS]})
        return lines

    def read(self, file_id: str, pages: list[int]) -> dict:
        """With no pages named, a short file comes back whole; a long one says to choose."""
        entry = self.get(file_id)
        unit = entry["unit"]
        if not pages:
            if entry["pages"] > MAX_READ_PAGES:
                raise LibraryError(f"{entry['name']} has {entry['pages']} {unit}s, more than the {MAX_READ_PAGES} that can be read at once. "
                                   "Name the pages you need, or use outline or search first.")
            pages = list(range(1, entry["pages"] + 1))
        wanted = sorted({int(page) for page in pages if 1 <= int(page) <= entry["pages"]})
        if not wanted:
            raise LibraryError(f"None of those are in {entry['name']}, which has {unit}s 1 to {entry['pages']}.")
        if len(wanted) > MAX_READ_PAGES:
            raise LibraryError(f"That's {len(wanted)} pages, and the limit is {MAX_READ_PAGES} at a time. Search for what you need first.")
        unread = self._unread(entry)
        shown: dict[int, list[dict]] = {}
        for figure in self.figures(file_id) if entry.get("figures") else []:
            shown.setdefault(figure["page"], []).append({"caption": figure["caption"], "path_for_read_tool": figure["path"]})
        return {"file": file_id, "name": entry["name"], "unit": entry["unit"],
                "pages": [{"page": page, "text": self._page_text(file_id, page), "picture_not_read_yet": page in unread,
                           **({"figures": shown[page]} if page in shown else {})} for page in wanted]}

    def _unread(self, entry: dict) -> list[int]:
        return [page for page in entry["needs_reading"] if not self._page_path(entry["id"], page, True).exists()]

    def search(self, query: str, class_name: str = "", file_id: str = "", limit: int = 30, narrow: bool = False) -> dict:
        """The pages that fit the words best, whether or not they have them all. With narrow, only
        the pages with every word when there are any, for someone looking through a list."""
        if not words(query):
            raise LibraryError("Give some words to search for.")
        with self.lock:
            entries = {entry["id"]: entry for entry in self._files_in(class_name, file_id)}
            try:
                self.index = self.index or SearchIndex()
                self.index.refresh(self.all(), self._folder, self._page_text)
                found = self.index.find(query, set(entries))
            except sqlite3.OperationalError as problem:
                self.index = None
                raise LibraryError(f"The library search couldn't run, because this Python's SQLite said: {problem}")
        full = [hit for hit in found if hit["all_words"]]
        if narrow and full:
            found = full
        return {"total": len(found), "with_every_word": len(full), "hits": [
            {"file": hit["file"], "name": entries[hit["file"]]["name"], "class": class_label(entries[hit["file"]]),
             "unit": entries[hit["file"]]["unit"], "page": hit["page"], "every_word": hit["all_words"],
             "snippet": hit["snippet"]}
            for hit in found[:limit]]}

    def save_index(self, file_id: str, summary: str, topics: list[dict], descriptions: list[dict], name: str = "") -> dict:
        if not str(summary or "").strip():
            raise LibraryError("Give the file a short summary.")
        with self.lock:
            entry = self.get(file_id)
            if str(name or "").strip():
                # A later version arrives under the name this one had, so that's kept too.
                entry.setdefault("uploaded_as", entry["name"])
                entry["name"] = self._clean_name(str(name), entry["ext"])
            for item in descriptions or []:
                page = int(item["page"])
                if not 1 <= page <= entry["pages"]:
                    raise LibraryError(f"{entry['name']} has no page {page}.")
                self._page_path(file_id, page, True).write_text(str(item["text"]))
            entry.update({"summary": str(summary).strip(), "indexed_at": time.time(),
                          "topics": [{"topic": str(t["topic"]), "pages": str(t.get("pages", ""))} for t in topics or []]})
            self._save(entry)
            self._write_overview(class_label(entry))
        return {"file": file_id, "name": entry["name"], "indexed": True, "pictures_not_read_yet": self._unread(entry), "overview": class_label(entry)}

    @staticmethod
    def _clean_name(name: str, ext: str) -> str:
        """A name that says what the file is, keeping its extension so it still opens."""
        name = " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name).split())[:180].strip()
        if not name:
            raise LibraryError("Give the file a name.")
        return name if name.lower().endswith(ext.lower()) else name + ext

    def pending(self, entries: list[dict] | None = None) -> list[dict]:
        """What still needs indexing, and how to see any pictures that need reading."""
        out = []
        for entry in entries if entries is not None else self.all():
            unread = self._unread(entry)
            if entry["indexed_at"] and not unread:
                continue
            view = self.view_path(entry["id"])
            out.append({"file": entry["id"], "name": entry["name"], "class": class_label(entry), "doc_type": entry["doc_type"],
                        "unit": entry["unit"], "pages": entry["pages"], "pictures_to_read": unread, "path_for_read_tool": str(view),
                        **{key: entry[key] for key in ("folder", "figures") if entry.get(key)}})
        return out

    # --- The overview Claude reads first -------------------------------------

    def _overview_path(self, label: str) -> Path:
        return self.root / "classes" / f"{_slug(label) or 'unnamed'}.md"

    def _write_overview(self, label: str) -> None:
        """Rebuilt from each file's index, so it can't drift from what's stored."""
        entries = [entry for entry in self.all() if class_label(entry) == label]
        path = self._overview_path(label)
        if not entries:
            path.unlink(missing_ok=True)
            return
        lines = [f"# {label}", f"Subject: {entries[0]['subject'] or 'not given'}", ""]
        for entry in sorted(entries, key=lambda item: item["name"].lower()):
            kind = entry["doc_type"] or entry["ext"].lstrip(".")
            lines.append(f"## {entry['name']} [{entry['id']}] {kind}, {entry['pages']} {entry['unit']}s")
            if entry["indexed_at"]:
                lines.append(entry["summary"])
                lines.extend(f"- {topic['topic']}: {entry['unit']}s {topic['pages']}" if topic["pages"] else f"- {topic['topic']}" for topic in entry["topics"])
            else:
                lines.append("Not indexed yet. Search it, or use its outline.")
            unread = self._unread(entry)
            if unread:
                lines.append(f"Pictures not read yet on {entry['unit']}s: {', '.join(map(str, unread))}")
            lines.append("")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines))

    def overview(self, class_name: str = "") -> dict:
        """One class's overview, or a short list of the classes when none is named."""
        if class_name:
            entries = self._files_in(class_name)
            labels = {class_label(entry) for entry in entries}
            if not labels:
                return {"classes": self._class_list(), "note": f"No class matches {class_name!r}."}
            return {"overviews": {label: self._overview_path(label).read_text() for label in sorted(labels)}}
        return {"classes": self._class_list()}

    def _class_list(self) -> list[dict]:
        classes: dict[str, dict] = {}
        for entry in self.all():
            label = class_label(entry)
            slot = classes.setdefault(label, {"class": label, "subject": entry["subject"], "files": 0, "pages": 0, "not_indexed": 0})
            slot["files"] += 1
            slot["pages"] += entry["pages"]
            slot["not_indexed"] += not entry["indexed_at"]
        return sorted(classes.values(), key=lambda slot: slot["class"].lower())
