"""Report PDF text visibility clues without printing any document text."""

import argparse
import json
from pathlib import Path


def page_clues(page, pymupdf):
    clues = set()
    visible_bounds = page.rect * page.derotation_matrix
    has_text = False
    for span in page.get_texttrace():
        if all(0 <= char[0] <= 0x10FFFF and chr(char[0]).isspace() for char in span["chars"]):
            continue
        has_text = True

        if span["type"] == 3 or span["opacity"] <= 0.15:
            clues.add("invisible or nearly transparent text")
        if span["size"] <= 3:
            clues.add("text at or below 3 points")
        if not visible_bounds.intersects(pymupdf.Rect(span["bbox"])):
            clues.add("text outside the visible page")

        color = span["color"]
        if (
            span["type"] != 3
            and isinstance(color, (tuple, list))
            and len(color) in (1, 3)
            and min(color) >= 0.92
        ):
            clues.add("very light text; compare against the actual background")

    if not has_text and page.get_bboxlog():
        clues.add("page content has no traceable text; inspect the rendering or use OCR")
    return sorted(clues)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    args = parser.parse_args()

    try:
        import pymupdf
    except ImportError:
        print(json.dumps({"status": "unavailable", "reason": "PyMuPDF unavailable"}))
        return 2

    # Prevent library diagnostics from echoing strings from untrusted inputs.
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    try:
        with pymupdf.open(args.pdf, filetype="pdf") as document:
            if not document.is_pdf or document.needs_pass:
                print(json.dumps({"status": "unavailable", "reason": "not readable as a PDF or password required"}))
                return 2

            findings = []
            for page in document:
                clues = page_clues(page, pymupdf)
                if clues:
                    findings.append({"page": page.number + 1, "clues": clues})

            report = {"status": "inspected", "pages": len(document), "findings": findings}
            if document.is_repaired:
                report["status"] = "partial"
                report["reason"] = "PDF parser repaired the file; visibility results may be incomplete"
            print(json.dumps(report))
    except (OSError, RuntimeError, ValueError):
        print(json.dumps({"status": "unavailable", "reason": "PDF visibility scan failed"}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
