"""Zips and folders of documents: what becomes a file, what stays with one, and what is refused."""
import json
import zipfile

import pytest

import bundle
from library import EXPORT_MANIFEST, Library, LibraryError

UNSORTED = {"class_name": "Unsorted", "doc_type": "Other"}
PNG = b"\x89PNG picture "
STANDARD = """<!-- Source: made up. Each page starts with a marker. -->
<!-- PDF page 1 -->

![Cover](figures/cover.png)

A made-up standard about flanges

<!-- PDF page 3 | printed page 1 -->

![Figure 1-1 A Flange (Top View)](figures/Figure_1-1_(top).png)

Every flange shall be flat within the stated tolerance zone.
"""
NOTES = "My notes on bolts, kept as plain words without any page marks at all."


@pytest.fixture
def library(tmp_path):
    return Library(tmp_path / "data")


def tree(**more):
    return {"Standards/A/A.md": STANDARD.encode(), "Standards/A/figures/cover.png": PNG + b"1",
            "Standards/A/figures/Figure_1-1_(top).png": PNG + b"2", "Standards/A/figures/spare.png": PNG + b"3",
            "Standards/notes.txt": NOTES.encode(), "Standards/board.jpg": PNG + b"4",
            "Standards/setup.exe": b"MZ", "Standards/.hidden/x.md": b"no", "__MACOSX/Standards/A.md": b"no", **more}


def zipped(tmp_path, files):
    path = tmp_path / "in.zip"
    with zipfile.ZipFile(path, "w") as out:
        for name, data in files.items():
            out.writestr(name, data)
    return path


def packed(tmp_path, files):
    path = tmp_path / "in.folder"
    path.write_bytes(json.dumps([[n, len(d)] for n, d in files.items()]).encode() + b"\n" + b"".join(files.values()))
    return path


@pytest.fixture(params=["zip", "folder"])
def add(request, library, tmp_path):
    make = zipped if request.param == "zip" else packed
    return lambda files, details=UNSORTED: library.add_packed(make(tmp_path, files), details, request.param == "folder")


def named(library, name):
    return next(entry for entry in library.all() if entry["name"] == name)


def test_each_document_is_a_file_and_its_pictures_stay_with_it(library, add):
    done = add(tree())
    assert sorted(f["name"] for f in done["added"]) == ["A.md", "board.jpg", "notes.txt"] and done["pictures_not_used"] == 1
    assert done["skipped"] == [{"name": "setup.exe", "why": ".exe isn't supported"}] and done["duplicates"] == []
    entry = named(library, "A.md")
    assert (entry["unit"], entry["pages"], entry["figures"], entry["folder"]) == ("page", 3, 2, "Standards/A")
    assert entry["needs_reading"] == [] and named(library, "board.jpg")["needs_reading"] == [1]
    shown = library.figures(entry["id"])
    assert [(f["page"], f["caption"]) for f in shown] == [(1, "Cover"), (3, "Figure 1-1 A Flange (Top View)")]
    assert [open(f["path"], "rb").read() for f in shown] == [PNG + b"1", PNG + b"2"]
    assert not list((library.root.parent).glob("*.tmp")), "nothing temporary is left"


def test_page_marks_give_real_page_numbers_and_captions_stay_in_the_text(library, add):
    add(tree())
    entry = named(library, "A.md")
    first, blank, third = library.read(entry["id"], [])["pages"]
    assert "[Figure: Figure 1-1 A Flange (Top View)]" in third["text"] and "<!--" not in third["text"] and "figures/" not in third["text"]
    assert third["figures"][0]["path_for_read_tool"].endswith("0002.png") and "figures" not in blank and blank["text"].strip() == ""
    assert library.outline(entry["id"])[0]["first_line"] == "A made-up standard about flanges", "a caption isn't a title"
    assert library.search("flange top view")["hits"][0]["page"] == 3
    waiting = {item["name"]: item for item in library.pending()}
    assert waiting["A.md"]["figures"] == 2 and waiting["A.md"]["folder"] == "Standards/A" and waiting["notes.txt"]["unit"] == "part"


def test_adding_it_again_changes_nothing_even_after_filing(library, add):
    add(tree())
    library.update(named(library, "A.md")["id"], {"class_name": "Flanges"})
    again = add(tree())
    assert again["added"] == [] and sorted(again["duplicates"]) == ["A.md", "board.jpg", "notes.txt"] and len(library.all()) == 3


def test_one_bad_document_does_not_stop_the_rest(library, add):
    done = add(tree(**{"Standards/broken.pdf": b"not a pdf", "Standards/empty.txt": b""}))
    assert {s["name"] for s in done["skipped"]} == {"broken.pdf", "empty.txt", "setup.exe"} and len(done["added"]) == 3
    assert len(list((library.root / "files").iterdir())) == 3


def test_paths_that_leave_the_bundle_are_ignored(library, add, tmp_path):
    done = add({"../outside.txt": NOTES.encode(), "/abs/inside.txt": b"Words that start from the top of the disk.",
                "x/doc.md": b"![p](../../../secret.png) ![q](/etc/passwd) words enough here"})
    assert sorted(f["name"] for f in done["added"]) == ["doc.md", "inside.txt"]
    assert not (tmp_path / "outside.txt").exists() and all(f["figures"] == 0 for f in done["added"])


def test_a_topic_is_needed_unless_it_is_an_export(library, add, tmp_path):
    with pytest.raises(LibraryError, match="topic"):
        add(tree(), {})
    assert library.all() == []


def test_an_export_keeps_figures_and_ignores_made_up_ones(library, tmp_path):
    library.add_packed(zipped(tmp_path, tree()), UNSORTED, False)
    entry = named(library, "A.md")
    name = library.export([entry["id"]])
    other = Library(tmp_path / "other")
    done = other.add_packed(library.export_path(name), {}, False)
    assert done["added"] == ["A.md"]
    back = other.get(entry["id"])
    assert back["figures"] == 2 and back["folder"] == "Standards/A"
    assert [open(f["path"], "rb").read() for f in other.figures(entry["id"])] == [PNG + b"1", PNG + b"2"]

    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(library.export_path(name)) as old, zipfile.ZipFile(bad, "w") as out:
        for item in old.namelist():
            data = old.read(item)
            if item.endswith("figures.json"):
                data = json.dumps([{"file": "../../../x.png", "page": 1, "caption": ""}, {"file": "0009.png", "page": 1}, "no",
                                   {"file": "0001.png", "page": 99}, {"file": "0001.png", "page": 1, "caption": "Cover"}]).encode()
            out.writestr(item, data)
    third = Library(tmp_path / "third")
    third.add_packed(bad, {}, False)
    assert [f["file"] for f in third.figures(entry["id"])] == ["0001.png"]


@pytest.mark.parametrize("data,folder,words", [
    (b"not a zip", False, "can't be opened"), (b"nonsense\n", True, "arrive whole"), (b'[["a.txt", 99]]\nshort', True, "arrive whole"),
    (b'[["a.txt", -1]]\n', True, "arrive whole"), (b"{}", True, "arrive whole"), (b'{"a": 1}\n', True, "arrive whole")])
def test_a_damaged_upload_says_so(library, tmp_path, data, folder, words):
    path = tmp_path / "sent"
    path.write_bytes(data)
    if data == b"{}":
        assert library.add_packed(path, UNSORTED, True)["added"] == [], "an empty list is an empty folder"
        return
    with pytest.raises(LibraryError, match=words):
        library.add_packed(path, UNSORTED, folder)


def test_too_many_files_are_refused_at_once(library, tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "MAX_FILES", 3)
    with pytest.raises(LibraryError, match="smaller pieces"):
        library.add_packed(zipped(tmp_path, tree()), UNSORTED, False)


def test_page_marks_have_to_count_up():
    assert bundle.marked_pages("<!-- page 1 -->\na\n<!-- page 2 -->\nb") == ["a\n", "b\n"]
    assert bundle.marked_pages("Title\n<!-- page 1 -->\na\n<!-- page 2 -->\nb")[0].startswith("Title")
    for text in ("no marks", "<!-- page 1 -->\nonly one", "<!-- page 2 -->\nb\n<!-- page 1 -->\na", "<!-- page 1 -->\n<!-- page 999999999 -->"):
        assert bundle.marked_pages(text) is None, text


def test_other_ways_to_show_a_picture(library, add):
    done = add({"n/a.md": b'![[wide shot.png|300]] and <img width="3" src="pics/b%20c.png" alt="Second"> and ![](pics/plain_one.png "t") words',
                "elsewhere/wide shot.png": PNG + b"5", "n/pics/b c.png": PNG + b"6", "n/pics/plain_one.png": PNG + b"7"})
    assert [f["name"] for f in done["added"]] == ["a.md"]
    assert [f["caption"] for f in library.figures(done["added"][0]["id"])] == ["plain one", "wide shot", "Second"]
    assert EXPORT_MANIFEST not in done
