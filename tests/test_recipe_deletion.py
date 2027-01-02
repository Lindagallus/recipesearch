import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app as web_app
from recipe_processor import RecipeProcessor


class RecipeDeletionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "recipes.db")
        self.processor = RecipeProcessor(db_path=self.db_path)
        self.assertTrue(self.processor.save_recipe(
            {
                "title": "Recipe to delete",
                "ingredients": ["test ingredient"],
                "instructions": ["Test instruction"],
            },
            {
                "source_type": "test",
                "source_url": "",
                "raw_content": "",
                "image_data": b"page one image",
                "image_mime_type": "image/jpeg",
                "additional_images": [{
                    "image_data": b"page two image",
                    "image_mime_type": "image/jpeg",
                }],
            },
        ))
        conn = sqlite3.connect(self.db_path)
        try:
            self.recipe_id = conn.execute(
                "SELECT id FROM recipes WHERE title = ?",
                ("Recipe to delete",),
            ).fetchone()[0]
        finally:
            conn.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_delete_removes_recipe_and_all_related_rows(self):
        self.assertEqual(
            self.processor.delete_recipe(self.recipe_id),
            "Recipe to delete",
        )

        conn = sqlite3.connect(self.db_path)
        try:
            for table in ("recipes", "ingredients", "instructions", "recipe_images"):
                id_column = "id" if table == "recipes" else "recipe_id"
                count = conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE {id_column} = ?",
                    (self.recipe_id,),
                ).fetchone()[0]
                self.assertEqual(count, 0, table)
        finally:
            conn.close()

    def test_delete_missing_recipe_returns_none(self):
        self.assertIsNone(self.processor.delete_recipe(self.recipe_id + 100))
        self.assertEqual(
            self.processor.search_recipes([])[0]["title"],
            "Recipe to delete",
        )

    def test_delete_route_requires_post_and_redirects_with_success(self):
        client = web_app.app.test_client()
        form = {
            "ingredients": "",
            "category": "all",
            "original_owner": "all",
        }
        with patch.object(web_app, "search_processor", self.processor):
            get_response = client.get(f"/recipe/{self.recipe_id}/delete")
            self.assertEqual(get_response.status_code, 405)
            self.assertEqual(len(self.processor.search_recipes([])), 1)

            declined_response = client.post(
                f"/recipe/{self.recipe_id}/delete",
                data=form,
            )
            self.assertEqual(declined_response.status_code, 400)
            self.assertEqual(len(self.processor.search_recipes([])), 1)

            form["confirmed"] = "yes"
            response = client.post(
                f"/recipe/{self.recipe_id}/delete",
                data=form,
                follow_redirects=True,
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Deleted Recipe to delete permanently.", response.data)
        self.assertEqual(self.processor.search_recipes([]), [])


if __name__ == "__main__":
    unittest.main()
