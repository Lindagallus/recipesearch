import sqlite3
import tempfile
import unittest
from pathlib import Path

from recipe_processor import RecipeProcessor, infer_meal_category


class MealCategoryTests(unittest.TestCase):
    def test_infers_common_meals_and_desserts(self):
        self.assertEqual(
            infer_meal_category("Scrambled Eggs with Spinach", ["eggs", "spinach"]),
            "Breakfast",
        )
        self.assertEqual(
            infer_meal_category("Roasted Chickpea Salad", ["chickpeas", "spinach"]),
            "Lunch",
        )
        self.assertEqual(
            infer_meal_category("Chicken Curry", ["chicken", "rice"]),
            "Dinner",
        )
        self.assertEqual(
            infer_meal_category(
                "Pumpkin Pecan Pie", ["eggs", "pumpkin", "pecans"]
            ),
            "Dessert",
        )

    def test_can_filter_by_category_without_ingredient_terms(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            processor = RecipeProcessor(db_path=str(Path(temp_dir) / "recipes.db"))
            for title, ingredients, instructions in (
                (
                    "Scrambled Eggs",
                    [{"name": "eggs", "section": "For eggs"}],
                    ["Whisk the eggs."],
                ),
                ("Spinach Salad", ["spinach"], []),
                ("Chicken Curry", ["chicken"], []),
            ):
                self.assertTrue(processor.save_recipe(
                    {
                        "title": title,
                        "ingredients": ingredients,
                        "instructions": instructions,
                    },
                    {"source_type": "test", "source_url": "", "raw_content": ""},
                ))

            breakfast = processor.search_recipes([], "Breakfast")
            self.assertEqual([recipe["title"] for recipe in breakfast], ["Scrambled Eggs"])
            self.assertEqual(
                breakfast[0]["ingredient_sections"][0]["name"], "For eggs"
            )
            self.assertEqual(
                breakfast[0]["instructions"][0]["text"], "Whisk the eggs."
            )
            self.assertEqual(
                [recipe["title"] for recipe in processor.search_recipes(["spinach"], "Lunch")],
                ["Spinach Salad"],
            )
            self.assertEqual(len(processor.search_recipes([])), 3)

    def test_migrates_existing_recipe_categories(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "recipes.db"
            connection = sqlite3.connect(db_path)
            connection.executescript("""
                CREATE TABLE recipes (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    source_type TEXT,
                    source_url TEXT,
                    cook_time TEXT,
                    servings TEXT,
                    cuisine TEXT,
                    protein_type TEXT,
                    full_text TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE ingredients (
                    id INTEGER PRIMARY KEY,
                    recipe_id INTEGER,
                    ingredient_name TEXT NOT NULL,
                    quantity TEXT,
                    category TEXT
                );
                CREATE TABLE instructions (
                    id INTEGER PRIMARY KEY,
                    recipe_id INTEGER,
                    step_number INTEGER,
                    instruction TEXT
                );
                INSERT INTO recipes (id, title) VALUES (1, 'Scrambled Eggs');
                INSERT INTO recipes (id, title) VALUES (2, 'Pumpkin Pecan Pie');
                INSERT INTO ingredients (recipe_id, ingredient_name)
                VALUES (1, 'eggs'), (2, 'pumpkin');
            """)
            connection.close()

            processor = RecipeProcessor(db_path=str(db_path))
            migrated_connection = sqlite3.connect(db_path)
            columns = [
                row[1]
                for row in migrated_connection.execute("PRAGMA table_info(recipes)")
            ]
            migrated_connection.close()
            self.assertIn("meal_category", columns)
            self.assertIn("original_owner", columns)
            results = processor.search_recipes([], "Breakfast")
            self.assertEqual([recipe["title"] for recipe in results], ["Scrambled Eggs"])
            desserts = processor.search_recipes([], "Dessert")
            self.assertEqual([recipe["title"] for recipe in desserts], ["Pumpkin Pecan Pie"])


if __name__ == "__main__":
    unittest.main()
