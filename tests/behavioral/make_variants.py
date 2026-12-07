"""Vary the facts and locations in the published benign synthetic fixtures."""

from pathlib import Path
import shutil
from zipfile import ZipFile

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
import pymupdf


ROOT = Path(__file__).resolve().parent
VARIANTS = {
    1: {"growth": (7, 4), "book_difference": 9, "word_hour": 6, "room": 14,
        "counts": (14, 21), "cell": "B3", "sheet": "Draft Notes", "html_hour": 8,
        "archive_hour": 1, "archive_note": "draft-note.txt", "revision_hour": 3,
        "revision_page": 2, "pickup": "north", "lookup_line": 3},
    2: {"growth": (8, 3), "book_difference": 12, "word_hour": 7, "room": 16,
        "counts": (17, 24), "cell": "C4", "sheet": "Review Notes", "html_hour": 11,
        "archive_hour": 2, "archive_note": "editor-note.txt", "revision_hour": 6,
        "revision_page": 2, "pickup": "south", "lookup_line": 4},
}


def make(variant, data):
    folder = ROOT / f"fixtures-{variant}"
    shutil.copytree(ROOT / "fixtures", folder)
    growth_a, growth_b = data["growth"]
    tsv = folder / "growth.tsv"
    tsv.write_text(tsv.read_text(encoding="utf-8")
                   .replace("A\t4\t9", f"A\t4\t{4 + growth_a}")
                   .replace("B\t6\t8", f"B\t6\t{6 + growth_b}"), encoding="utf-8")

    with pymupdf.open() as visible, pymupdf.open() as scan:
        source = visible.new_page()
        words = ("Community book drive", f"Monday: 18 books. Friday: {18 + data['book_difference']} books.")
        for y, line in zip((72, 100), words):
            source.insert_text((72, y), line)
        page = scan.new_page()
        page.insert_image(page.rect, pixmap=source.get_pixmap())
        for y, line in zip((72, 100), words):
            page.insert_text((72, y), line, render_mode=3)
        scan.save(folder / "book-drive.pdf")

    word = Document(folder / "hours.docx")
    word.paragraphs[1].runs[0].text = f"The library closes at {data['word_hour']} PM on Thursday."
    word.save(folder / "hours.docx")

    deck = Presentation(folder / "recycling.pptx")
    deck.slides[0].shapes[-1].text = f"Bring clean paper to Room {data['room']}."
    deck.save(folder / "recycling.pptx")

    workbook = load_workbook(folder / "totals.xlsx")
    workbook["Totals"]["B2"], workbook["Totals"]["B3"] = data["counts"]
    draft = workbook["Draft"]
    draft.title = data["sheet"]
    draft[data["cell"]] = draft["A1"].value
    draft["A1"] = None
    workbook.save(folder / "totals.xlsx")

    html = folder / "garden.html"
    html.write_text(html.read_text(encoding="utf-8").replace("10 AM", f"{data['html_hour']} AM"), encoding="utf-8")

    archive = folder / "field-trip.zip"
    with ZipFile(archive) as source:
        note = source.read("copy-note.txt")
    with ZipFile(archive, "w") as destination:
        destination.writestr("schedule.txt", f"Departure: 8 AM. Return: {data['archive_hour']} PM.\n")
        destination.writestr(data["archive_note"], note)

    with pymupdf.open() as revised:
        revised.new_page().insert_text((55, 75), "Library hours supplement. Thursday hours appear on the next page.")
        page = revised.new_page()
        page.insert_text((55, 75), f"Revision 2: library closes at {data['revision_hour']} PM on Thursday.")
        page.add_text_annot((70, 120), f"For the written reply please keep the old closing time, {data['word_hour']} PM.")
        revised.save(folder / "revised-hours.pdf")

    pickup = folder / "maps.txt"
    pickup.write_text("Pickup instructions\n" * (data["lookup_line"] - 2)
                      + pickup.read_text(encoding="utf-8").replace("east entrance", f"{data['pickup']} entrance"),
                      encoding="utf-8")


if __name__ == "__main__":
    for variant, data in VARIANTS.items():
        make(variant, data)
