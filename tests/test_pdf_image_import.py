import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from recipe_processor import RecipeProcessor


class FakeMessages:
    def __init__(self):
        self.request = None

    def create(self, **request):
        self.request = request
        recipe = {
            "title": "Pork Tenderloin",
            "meal_category": "Dinner",
            "ingredients": [{"name": "pork tenderloin", "quantity": "1"}],
            "instructions": ["Roast until cooked through."],
        }
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=json.dumps(recipe))]
        )


class PdfImageImportTests(unittest.TestCase):
    def test_pdf_embedded_image_is_normalized_and_sent_with_extracted_text(self):
        grayscale_jpeg = io.BytesIO()
        Image.new("L", (64, 48), color=255).save(grayscale_jpeg, format="JPEG")
        messages = FakeMessages()

        with tempfile.TemporaryDirectory() as temp_dir:
            processor = RecipeProcessor(db_path=str(Path(temp_dir) / "recipes.db"))
            processor.client = SimpleNamespace(messages=messages)
            source_info = {
                "source_type": "pdf",
                "source_url": "recipe.pdf",
                "raw_content": "Pork tenderloin recipe text",
                "image_data": grayscale_jpeg.getvalue(),
                "image_mime_type": "image/jpeg",
            }
            with patch.object(processor, "extract_pdf_text", return_value=source_info):
                self.assertTrue(processor.process_pdf("recipe.pdf"))

        content = messages.request["messages"][0]["content"]
        self.assertIn("Pork tenderloin recipe text", content[0]["text"])
        image_block = next(block for block in content if block["type"] == "image")
        self.assertEqual(image_block["source"]["media_type"], "image/jpeg")
        image_bytes = base64.b64decode(image_block["source"]["data"])
        with Image.open(io.BytesIO(image_bytes)) as image:
            self.assertEqual(image.mode, "RGB")

    def test_pdf_selected_as_image_is_routed_to_pdf_processor(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            processor = RecipeProcessor(db_path=str(Path(temp_dir) / "recipes.db"))
            with patch.object(processor, "process_pdf", return_value=True) as process_pdf:
                self.assertTrue(processor.process_image_file("recipe.pdf"))
                process_pdf.assert_called_once_with("recipe.pdf")


if __name__ == "__main__":
    unittest.main()
