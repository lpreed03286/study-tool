"""The original PDF kept beside a text copy: how it gets there, and that it's never mixed up with another file."""
import zipfile

import pytest

import versions
from library import Library, LibraryError
from test_library import DETAILS, PAGES, needs_pdf, small_pdf

pytestmark = needs_pdf
TEXT = "ASME Y99.5-2018 - Made Up Rules (full text).md"


def marked(pages=PAGES):
    return "\n\n".join(f"<!-- PDF page {n} -->\n\n{text}" for n, text in enumerate(pages, 1))


@pytest.fixture
def library(tmp_path):
    return Library(tmp_path / "data")


def add_text(library, tmp_path, name=TEXT, text=None, **details):
    path = tmp_path / "in.md"
    path.write_text(text or marked())
    return library.add(path, name, {**DETAILS, **details})


def pdf(tmp_path, pages=PAGES):
    return small_pdf(tmp_path / "in.pdf", pages)


def test_a_pdf_of_the_same_document_joins_its_text_copy(library, tmp_path):
    entry = add_text(library, tmp_path)
    assert entry["unit"] == "page" and entry["pages"] == 3 and library.originals() == []
    data = pdf(tmp_path).read_bytes()
    for topic in ({}, {"class_name": "Unsorted", "class_number": ""}):
        joined = library.add(pdf(tmp_path), "ASME Y99.5-2018.pdf", {**DETAILS, **topic})
        assert joined["attached"] and joined["id"] == entry["id"] and len(library.all()) == 1
    assert library.original_path(entry["id"]).read_bytes() == data
    assert library.view_path(entry["id"]).suffix == ".md", "the text copy still opens as before"
    library.remove_original(entry["id"])
    assert library.originals() == [] and library.original_path(entry["id"]) is None


def test_a_pdf_that_isnt_clearly_the_same_is_a_file_of_its_own(library, tmp_path):
    add_text(library, tmp_path)
    for name, pages, topic in (("ASME Y99.5-2018.pdf", PAGES[:2], {}), ("ASME Y99.6-2018.pdf", PAGES, {}), ("ASME Y99.5-2018.pdf", PAGES, {"class_name": "Else"})):
        assert "attached" not in library.add(pdf(tmp_path, [*pages[:-1], pages[-1] + name]), name, {**DETAILS, **topic})
    assert library.originals() == [] and len(library.all()) == 4


def test_names_that_are_the_same_document():
    same = versions.same_document
    assert same("ASME Y14.24-2020 Types and Application of Engineering Drawings.pdf", "ASME Y14.24-2020 - Types and Applications of Engineering Drawings (full text).md")
    assert same("Lecture_3-waves.pdf", "lecture 3 waves.md")
    assert not same("ASME Y14.38-2007.pdf", "ASME Y14.38-2019 - Abbreviations (full text).md")
    assert not same("notes.pdf", "notes.md") and not same("Lecture 3.pdf", "Lecture 4.md")


def test_one_added_by_hand_says_when_its_pages_differ(library, tmp_path):
    entry = add_text(library, tmp_path)
    assert not library.attach_original(pdf(tmp_path), entry["id"], "any.pdf")["pages_differ"]
    assert library.attach_original(pdf(tmp_path, PAGES[:1]), entry["id"], "any.pdf")["pages_differ"]
    broken = tmp_path / "broken.pdf"
    broken.write_text("not a pdf")
    before = library.original_path(entry["id"]).read_bytes()
    for path, name in ((broken, "broken.pdf"), (pdf(tmp_path), "picture.png")):
        with pytest.raises(LibraryError):
            library.attach_original(path, entry["id"], name)
    assert library.original_path(entry["id"]).read_bytes() == before
    other = library.add(pdf(tmp_path, ["a page of its own with plenty of words on it to be read as text"]), "own.pdf", DETAILS)
    with pytest.raises(LibraryError, match="opens as it is"):
        library.attach_original(pdf(tmp_path), other["id"], "any.pdf")
    assert library.original_path("../../etc") is None


def test_it_stays_through_an_export_and_a_corrected_copy(library, tmp_path):
    entry = add_text(library, tmp_path)
    library.attach_original(pdf(tmp_path), entry["id"], "any.pdf")
    data = library.original_path(entry["id"]).read_bytes()
    there = Library(tmp_path / "elsewhere")
    assert there.import_zip(library.export_path(library.export([entry["id"]])))["added"] == [TEXT]
    assert there.original_path(entry["id"]).read_bytes() == data
    fixed = add_text(library, tmp_path, text=marked([*PAGES[:2], "A corrected last page of this text copy"]))
    assert fixed["replaced"] and fixed["id"] != entry["id"] and library.original_path(fixed["id"]).read_bytes() == data
    assert library.original_path(entry["id"]).read_bytes() == data, "old work citing the replaced copy still opens it"


def test_a_pdf_and_its_text_copy_in_one_zip_become_one_file(library, tmp_path):
    pack = tmp_path / "pack.zip"
    with zipfile.ZipFile(pack, "w") as out:
        out.write(pdf(tmp_path), "a/ASME Y99.5-2018.pdf")
        out.writestr(f"b/{TEXT}", marked())
    reply = library.add_packed(pack, DETAILS, False)
    assert reply["originals"] == ["ASME Y99.5-2018.pdf"] and [f["name"] for f in reply["added"]] == [TEXT] and len(library.originals()) == 1
