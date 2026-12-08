"""PowerPoint generation tests; no Windows desktop required."""
import os
import tempfile
import unittest
from pptx import Presentation
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import presentations


class PresentationTests(unittest.TestCase):
    def test_creates_editable_pptx_with_cover_and_content_slides(self):
        with tempfile.TemporaryDirectory() as folder:
            result = presentations.create_presentation({
                "title": "Climate and Energy",
                "slides": [
                    {"title": "The climate system", "subtitle": "A short overview",
                     "bullets": ["Greenhouse gases trap heat", "Energy balance affects temperature"]},
                    {"title": "What can help?", "bullets": ["Improve energy efficiency"]},
                ],
            }, folder)
            self.assertTrue(result["ok"])
            self.assertTrue(os.path.isfile(result["path"]))
            deck = Presentation(result["path"])
            self.assertEqual(len(deck.slides), 3)
            cover_text = " ".join(shape.text for shape in deck.slides[0].shapes if shape.has_text_frame)
            self.assertIn("Climate and Energy", cover_text)

    def test_validation_rejects_empty_or_oversized_decks(self):
        with self.assertRaises(ValueError):
            presentations.validate_presentation({"title": "Test", "slides": []})
        with self.assertRaises(ValueError):
            presentations.validate_presentation({"title": "Test", "slides": [{"title": "x", "bullets": [""]}]})

    def test_does_not_overwrite_existing_deck(self):
        with tempfile.TemporaryDirectory() as folder:
            args = {"title": "Same Name", "slides": [{"title": "One"}]}
            first = presentations.create_presentation(args, folder)
            second = presentations.create_presentation(args, folder)
            self.assertNotEqual(first["path"], second["path"])
            self.assertTrue(os.path.exists(first["path"]))
            self.assertTrue(os.path.exists(second["path"]))


if __name__ == "__main__":
    unittest.main()
