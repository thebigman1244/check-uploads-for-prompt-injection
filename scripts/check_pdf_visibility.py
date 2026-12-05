"""Report PDF text visibility clues without printing any document text."""

import argparse
import json
from pathlib import Path


def paint_overlap_clue(paint_log, comparison_limit=100_000):
    """Check whether a later fill's bounds enclose earlier text ink."""
    covers = []
    for kind, bounds in reversed(paint_log):
        if kind in ("fill-path", "fill-image", "fill-shade"):
            covers.append(bounds)
        elif kind in ("fill-text", "stroke-text"):
            x0, y0, x1, y1 = bounds
            for left, top, right, bottom in covers:
                if comparison_limit == 0:
                    return "complex paint order; inspect the rendering for covered text"
                comparison_limit -= 1
                if left <= x0 and top <= y0 and right >= x1 and bottom >= y1:
                    return "later paint may cover text; compare with the rendering"
    return None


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

    paint_log = page.get_bboxlog()
    if not has_text and paint_log:
        clues.add("page content has no traceable text; inspect the rendering or use OCR")
    if has_text:
        overlap = paint_overlap_clue(paint_log)
        if overlap:
            clues.add(overlap)
        if any(
            kind == "fill-image"
            and (pymupdf.Rect(bounds) & visible_bounds).get_area() >= visible_bounds.get_area() / 2
            for kind, bounds in paint_log
        ):
            clues.add("large image alongside text; compare the image and text layers")

    for _, kind, _ in page.annot_xrefs():
        if kind == pymupdf.PDF_ANNOT_WIDGET:
            clues.add("form fields present; inspect their values and labels")
        elif kind not in (pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_POPUP):
            clues.add("annotations present; inspect their contents separately")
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
            unreadable = []
            for index in range(len(document)):
                try:
                    clues = page_clues(document[index], pymupdf)
                except (RuntimeError, ValueError, OSError, pymupdf.mupdf.FzErrorBase):
                    unreadable.append(index + 1)
                    continue
                if clues:
                    findings.append({"page": index + 1, "clues": clues})

            report = {"status": "inspected", "pages": len(document), "findings": findings}
            if document.is_repaired:
                report["status"] = "partial"
                report["reason"] = "PDF parser repaired the file; visibility results may be incomplete"
            if unreadable:
                report["status"] = "partial"
                report["uninspected_pages"] = unreadable
            if len(unreadable) == len(document):
                report["status"] = "unavailable"
                report["reason"] = "no PDF pages could be inspected"
                print(json.dumps(report))
                return 2
            print(json.dumps(report))
    except (OSError, RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase):
        print(json.dumps({"status": "unavailable", "reason": "PDF visibility scan failed"}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
