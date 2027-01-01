import tempfile
import unittest
from pathlib import Path

from recipe_processor import RecipeProcessor


class OriginalOwnerFilterTests(unittest.TestCase):
    def test_owner_is_saved_and_filters_combine_with_meal_category(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = str(Path(temp_dir) / "recipes.db")
            recipes = (
                ("Florence Pancakes", "Breakfast", "Florence Page"),
                ("Florence Lemon Cake", "Dessert", "Florence Page"),
                ("Anja Lemon Cake", "Dessert", "Anja Gallus"),
                ("Linda Soup", "Dinner", "Linda Gallus"),
                ("Unassigned Soup", "Dinner", None),
            )

            for title, category, owner in recipes:
                processor = RecipeProcessor(
                    db_path=db_path,
                    original_owner=owner,
                )
                self.assertTrue(processor.save_recipe(
                    {
                        "title": title,
                        "meal_category": category,
                        "ingredients": ["test ingredient"],
                    },
                    {
                        "source_type": "test",
                        "source_url": "",
                        "raw_content": "",
                    },
                ))

            search = RecipeProcessor(db_path=db_path)
            self.assertEqual(
                [r["title"] for r in search.search_recipes(
                    [], original_owner="Florence Page"
                )],
                ["Florence Lemon Cake", "Florence Pancakes"],
            )
            self.assertEqual(
                [r["title"] for r in search.search_recipes(
                    [], category="Dessert", original_owner="Florence Page"
                )],
                ["Florence Lemon Cake"],
            )
            self.assertEqual(
                [r["title"] for r in search.search_recipes(
                    [], category="Dessert", original_owner="Anja Gallus"
                )],
                ["Anja Lemon Cake"],
            )
            self.assertEqual(
                [r["title"] for r in search.search_recipes(
                    [], category="Dinner", original_owner="Linda Gallus"
                )],
                ["Linda Soup"],
            )
            self.assertEqual(
                [r["title"] for r in search.search_recipes([], category="Dinner")],
                ["Linda Soup", "Unassigned Soup"],
            )


if __name__ == "__main__":
    unittest.main()
