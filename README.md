# Recipe Search Database

A Python tool to collect recipes from URLs and files, then search a local database from the command line or browser.

## 🌟 Features

- **Website Recipe URLs** - Extract recipe-page text and send it for recipe processing
- **Process PDF recipes** - Extract text from printed recipe PDFs
- **Process recipe images** - Extract recipes from photos and scanned documents (handwritten or printed!)
- **AI-powered classification** - Uses Claude's vision API to read and categorize ingredients from any format
- **Searchable database** - SQLite database with ingredient and meal-category search
- **Interfaces** - Command-line tools and a local Flask browser app
- **Recipe details** - Ingredient sections, instructions, and photos when available

## 📋 Prerequisites

1. **Python 3.8+** (check with `python3 --version`)
2. **Claude API key** from https://console.anthropic.com/
   - Free tier available, or pay-as-you-go (~$0.50-$2 to process 100 recipes)

## 🚀 Quick Start

For the browser app's Windows PowerShell setup, import, and restart instructions, see [README_WEB.md](README_WEB.md).

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

Or install manually:
```bash
pip install anthropic requests beautifulsoup4 PyPDF2
```

### 2. Set Your API Key

**Mac/Linux:**
```bash
export ANTHROPIC_API_KEY='your-api-key-here'
```

**Windows:**
```cmd
set ANTHROPIC_API_KEY=your-api-key-here
```

Or you'll be prompted to enter it when you run the setup.

### 3. Add Your Recipes

Run the interactive setup:
```bash
python3 setup_recipes.py
```

This will guide you through adding recipes from:
- A text file with URLs (one per line)
- Individual URLs
- A folder of PDF files
- Individual PDF files
- **A folder of recipe photos/images (JPG, PNG, etc.)**
- **Individual recipe images**

### 4. Search Your Recipes

```bash
python3 search_recipes.py
```

Then enter ingredients separated by commas:
```
Search ingredients: chicken, rice noodles, coconut milk
```

Or search directly from command line:
```bash
python3 search_recipes.py chicken "rice noodles" "coconut milk"
```

## 📁 File Structure

```
recipe_processor.py   # Core library (scraping, AI processing, database)
setup_recipes.py      # Interactive setup wizard
search_recipes.py     # Recipe search interface
requirements.txt      # Python dependencies
recipes.db           # SQLite database (created automatically)
```

## 💡 Usage Examples

### Example 1: URLs from a file

Create a text file `my_recipes.txt`:
```
https://example.com/recipes/first-recipe
https://example.com/recipes/second-recipe
https://example.com/recipes/third-recipe
```

Then run:
```bash
python3 setup_recipes.py
# Choose option 1 and enter: my_recipes.txt
```

### Example 2: Process PDFs

Place your PDF recipes in a folder (e.g., `recipe_pdfs/`), then:
```bash
python3 setup_recipes.py
# Choose option 3 and enter: recipe_pdfs/
```

### Example 3: Process Recipe Photos

Take photos of your recipe cards or handwritten recipes, put them in a folder (e.g., `recipe_photos/`):
```bash
python3 setup_recipes.py
# Choose option 5 and enter: recipe_photos/
```

**Supported formats:** JPG, JPEG, PNG, GIF, WEBP
**Works with:** Printed recipes, handwritten recipe cards, screenshots, scanned documents!

### Example 4: Programmatic usage

```python
from recipe_processor import RecipeProcessor

# Initialize
processor = RecipeProcessor(api_key="your-key-here")

# Add a recipe from URL
processor.process_url("https://example.com/recipes/...")

# Add from an image
processor.process_image_file("recipe_photo.jpg")

# Add all images from a folder
processor.process_images_from_folder("my_recipe_photos/")

# Search
results = processor.search_recipes(["chicken", "rice noodles", "coconut milk"])
for recipe in results:
    print(recipe['title'])
```

## 🔍 How Search Works

The search looks for recipes that contain **ALL** the ingredients you specify:
- Searches are case-insensitive
- Partial matches work (e.g., "chicken" matches "chicken breast")
- Matches ingredient names or recipe titles, not unrelated text from the source page
- Only returns recipes matching every term you listed

**Example:**
- Search: `chicken, coconut milk`
- ✅ Matches: "Thai Chicken Curry" (has both)
- ❌ No match: "Chicken Stir Fry" (missing coconut milk)

## 💰 Cost Estimate

Using Claude API (Sonnet model):
- ~$0.01-0.02 per recipe processed
- Processing 50 recipes ≈ $0.50-$1.00
- Processing 200 recipes ≈ $2-$4

This is a **one-time cost** for building your database. Searching is free (runs locally).

## 🛠️ Troubleshooting

**"No module named 'anthropic'"**
- Run: `pip install -r requirements.txt`

**"No API client available"**
- Set your ANTHROPIC_API_KEY environment variable
- Or enter it when prompted by setup_recipes.py

**"Error scraping URL"**
- The website may block automated access or have changed its page layout
- Try processing the recipe as a PDF instead (print to PDF from your browser)

**"Error reading image"**
- Ensure the image format is supported (JPG, PNG, GIF, WEBP)
- Check that the file isn't corrupted
- Try converting the image to JPG if you're having issues

**Image extraction quality tips:**
- Use clear, well-lit photos
- Ensure text is readable and in focus
- For handwritten recipes, write clearly
- Multiple photos of the same recipe? Process the clearest one

**"No recipes found"**
- Check spelling of ingredients
- Try searching with fewer ingredients
- Verify recipes were successfully added (check console output during setup)

## 📊 Database Schema

The SQLite database has three tables:

**recipes** - Basic recipe info
- title, source_url, cook_time, servings, cuisine, protein_type, meal_category, and photo data

**ingredients** - Individual ingredients
- recipe_id, ingredient_name, quantity, category, and subsection label

**instructions** - Step-by-step directions
- recipe_id, step_number, instruction

Meal categories are suggested as **Breakfast**, **Lunch**, **Dinner**, or **Dessert**. They can be filtered in the browser app.

## 🔄 Adding More Recipes Later

Just run `setup_recipes.py` again! It will add new recipes to your existing database without duplicating.

## 🎯 Next Steps

The browser search interface is available with `app.py`; follow [README_WEB.md](README_WEB.md) to run it. Other possible additions include meal planning, grocery lists, recipe exports, and nutritional information.

## 📝 Notes

- The AI extraction works best with well-formatted recipes
- PDFs with complex layouts may need manual verification
- Database file (`recipes.db`) can be backed up like any file
- You can view/edit the database with any SQLite viewer

## 🤝 Support

Questions? Check the code comments in `recipe_processor.py` for detailed documentation.

---

**Happy cooking! 🍳**
