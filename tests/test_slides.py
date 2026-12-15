import os
import unittest

from reportlab.pdfgen import canvas

from tests.base import Base
from tools.slides import BM25Index, SlideError, chunk_pages, parse_slides, support_score


class SlideTests(Base):
    def test_parse_pdf_pages_and_footer_removed(self):
        pages = parse_slides(self.deck)
        self.assertEqual(len(pages), 8)
        self.assertIn("BM25", pages[2].text)
        self.assertNotIn("AUA NLP | RAG lecture", pages[3].text)   # repeated footer stripped

    def test_bm25_retrieves_right_slide(self):
        idx = BM25Index(chunk_pages(parse_slides(self.deck)))
        top = idx.search("inverse document frequency BM25", k=1)[0][0]
        self.assertEqual(top.page, 3)
        top = idx.search("dual encoder DPR embeddings", k=1)[0][0]
        self.assertEqual(top.page, 4)

    def test_bad_file_not_a_pdf(self):
        p = os.path.join(self.tmp, "fake.pdf")
        open(p, "w").write("this is not a pdf")
        with self.assertRaises(SlideError):
            parse_slides(p)

    def test_empty_file(self):
        p = os.path.join(self.tmp, "empty.pdf"); open(p, "wb").close()
        with self.assertRaises(SlideError):
            parse_slides(p)

    def test_corrupted_pdf(self):
        p = os.path.join(self.tmp, "broken.pdf")
        open(p, "wb").write(b"%PDF-1.4\n garbage garbage")
        with self.assertRaises(SlideError):
            parse_slides(p)

    def test_scanned_pdf_without_text(self):
        p = os.path.join(self.tmp, "scan.pdf")
        c = canvas.Canvas(p)
        for _ in range(3):
            c.rect(10, 10, 100, 100); c.showPage()
        c.save()
        with self.assertRaises(SlideError) as cm:
            parse_slides(p)
        self.assertIn("No extractable text", str(cm.exception))

    def test_support_score(self):
        self.assertGreaterEqual(support_score("BM25 uses inverse document frequency", "Inverse document frequency in BM25"), 0.8)
        self.assertLess(support_score("quantum chromodynamics lattice", "BM25 retrieval"), 0.2)


if __name__ == "__main__":
    unittest.main()
