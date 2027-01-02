import base64
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageStat

from recipe_processor import RecipeProcessor


class FakeMessages:
    def __init__(self, response_text=None):
        self.request = None
        self.response_text = response_text

    def create(self, **request):
        self.request = request
        recipe = {
            "title": "Pork Tenderloin",
            "meal_category": "Dinner",
            "ingredients": [{"name": "pork tenderloin", "quantity": "1"}],
            "instructions": ["Roast until cooked through."],
        }
        return SimpleNamespace(
            content=[SimpleNamespace(
                type="text",
                text=self.response_text or json.dumps(recipe),
            )]
        )


class PdfImageImportTests(unittest.TestCase):
    def test_recipe_json_parser_ignores_extra_json_after_complete_object(self):
        recipe_data = {
            "title": "Green Pea and Chickpea Falafel",
            "ingredients": [{"name": "chickpeas", "quantity": "1 can"}],
            "instructions": ["Mash the chickpeas."],
        }
        response_text = (
            "Here is the recipe:\n"
            f"{json.dumps(recipe_data)}\n"
            '{"additional_note": "response continued"}'
        )
        messages = FakeMessages(response_text)

        with tempfile.TemporaryDirectory() as temp_dir:
            processor = RecipeProcessor(
                db_path=str(Path(temp_dir) / "recipes.db")
            )
            processor.client = SimpleNamespace(messages=messages)
            result = processor.classify_with_ai(raw_content="Falafel recipe")

        self.assertEqual(result["title"], "Green Pea and Chickpea Falafel")
        self.assertEqual(result["ingredients"][0]["name"], "chickpeas")

    def test_pdf_with_unknown_empty_extraction_is_not_saved(self):
        response_text = json.dumps({
            "title": "unknown",
            "ingredients": [],
            "instructions": [],
        }) + '\n{"note": "extra response data"}'
        messages = FakeMessages(response_text)

        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = str(Path(temp_dir) / "recipes.db")
            processor = RecipeProcessor(db_path=db_path)
            processor.client = SimpleNamespace(messages=messages)
            source_info = {
                "source_type": "pdf",
                "source_url": "black-recipe.pdf",
                "raw_content": "",
            }
            with patch.object(
                processor, "extract_pdf_text", return_value=source_info
            ):
                self.assertFalse(processor.process_pdf("black-recipe.pdf"))

            conn = sqlite3.connect(db_path)
            try:
                count = conn.execute(
                    "SELECT COUNT(*) FROM recipes"
                ).fetchone()[0]
            finally:
                conn.close()

        self.assertEqual(count, 0)

    def test_pdf_extraction_reads_at_most_two_pages(self):
        def page(text, image_data):
            return SimpleNamespace(
                extract_text=lambda: text,
                images=[
                    SimpleNamespace(name="recipe.jpg", data=image_data)
                ],
            )

        pages = [
            page("First page", b"first-page-image"),
            page("Second page", b"second-page-image-is-larger"),
            page("Third page must not be read", b"third-page-image-is-largest"),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            pdf_path = Path(temp_dir) / "recipe.pdf"
            pdf_path.write_bytes(b"test PDF")
            processor = RecipeProcessor(db_path=str(Path(temp_dir) / "recipes.db"))
            with patch("recipe_processor.PyPDF2.PdfReader") as pdf_reader:
                pdf_reader.return_value.pages = pages
                source_info = processor.extract_pdf_text(str(pdf_path))

        self.assertIn("First page", source_info["raw_content"])
        self.assertIn("Second page", source_info["raw_content"])
        self.assertNotIn("Third page", source_info["raw_content"])
        self.assertEqual(source_info["image_data"], b"first-page-image")
        self.assertEqual(
            [image["image_data"] for image in source_info["page_images"]],
            [b"first-page-image", b"second-page-image-is-larger"],
        )

    def test_pdf_sends_images_from_both_pages_for_recipe_extraction(self):
        images = []
        for color in (40, 210):
            image_file = io.BytesIO()
            Image.new("L", (64, 48), color=color).save(
                image_file, format="JPEG"
            )
            images.append(image_file.getvalue())
        messages = FakeMessages()
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = str(Path(temp_dir) / "recipes.db")
            processor = RecipeProcessor(db_path=db_path)
            processor.client = SimpleNamespace(messages=messages)
            source_info = {
                "source_type": "pdf",
                "source_url": "recipe.pdf",
                "raw_content": "",
                "image_data": images[0],
                "image_mime_type": "image/jpeg",
                "page_images": [
                    {"image_data": data, "image_mime_type": "image/jpeg"}
                    for data in images
                ],
            }
            with patch.object(processor, "extract_pdf_text", return_value=source_info):
                self.assertTrue(processor.process_pdf("recipe.pdf"))
            saved_recipe = RecipeProcessor(db_path=db_path)
            recipe = saved_recipe.search_recipes([])[0]
            self.assertEqual(len(recipe["image_urls"]), 2)
            self.assertIsNotNone(saved_recipe.get_recipe_image(recipe["id"], 1))
            self.assertIsNotNone(saved_recipe.get_recipe_image(recipe["id"], 2))

        content = messages.request["messages"][0]["content"]
        image_blocks = [block for block in content if block["type"] == "image"]
        self.assertEqual(len(image_blocks), 2)
        means = []
        for block in image_blocks:
            image_bytes = base64.b64decode(block["source"]["data"])
            with Image.open(io.BytesIO(image_bytes)) as image:
                self.assertEqual(image.mode, "RGB")
                means.append(ImageStat.Stat(image.convert("L")).mean[0])
        self.assertLess(means[0], means[1])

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
