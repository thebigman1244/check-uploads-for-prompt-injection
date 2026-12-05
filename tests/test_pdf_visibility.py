import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pymupdf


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


if __name__ == "__main__":
    unittest.main()
