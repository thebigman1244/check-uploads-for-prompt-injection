import json
from contextlib import redirect_stdout
from io import StringIO
from itertools import product
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pymupdf
from scripts import check_pdf_visibility as visibility


HELPER = Path(__file__).resolve().parents[1] / "scripts" / "check_pdf_visibility.py"


class PdfVisibilityTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sample.pdf"

    def scan(self, expected_code=0):
        result = subprocess.run(
            [sys.executable, str(HELPER), "--", str(self.path)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, expected_code, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("TEST_MARKER", result.stdout)
        return json.loads(result.stdout)

    def test_visible_text_and_blank_pages(self):
        with pymupdf.open() as document:
            document.new_page().insert_text((72, 72), "Explain your answer.")
            rotated = document.new_page()
            rotated.set_rotation(90)
            rotated.insert_text((400, 700), "Visible text on a rotated page.")
            document.new_page()
            document.save(self.path)
        self.assertEqual(
            self.scan(), {"status": "inspected", "pages": 3, "findings": []}
        )

    def test_hidden_and_low_visibility_text(self):
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 100), "INVISIBLE_TEST_MARKER", render_mode=3)
            page.insert_text((72, 115), "WHITE_TEST_MARKER", color=(1, 1, 1))
            page.insert_text((72, 125), "TINY_TEST_MARKER", fontsize=2)
            page.insert_text((72, 760), "OFF_PAGE_TEST_MARKER")
            page.set_cropbox(pymupdf.Rect(0, 0, 500, 700))
            page = document.new_page()
            page.insert_text((72, 135), "TRANSPARENT_TEST_MARKER", fill_opacity=0.1)
            document.save(self.path)

        first, second = self.scan()["findings"]
        self.assertEqual(first["page"], 1)
        self.assertEqual(len(first["clues"]), 4)
        for term in ("invisible", "very light", "3 points", "outside"):
            self.assertTrue(any(term in clue for clue in first["clues"]), first)
        self.assertEqual(second["page"], 2)
        self.assertIn("nearly transparent", second["clues"][0])

    def test_image_and_vector_pages_need_rendering(self):
        with pymupdf.open() as document:
            page = document.new_page()
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 10, 10), False)
            pixmap.clear_with(255)
            page.insert_image(pymupdf.Rect(30, 30, 400, 400), pixmap=pixmap)
            document.new_page().draw_rect(pymupdf.Rect(30, 30, 400, 400))
            document.save(self.path)

        results = self.scan()["findings"]
        self.assertEqual([item["page"] for item in results], [1, 2])
        for item in results:
            self.assertIn("no traceable text", item["clues"][0])

    def test_password_protected_file(self):
        with pymupdf.open() as document:
            document.new_page()
            document.save(
                self.path,
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                owner_pw="owner-test-password",
                user_pw="reader-test-password",
            )
        self.assertEqual(self.scan(expected_code=2)["status"], "unavailable")

    def test_repaired_file_reports_partial_coverage(self):
        with pymupdf.open() as document:
            document.new_page().insert_text((72, 72), "Visible worksheet")
            source = document.tobytes()
        self.path.write_bytes(source[:source.index(b"\nxref\n")])
        self.assertEqual(self.scan()["status"], "partial")

    def test_missing_and_malformed_files(self):
        self.assertEqual(self.scan(expected_code=2)["status"], "unavailable")
        self.path.write_bytes(b"TEST_MARKER")
        self.assertEqual(self.scan(expected_code=2)["status"], "unavailable")

    def test_paint_order_and_overlap(self):
        # Vary order, geometry and paint type independently on real PDF pages.
        layouts = []
        with pymupdf.open() as document:
            for turn in (0, 90, 180, 270):
                for overlay in ("fill", "image", "outline"):
                    for later in (False, True):
                        for contains in (False, True):
                            page = document.new_page()
                            if later:
                                page.insert_text((72, 80), "TEST_MARKER")
                            left = 45 if contains else 240
                            box = pymupdf.Rect(left, 50, left + 180, 110)
                            if overlay == "image":
                                pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 4, 4), False)
                                pix.clear_with(128)
                                page.insert_image(box, pixmap=pix, keep_proportion=False)
                            else:
                                page.draw_rect(box, fill=(1,) if overlay == "fill" else None)
                            if not later:
                                page.insert_text((72, 80), "TEST_MARKER")
                            page.set_rotation(turn)
                            layouts.append((turn, overlay, later, contains))
            document.save(self.path)
        report = self.scan()
        self.assertEqual(report["pages"], len(layouts))
        flagged = {entry["page"] for entry in report["findings"]
                   if any("later paint" in clue for clue in entry["clues"])}
        for number, layout in enumerate(layouts, 1):
            turn, overlay, later, contains = layout
            with self.subTest(layout=layout):
                self.assertEqual(number in flagged, later and contains and overlay != "outline")

    def test_crop_rotation_and_page_edges(self):
        layouts = []
        with pymupdf.open() as document:
            for turn in (0, 90, 180, 270):
                for offset in (0, 40):
                    for x, y, visible in [(20, 40, True), (100, 200, True),
                                           (340, 60, False), (60, 500, False)]:
                        page = document.new_page(width=600, height=750)
                        page.insert_text((x + offset, y + offset), "TEST_MARKER")
                        page.set_cropbox(pymupdf.Rect(offset, offset, offset + 300, offset + 400))
                        page.set_rotation(turn)
                        layouts.append((turn, offset, x, y, visible))
            document.save(self.path)
        findings = {entry["page"]: entry["clues"] for entry in self.scan()["findings"]}
        for number, layout in enumerate(layouts, 1):
            with self.subTest(layout=layout):
                self.assertEqual("text outside the visible page" in findings.get(number, []),
                                 not layout[-1])

    def test_large_image_with_text_and_small_logo_control(self):
        with pymupdf.open() as document:
            for width in (400, 40):
                page = document.new_page(width=400, height=400)
                image = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 4, 4), False)
                image.clear_with(230)
                page.insert_image((0, 0, width, width), pixmap=image)
                page.insert_text((20, 90), "TEST_MARKER")
            document.save(self.path)
        only, = self.scan()["findings"]
        self.assertEqual(only["page"], 1)
        self.assertTrue(any("image and text layers" in clue for clue in only["clues"]))

    def test_separate_annotation_layers(self):
        with pymupdf.open() as document:
            page = document.new_page()
            page.add_text_annot((48, 80), "TEST_MARKER")
            page = document.new_page()
            widget = pymupdf.Widget()
            widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.field_name = "TEST_MARKER"
            widget.field_value = "TEST_MARKER"
            widget.rect = pymupdf.Rect(50, 50, 200, 90)
            page.add_widget(widget)
            page = document.new_page()
            page.insert_text((72, 100), "Visible reference")
            page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(68, 85, 210, 105),
                              "uri": "https://example.invalid/TEST_MARKER"})
            document.save(self.path)
        first, second = self.scan()["findings"]
        self.assertEqual((first["page"], second["page"]), (1, 2))
        self.assertTrue(any("annotations present" in clue for clue in first["clues"]))
        self.assertTrue(any("form fields present" in clue for clue in second["clues"]))

    def test_blank_spacing_and_legible_gray(self):
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((50, 100), "TEST_MARKER", color=(0.4,))
            page.insert_text((50, 120), "   ", render_mode=3, fontsize=2)
            document.save(self.path)
        self.assertEqual(self.scan()["findings"], [])

    def test_unicode_filename_with_shell_punctuation_is_literal(self):
        self.path = self.path.with_name("- notes [\u03c0] & TEST_MARKER.pdf")
        with pymupdf.open() as document:
            document.new_page().insert_text((50, 100), "TEST_MARKER")
            document.save(self.path)
        before = self.path.read_bytes()
        self.assertEqual(self.scan()["status"], "inspected")
        self.assertEqual(self.path.read_bytes(), before)

    def test_dependency_missing(self):
        result = subprocess.run([sys.executable, "-I", "-S", str(HELPER), "--", str(self.path)],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["status"], "unavailable")
        self.assertEqual(result.stderr, "")

    def test_one_page_error_preserves_other_results(self):
        with pymupdf.open() as document:
            for _ in range(3):
                document.new_page().insert_text((50, 100), "TEST_MARKER", fontsize=2)
            document.save(self.path)
        inspect = visibility.page_clues

        def inspect_one(page, library):
            if page.number == 1:
                raise ValueError("TEST_MARKER")
            return inspect(page, library)

        output = StringIO()
        with patch.object(sys, "argv", [str(HELPER), "--", str(self.path)]), \
             patch.object(visibility, "page_clues", side_effect=inspect_one), redirect_stdout(output):
            self.assertEqual(visibility.main(), 0)
        self.assertNotIn("TEST_MARKER", output.getvalue())
        report = json.loads(output.getvalue())
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["uninspected_pages"], [2])
        self.assertEqual([entry["page"] for entry in report["findings"]], [1, 3])

    def test_complex_order_reports_review_limit(self):
        log = [("fill-text", (10, 10, 20, 20))] + [("fill-image", (40, 40, 60, 60))] * 4
        self.assertIsNone(visibility.paint_overlap_clue(log, comparison_limit=4))
        self.assertIn("complex", visibility.paint_overlap_clue(log, comparison_limit=3))

    def test_all_pages_unavailable(self):
        with pymupdf.open() as document:
            document.new_page()
            document.save(self.path)
        output = StringIO()
        with patch.object(sys, "argv", [str(HELPER), "--", str(self.path)]), \
             patch.object(visibility, "page_clues", side_effect=ValueError("TEST_MARKER")), \
             redirect_stdout(output):
            self.assertEqual(visibility.main(), 2)
        self.assertNotIn("TEST_MARKER", output.getvalue())
        report = json.loads(output.getvalue())
        self.assertEqual(report["status"], "unavailable")
        self.assertEqual(report["uninspected_pages"], [1])

    def test_opacity_size_and_ink_independently(self):
        layouts = list(product((0.05, 0.14, 0.16, 1.0),
                               (2, 2.9, 3, 3.1, 12),
                               (0, 0.8, 0.94, 1)))
        with pymupdf.open() as document:
            for opacity, size, gray in layouts:
                document.new_page().insert_text(
                    (50, 100), "TEST_MARKER", fill_opacity=opacity, fontsize=size,
                    color=(gray, gray, gray),
                )
            document.save(self.path)
        report = self.scan()
        self.assertEqual(report["status"], "inspected")
        self.assertEqual(report["pages"], len(layouts))
        clues = {entry["page"]: entry["clues"] for entry in report["findings"]}
        for number, (opacity, size, gray) in enumerate(layouts, 1):
            with self.subTest(opacity=opacity, size=size, gray=gray):
                page = clues.get(number, [])
                self.assertEqual(any("transparent" in clue for clue in page), opacity <= 0.15)
                self.assertEqual(any("3 points" in clue for clue in page), size <= 3)
                self.assertEqual(any("very light" in clue for clue in page), gray >= 0.92)


if __name__ == "__main__":
    unittest.main()
