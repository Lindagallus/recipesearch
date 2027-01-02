#!/usr/bin/env python3
"""
Recipe Database Builder
Processes website recipe URLs and recipe files to build a searchable database.
"""

import sqlite3
import json
import re
from pathlib import Path
from typing import List, Dict, Optional, Tuple
import requests
from bs4 import BeautifulSoup
import anthropic
import PyPDF2
from docx import Document as DocxDocument
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph as DocxParagraph
from docx.table import Table as DocxTable
import os
import base64
import zipfile
from PIL import Image, ImageOps, UnidentifiedImageError
import io
from urllib.parse import urljoin, urlparse

MEAL_CATEGORIES = ("Breakfast", "Lunch", "Dinner", "Dessert")
RECIPE_OWNERS = ("Florence Page", "Anja Gallus", "Linda Gallus")


def infer_meal_category(title: str, ingredients: List[Dict]) -> Optional[str]:
    """Suggest a meal category from common recipe names and ingredient clues."""
    title_text = (title or "").casefold()
    ingredient_names = []
    for ingredient in ingredients or []:
        if isinstance(ingredient, dict):
            ingredient = ingredient.get("name", "")
        ingredient_names.append(str(ingredient).casefold())
    ingredient_text = " ".join(ingredient_names)
    recipe_text = f"{title_text} {ingredient_text}"

    if re.search(
        r"\b(breakfast|scrambled eggs?|omelets?|omelettes?|pancakes?|waffles?|"
        r"french toast|oatmeal|porridge|granola|cereal|muffins?|hash browns?|smoothies?)\b",
        recipe_text,
    ):
        return "Breakfast"
    if re.search(r"\b(salads?|sandwich(?:es)?|melts?|wraps?|panini)\b", title_text):
        return "Lunch"
    if re.search(r"\b(pies?|cakes?|cookies?|brownies|dessert|tarts?|crumbles?)\b", title_text):
        return "Dessert"
    return "Dinner" if title_text else None


class RecipeProcessor:
    def __init__(
        self,
        db_path: str = "recipes.db",
        api_key: Optional[str] = None,
        original_owner: Optional[str] = None,
    ):
        """Initialize the recipe processor with database and API connections"""
        if original_owner is not None and original_owner not in RECIPE_OWNERS:
            raise ValueError(f"Unknown recipe owner: {original_owner}")
        self.db_path = db_path
        self.original_owner = original_owner
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if self.api_key:
            self.client = anthropic.Anthropic(api_key=self.api_key)
        else:
            self.client = None
            print("Warning: No API key provided. Set ANTHROPIC_API_KEY environment variable or pass api_key parameter.")
        self._init_database()
    
    def _init_database(self):
        """Create the SQLite database schema"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Create recipes table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS recipes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                source_type TEXT,
                source_url TEXT,
                cook_time TEXT,
                servings TEXT,
                cuisine TEXT,
                protein_type TEXT,
                full_text TEXT,
                image_url TEXT,
                image_data BLOB,
                image_mime_type TEXT,
                meal_category TEXT,
                original_owner TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        recipe_columns = {
            row[1] for row in cursor.execute("PRAGMA table_info(recipes)")
        }
        for column, column_type in (
            ("image_url", "TEXT"),
            ("image_data", "BLOB"),
            ("image_mime_type", "TEXT"),
            ("meal_category", "TEXT"),
            ("original_owner", "TEXT"),
        ):
            if column not in recipe_columns:
                cursor.execute(f"ALTER TABLE recipes ADD COLUMN {column} {column_type}")
        
        # Create ingredients table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS ingredients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recipe_id INTEGER,
                ingredient_name TEXT NOT NULL,
                quantity TEXT,
                category TEXT,
                section TEXT,
                FOREIGN KEY (recipe_id) REFERENCES recipes (id)
            )
        ''')

        ingredient_columns = {
            row[1] for row in cursor.execute("PRAGMA table_info(ingredients)")
        }
        if "section" not in ingredient_columns:
            cursor.execute("ALTER TABLE ingredients ADD COLUMN section TEXT")
        
        # Create instructions table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS instructions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recipe_id INTEGER,
                step_number INTEGER,
                instruction TEXT,
                FOREIGN KEY (recipe_id) REFERENCES recipes (id)
            )
        ''')

        cursor.execute('''
            CREATE TABLE IF NOT EXISTS recipe_images (
                recipe_id INTEGER NOT NULL,
                page_number INTEGER NOT NULL,
                image_data BLOB NOT NULL,
                image_mime_type TEXT,
                PRIMARY KEY (recipe_id, page_number),
                FOREIGN KEY (recipe_id) REFERENCES recipes (id)
            )
        ''')

        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_recipes_meal_category "
            "ON recipes (meal_category)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_recipes_original_owner "
            "ON recipes (original_owner)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_ingredients_recipe_id "
            "ON ingredients (recipe_id)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_instructions_recipe_id "
            "ON instructions (recipe_id)"
        )

        uncategorized = cursor.execute("""
            SELECT r.id, r.title, i.ingredient_name
            FROM recipes r
            LEFT JOIN ingredients i ON i.recipe_id = r.id
            WHERE r.meal_category IS NULL
            ORDER BY r.id, i.id
        """).fetchall()
        recipes_to_classify = {}
        for recipe_id, title, ingredient_name in uncategorized:
            recipe = recipes_to_classify.setdefault(
                recipe_id, {"title": title, "ingredients": []}
            )
            if ingredient_name:
                recipe["ingredients"].append(ingredient_name)
        for recipe_id, recipe in recipes_to_classify.items():
            meal_category = infer_meal_category(
                recipe["title"], recipe["ingredients"]
            )
            if meal_category:
                cursor.execute(
                    "UPDATE recipes SET meal_category = ? WHERE id = ?",
                    (meal_category, recipe_id),
                )
        
        conn.commit()
        conn.close()
        print(f"Database initialized at {self.db_path}")
    
    def scrape_hellofresh_url(self, url: str) -> Dict:
        """Extract text and an optional photo from a website recipe URL."""
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            response = requests.get(url, headers=headers, timeout=10)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Extract raw text content
            # Recipe websites use different layouts, so collect the page text.
            text_content = soup.get_text(separator='\n', strip=True)
            image_url = None
            image_tag = (
                soup.find("meta", property="og:image")
                or soup.find("meta", attrs={"name": "twitter:image"})
                or soup.find("meta", itemprop="image")
            )
            if image_tag and image_tag.get("content"):
                candidate = urljoin(url, image_tag["content"])
                if urlparse(candidate).scheme in ("http", "https"):
                    image_url = candidate
            
            return {
                'source_type': 'hellofresh_url',
                'source_url': url,
                'raw_content': text_content[:5000],  # Limit to 5000 chars
                'image_url': image_url,
            }
        except Exception as e:
            print(f"Error scraping {url}: {e}")
            return None
    
    def extract_pdf_text(self, pdf_path: str) -> Dict:
        """Extract text and the largest embedded image from each of the first two PDF pages."""
        try:
            with open(pdf_path, 'rb') as file:
                reader = PyPDF2.PdfReader(file)
                text = ""
                page_images = []
                for page_number, page in enumerate(reader.pages):
                    if page_number == 2:
                        break
                    text += (page.extract_text() or "") + "\n"
                    largest_page_image = None
                    try:
                        for pdf_image in page.images:
                            image_data = pdf_image.data
                            if image_data and (
                                largest_page_image is None
                                or len(image_data) > len(largest_page_image[0])
                            ):
                                extension = Path(pdf_image.name).suffix.lower()
                                image_mime_type = {
                                    ".jpg": "image/jpeg",
                                    ".jpeg": "image/jpeg",
                                    ".png": "image/png",
                                    ".gif": "image/gif",
                                    ".webp": "image/webp",
                                }.get(extension, "image/jpeg")
                                largest_page_image = (
                                    image_data,
                                    image_mime_type,
                                )
                    except Exception as e:
                        print(f"Note: could not extract an embedded PDF image: {e}")
                    if largest_page_image:
                        page_images.append({
                            "image_data": largest_page_image[0],
                            "image_mime_type": largest_page_image[1],
                        })
                
                source_info = {
                    'source_type': 'pdf',
                    'source_url': pdf_path,
                    'raw_content': text[:5000]  # Limit to 5000 chars
                }
                if page_images:
                    source_info['page_images'] = page_images
                    source_info['image_data'] = page_images[0]['image_data']
                    source_info['image_mime_type'] = (
                        page_images[0]['image_mime_type']
                    )
                return source_info
        except Exception as e:
            print(f"Error reading PDF {pdf_path}: {e}")
            return None

    def _normalize_pdf_image(self, image_bytes: bytes) -> Tuple[bytes, str]:
        """Convert an embedded PDF image to a Claude-compatible RGB JPEG."""
        try:
            with Image.open(io.BytesIO(image_bytes)) as source_image:
                source_image.load()
                image = ImageOps.exif_transpose(source_image).convert("RGB")
                output = io.BytesIO()
                image.save(output, format="JPEG", quality=90, optimize=True)
            return output.getvalue(), "image/jpeg"
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise ValueError(f"Could not decode embedded PDF image: {exc}") from exc
    
    def _iter_docx_blocks(self, doc):
        """Yield paragraphs and tables in document order (so ingredients before instructions are preserved)."""
        body = doc.element.body
        for child in body.iterchildren():
            if child.tag == qn('w:p'):
                yield DocxParagraph(child, doc)
            elif child.tag == qn('w:tbl'):
                yield DocxTable(child, doc)

    def _extract_docx_images(self, docx_path: str) -> List[Dict]:
        """Extract embedded images from a Word (.docx) file. Returns list of {image_data: base64, image_format: media_type}."""
        result = []
        ext_to_media = {
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.gif': 'image/gif',
            '.webp': 'image/webp',
        }
        try:
            with zipfile.ZipFile(docx_path, 'r') as z:
                for name in z.namelist():
                    if not name.startswith('word/media/'):
                        continue
                    ext = os.path.splitext(name)[1].lower()
                    media_type = ext_to_media.get(ext, 'image/jpeg')
                    data = z.read(name)
                    if len(data) < 100:  # skip tiny/placeholder images
                        continue
                    result.append({
                        'image_data': base64.standard_b64encode(data).decode('utf-8'),
                        'image_format': media_type,
                    })
        except Exception as e:
            print(f"Note: could not extract images from Word doc: {e}")
        return result

    def extract_docx_text(self, docx_path: str) -> Optional[Dict]:
        """Extract text and embedded images from a Word (.docx) file in document order."""
        try:
            doc = DocxDocument(docx_path)
            parts = []
            for block in self._iter_docx_blocks(doc):
                if isinstance(block, DocxParagraph):
                    if block.text.strip():
                        parts.append(block.text.strip())
                else:
                    for row in block.rows:
                        row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                        if row_text:
                            parts.append(row_text)
            text = "\n".join(parts)
            images = self._extract_docx_images(docx_path)
            return {
                'source_type': 'docx',
                'source_url': docx_path,
                'raw_content': text[:8000] if text else "",
                'images': images,
            }
        except Exception as e:
            print(f"Error reading Word doc {docx_path}: {e}")
            return None
    
    def process_image(self, image_path: str) -> Dict:
        """Process an image file (photo or scanned recipe)"""
        try:
            # Read and encode image
            with open(image_path, 'rb') as f:
                image_data = f.read()
            
            # Detect image format
            image_format = None
            if image_path.lower().endswith(('.jpg', '.jpeg')):
                image_format = 'image/jpeg'
            elif image_path.lower().endswith('.png'):
                image_format = 'image/png'
            elif image_path.lower().endswith('.gif'):
                image_format = 'image/gif'
            elif image_path.lower().endswith('.webp'):
                image_format = 'image/webp'
            else:
                # Try to detect format using PIL
                try:
                    img = Image.open(io.BytesIO(image_data))
                    format_map = {'JPEG': 'image/jpeg', 'PNG': 'image/png', 'GIF': 'image/gif', 'WEBP': 'image/webp'}
                    image_format = format_map.get(img.format, 'image/jpeg')
                except:
                    image_format = 'image/jpeg'  # Default fallback
            
            # Encode to base64
            image_base64 = base64.standard_b64encode(image_data).decode('utf-8')
            
            return {
                'source_type': 'image',
                'source_url': image_path,
                'image_data': image_base64,
                'image_bytes': image_data,
                'image_format': image_format
            }
        except Exception as e:
            print(f"Error reading image {image_path}: {e}")
            return None
    
    @staticmethod
    def _extract_json_object(response_text: str) -> Optional[Dict]:
        decoder = json.JSONDecoder()
        for start, character in enumerate(response_text):
            if character != "{":
                continue
            try:
                result, _ = decoder.raw_decode(response_text, start)
            except json.JSONDecodeError:
                continue
            if isinstance(result, dict):
                return result
        return None

    def classify_with_ai(self, raw_content: str = None, image_data: Dict = None, image_list: List[Dict] = None) -> Optional[Dict]:
        """Use Claude API to extract and classify recipe information from text and/or images (e.g. Word doc with embedded image)."""
        if not self.client:
            print("Error: No API client available. Please set ANTHROPIC_API_KEY.")
            return None
        
        prompt_text = """Extract recipe information from this content and return it as a JSON object.

Return a JSON object with this exact structure:
{
  "title": "Recipe name",
  "cook_time": "e.g., 30 min",
  "servings": "e.g., 2 servings",
  "cuisine": "e.g., Asian, Italian, Mexican, American, etc.",
  "protein_type": "chicken, beef, pork, fish, seafood, vegetarian, vegan, or none",
  "meal_category": "Breakfast, Lunch, Dinner, Dessert, or null if it cannot be classified",
  "ingredients": [
    {"name": "ingredient name", "quantity": "amount", "category": "protein/vegetable/grain/dairy/spice/other", "section": "ingredient subsection"}
  ],
  "instructions": [
    "Step 1 text",
    "Step 2 text"
  ]
}

Be thorough in extracting ALL ingredients from the recipe. List every ingredient with its quantity if given.
Preserve ingredient subsection headings (such as "For the loaf" or "Balsamic Apple Glaze") in the "section" field for each ingredient under that heading. Keep the headings and ingredients in source order. Use an empty string for "section" when there are no subsections.
Suggest the most common meal category based on the recipe name and ingredients. Use only Breakfast, Lunch, Dinner, or Dessert; use Dessert for pies, cakes, cookies, and other sweets. Use null only when the recipe cannot reasonably be classified.
If the content includes both text and images (e.g. a Word doc with an inserted recipe photo), use BOTH: extract from the text and from any recipe image.
If information is missing, use "unknown" or leave empty array.
Return ONLY the JSON object, no other text."""

        try:
            # Build message content from text and/or one or more document images.
            if image_list:
                message_content = []
                if raw_content:
                    message_content.append({
                        "type": "text",
                        "text": f"""Recipe content from document (text below; images follow):

{raw_content}

---
Use the text above and all following document images to extract the full recipe."""
                    })
                else:
                    message_content.append({
                        "type": "text",
                        "text": "The following image(s) were extracted from a document. Use all the images to extract the full recipe."
                    })
                for img in image_list:
                    message_content.append({
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": img['image_format'],
                            "data": img['image_data']
                        }
                    })
                message_content.append({"type": "text", "text": prompt_text})
            elif image_data:
                message_content = []
                if raw_content:
                    message_content.append({
                        "type": "text",
                        "text": f"Recipe text extracted from the PDF:\n\n{raw_content}",
                    })
                message_content.extend([
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": image_data['image_format'],
                            "data": image_data['image_data']
                        }
                    },
                    {"type": "text", "text": prompt_text},
                ])
            else:
                # Text only
                message_content = f"""Recipe text:
{raw_content or '(no text)'}

{prompt_text}"""
            
            message = self.client.messages.create(
                model="claude-sonnet-5-6",
                max_tokens=2000,
                messages=[{"role": "user", "content": message_content}]
            )
            
            response_text = "\n".join(
                block.text for block in message.content if block.type == "text"
            )
            if not response_text:
                print("Claude API response did not contain a text block")
                return None

            recipe_data = self._extract_json_object(response_text)
            if recipe_data is None:
                print("Claude response did not contain a valid JSON object")
                return None
            return recipe_data
                
        except Exception as e:
            print(f"Error calling Claude API or handling its response: {e}")
            return None
    
    def save_recipe(self, recipe_data: Dict, source_info: Dict) -> bool:
        """Save a recipe to the database"""
        title = str(recipe_data.get('title') or '').strip()
        title_is_unknown = title.casefold() in {
            '',
            'unknown',
            'unknown recipe',
            'untitled',
            'untitled recipe',
        }
        if title_is_unknown or not (
            recipe_data.get('ingredients') or recipe_data.get('instructions')
        ):
            print(
                "Error: Recipe extraction returned no usable title, "
                "ingredients, or instructions; recipe was not saved."
            )
            return False

        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        try:
            meal_category = recipe_data.get('meal_category')
            if isinstance(meal_category, str):
                meal_category = next(
                    (category for category in MEAL_CATEGORIES
                     if category.casefold() == meal_category.strip().casefold()),
                    None,
                )
            else:
                meal_category = None
            if meal_category is None and 'meal_category' not in recipe_data:
                meal_category = infer_meal_category(
                    recipe_data.get('title', ''),
                    recipe_data.get('ingredients', []),
                )

            # Insert recipe
            cursor.execute('''
                INSERT INTO recipes (
                    title, source_type, source_url, cook_time, servings, cuisine,
                    protein_type, full_text, image_url, image_data, image_mime_type,
                    meal_category, original_owner
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                recipe_data.get('title', 'Unknown Recipe'),
                source_info['source_type'],
                source_info['source_url'],
                recipe_data.get('cook_time', ''),
                recipe_data.get('servings', ''),
                recipe_data.get('cuisine', ''),
                recipe_data.get('protein_type', ''),
                source_info['raw_content'],
                source_info.get('image_url'),
                source_info.get('image_data'),
                source_info.get('image_mime_type'),
                meal_category,
                self.original_owner,
            ))
            
            recipe_id = cursor.lastrowid

            for page_number, image in enumerate(
                source_info.get('additional_images', []), start=2
            ):
                cursor.execute('''
                    INSERT INTO recipe_images (
                        recipe_id, page_number, image_data, image_mime_type
                    )
                    VALUES (?, ?, ?, ?)
                ''', (
                    recipe_id,
                    page_number,
                    image['image_data'],
                    image['image_mime_type'],
                ))
            
            # Insert ingredients (normalize: AI may return list of dicts or list of strings)
            raw_ingredients = recipe_data.get('ingredients', [])
            if isinstance(raw_ingredients, str):
                raw_ingredients = [s.strip() for s in raw_ingredients.replace(',', '\n').splitlines() if s.strip()]
            for ing in raw_ingredients:
                if isinstance(ing, dict):
                    name = (ing.get('name') or '').strip()
                    quantity = (ing.get('quantity') or '').strip()
                    category = ing.get('category') or 'other'
                    section = (ing.get('section') or '').strip()
                else:
                    name = str(ing).strip()
                    quantity = ''
                    category = 'other'
                    section = ''
                if not name:
                    continue
                cursor.execute('''
                    INSERT INTO ingredients (recipe_id, ingredient_name, quantity, category, section)
                    VALUES (?, ?, ?, ?, ?)
                ''', (recipe_id, name, quantity, category, section))
            
            # Insert instructions
            for idx, instruction in enumerate(recipe_data.get('instructions', []), 1):
                cursor.execute('''
                    INSERT INTO instructions (recipe_id, step_number, instruction)
                    VALUES (?, ?, ?)
                ''', (recipe_id, idx, instruction))
            
            conn.commit()
            print(f"✓ Saved recipe: {recipe_data.get('title', 'Unknown')}")
            return True
            
        except Exception as e:
            print(f"Error saving recipe: {e}")
            conn.rollback()
            return False
        finally:
            conn.close()

    def delete_recipe(self, recipe_id: int) -> Optional[str]:
        """Permanently delete a recipe and all of its related data."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            row = cursor.execute(
                "SELECT title FROM recipes WHERE id = ?", (recipe_id,)
            ).fetchone()
            if row is None:
                conn.rollback()
                return None

            for table in ("ingredients", "instructions", "recipe_images"):
                cursor.execute(
                    f"DELETE FROM {table} WHERE recipe_id = ?", (recipe_id,)
                )
            deleted = cursor.execute(
                "DELETE FROM recipes WHERE id = ?", (recipe_id,)
            ).rowcount
            if deleted != 1:
                raise RuntimeError(
                    f"Expected to delete recipe {recipe_id}; deleted {deleted} rows."
                )
            conn.commit()
            return row[0]
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    
    def process_url(self, url: str):
        """Process one Website Recipe URL."""
        print(f"\nProcessing Website Recipe URL: {url}")
        source_info = self.scrape_hellofresh_url(url)
        if source_info:
            recipe_data = self.classify_with_ai(raw_content=source_info['raw_content'])
            if recipe_data:
                self.save_recipe(recipe_data, source_info)
    
    def process_pdf(self, pdf_path: str) -> bool:
        """Process a single PDF file"""
        print(f"\nProcessing PDF: {pdf_path}")
        source_info = self.extract_pdf_text(pdf_path)
        if not source_info:
            return False

        pdf_images = source_info.get('page_images') or []
        if not pdf_images and source_info.get('image_data'):
            pdf_images = [{
                'image_data': source_info['image_data'],
                'image_mime_type': source_info.get(
                    'image_mime_type', 'image/jpeg'
                ),
            }]

        normalized_images = []
        for pdf_image in pdf_images:
            try:
                image_bytes, image_format = self._normalize_pdf_image(
                    pdf_image['image_data']
                )
            except ValueError as exc:
                print(f"Error preparing PDF image {pdf_path}: {exc}")
                return False
            normalized_images.append({
                'image_data': image_bytes,
                'image_mime_type': image_format,
            })

        image_list = [{
            'image_data': base64.standard_b64encode(image['image_data']).decode(
                'utf-8'
            ),
            'image_format': image['image_mime_type'],
        } for image in normalized_images]
        if normalized_images:
            source_info['image_data'] = normalized_images[0]['image_data']
            source_info['image_mime_type'] = (
                normalized_images[0]['image_mime_type']
            )
            source_info['additional_images'] = normalized_images[1:]

        recipe_data = self.classify_with_ai(
            raw_content=source_info.get('raw_content') or None,
            image_list=image_list or None,
        )
        if not recipe_data:
            return False
        return self.save_recipe(recipe_data, source_info)
    
    def process_docx(self, docx_path: str) -> bool:
        """Process a single Word (.docx) file (text and any embedded recipe images)."""
        print(f"\nProcessing Word doc: {docx_path}")
        source_info = self.extract_docx_text(docx_path)
        if not source_info:
            return False
        raw_content = source_info.get('raw_content') or ''
        images = source_info.get('images') or []
        if not raw_content and not images:
            print(f"  (No text or images found in {docx_path}; skipping)")
            return False
        recipe_data = self.classify_with_ai(
            raw_content=raw_content if raw_content else None,
            image_list=images if images else None,
        )
        if not recipe_data:
            return False
        save_info = dict(source_info)
        if images:
            save_info['image_data'] = base64.standard_b64decode(images[0]['image_data'])
            save_info['image_mime_type'] = images[0]['image_format']
        return self.save_recipe(recipe_data, save_info)
    
    def process_docx_from_folder(self, folder_path: str):
        """Process all Word (.docx) files in a folder"""
        docx_files = list(Path(folder_path).glob("*.docx"))
        print(f"Found {len(docx_files)} Word (.docx) files to process")
        for docx_file in docx_files:
            self.process_docx(str(docx_file))
    
    def process_image_file(self, image_path: str) -> bool:
        """Process a single image file (photo or scanned recipe)"""
        if Path(image_path).suffix.lower() == ".pdf":
            return self.process_pdf(image_path)

        print(f"\nProcessing image: {image_path}")
        source_info = self.process_image(image_path)
        if not source_info:
            return False
        recipe_data = self.classify_with_ai(image_data=source_info)
        if not recipe_data:
            return False
        # Store image info but remove base64 data before saving.
        save_info = {
            'source_type': source_info['source_type'],
            'source_url': source_info['source_url'],
            'raw_content': f"[Image file: {image_path}]",
            'image_data': source_info['image_bytes'],
            'image_mime_type': source_info['image_format'],
        }
        return self.save_recipe(recipe_data, save_info)
    
    def process_urls_from_file(self, file_path: str):
        """Process multiple URLs from a text file (one per line)"""
        with open(file_path, 'r') as f:
            urls = [line.strip() for line in f if line.strip()]
        
        print(f"Found {len(urls)} URLs to process")
        for url in urls:
            self.process_url(url)
    
    def process_pdfs_from_folder(self, folder_path: str):
        """Process all PDFs in a folder"""
        pdf_files = list(Path(folder_path).glob("*.pdf"))
        print(f"Found {len(pdf_files)} PDF files to process")
        
        for pdf_file in pdf_files:
            self.process_pdf(str(pdf_file))
    
    def process_images_from_folder(self, folder_path: str):
        """Process all image files in a folder"""
        image_extensions = ['*.jpg', '*.jpeg', '*.png', '*.gif', '*.webp', '*.JPG', '*.JPEG', '*.PNG']
        image_files = []
        for ext in image_extensions:
            image_files.extend(list(Path(folder_path).glob(ext)))
        
        print(f"Found {len(image_files)} image files to process")
        
        for image_file in image_files:
            self.process_image_file(str(image_file))
    
    def search_recipes(
        self,
        ingredients: List[str],
        category: Optional[str] = None,
        original_owner: Optional[str] = None,
    ) -> List[Dict]:
        """Search by ingredients, meal category, and/or original recipe owner.

        Returned recipe dicts include:
        - basic metadata (title, cook time, cuisine, etc.)
        - full ingredient list
        - full instructions list (step_number + text)
        """
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        if category is not None and category not in MEAL_CATEGORIES:
            conn.close()
            raise ValueError(f"Unknown meal category: {category}")
        if original_owner is not None and original_owner not in RECIPE_OWNERS:
            conn.close()
            raise ValueError(f"Unknown recipe owner: {original_owner}")
        
        # Avoid matching unrelated recipes mentioned in scraped page content.
        term_clause = """(
            LOWER(r.title) LIKE ? OR
            EXISTS (SELECT 1 FROM ingredients i WHERE i.recipe_id = r.id AND LOWER(i.ingredient_name) LIKE ?)
        )"""
        # For each search term we need 2 placeholders: title and ingredient.
        clauses = [term_clause for _ in ingredients]
        params = []
        for ing in ingredients:
            pattern = f'%{ing.lower()}%'
            params.extend([pattern, pattern])
        if category:
            clauses.append("r.meal_category = ?")
            params.append(category)
        if original_owner:
            clauses.append("r.original_owner = ?")
            params.append(original_owner)
        query = f'''
            SELECT r.id, r.title, r.cook_time, r.servings, r.cuisine,
                   r.protein_type, r.source_url, r.meal_category,
                   r.original_owner, r.image_url,
                   r.image_data IS NOT NULL
            FROM recipes r
            {'WHERE ' + ' AND '.join(clauses) if clauses else ''}
            ORDER BY r.title
        '''
        cursor.execute(query, params)
        
        results = []
        recipes_by_id = {}
        for row in cursor.fetchall():
            recipe = {
                'id': row[0],
                'title': row[1],
                'cook_time': row[2],
                'servings': row[3],
                'cuisine': row[4],
                'protein_type': row[5],
                'source_url': row[6],
                'meal_category': row[7],
                'original_owner': row[8],
                'image_url': row[9] or (
                    f"/recipe/{row[0]}/image" if row[10] else None
                ),
                'image_urls': [],
                'ingredients': [],
                'ingredient_sections': [],
                'instructions': [],
            }
            if recipe['image_url']:
                recipe['image_urls'].append(recipe['image_url'])
            recipes_by_id[recipe['id']] = recipe
            results.append(recipe)

        recipe_ids = list(recipes_by_id)
        for offset in range(0, len(recipe_ids), 900):
            batch = recipe_ids[offset:offset + 900]
            placeholders = ','.join('?' for _ in batch)
            cursor.execute(f'''
                SELECT recipe_id, page_number
                FROM recipe_images
                WHERE recipe_id IN ({placeholders})
                ORDER BY recipe_id, page_number
            ''', batch)
            for recipe_id, page_number in cursor.fetchall():
                recipes_by_id[recipe_id]['image_urls'].append(
                    f"/recipe/{recipe_id}/image/{page_number}"
                )

        for offset in range(0, len(recipe_ids), 900):
            batch = recipe_ids[offset:offset + 900]
            placeholders = ','.join('?' for _ in batch)
            cursor.execute(f'''
                SELECT recipe_id, ingredient_name, quantity, section
                FROM ingredients
                WHERE recipe_id IN ({placeholders})
                ORDER BY recipe_id, id
            ''', batch)
            for recipe_id, name, quantity, section_name in cursor.fetchall():
                recipe = recipes_by_id[recipe_id]
                ingredient = {
                    'name': name,
                    'quantity': quantity,
                    'section': section_name or '',
                }
                recipe['ingredients'].append(ingredient)
                if (
                    not recipe['ingredient_sections']
                    or recipe['ingredient_sections'][-1]['name'] != ingredient['section']
                ):
                    recipe['ingredient_sections'].append({
                        'name': ingredient['section'],
                        'ingredients': [],
                    })
                recipe['ingredient_sections'][-1]['ingredients'].append(ingredient)

        for offset in range(0, len(recipe_ids), 900):
            batch = recipe_ids[offset:offset + 900]
            placeholders = ','.join('?' for _ in batch)
            cursor.execute(f'''
                SELECT recipe_id, step_number, instruction
                FROM instructions
                WHERE recipe_id IN ({placeholders})
                ORDER BY recipe_id, step_number
            ''', batch)
            for recipe_id, step_number, instruction in cursor.fetchall():
                recipes_by_id[recipe_id]['instructions'].append({
                    'step': step_number,
                    'text': instruction,
                })
        
        conn.close()
        return results

    def get_recipe_image(
        self, recipe_id: int, page_number: int = 1
    ) -> Optional[Tuple[bytes, str]]:
        """Return a stored recipe page image and MIME type, if present."""
        conn = sqlite3.connect(self.db_path)
        try:
            if page_number == 1:
                row = conn.execute(
                    "SELECT image_data, image_mime_type FROM recipes WHERE id = ?",
                    (recipe_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT image_data, image_mime_type
                    FROM recipe_images
                    WHERE recipe_id = ? AND page_number = ?
                    """,
                    (recipe_id, page_number),
                ).fetchone()
            return row if row and row[0] else None
        finally:
            conn.close()


def main():
    """Example usage"""
    print("Recipe Search Database Builder")
    print("=" * 50)
    
    # Initialize processor
    processor = RecipeProcessor()
    
    print("\nUsage examples:")
    print("1. Process a single URL:")
    print('   processor.process_url("https://example.com/recipes/...")')
    print("\n2. Process URLs from a file:")
    print('   processor.process_urls_from_file("my_urls.txt")')
    print("\n3. Process PDFs from a folder:")
    print('   processor.process_pdfs_from_folder("recipe_pdfs/")')
    print("\n4. Process images from a folder:")
    print('   processor.process_images_from_folder("recipe_photos/")')
    print("\n5. Process a single image:")
    print('   processor.process_image_file("recipe_photo.jpg")')
    print("\n6. Search for recipes:")
    print('   results = processor.search_recipes(["chicken", "rice noodles", "coconut milk"])')
    print("\nIMPORTANT: Set your ANTHROPIC_API_KEY environment variable first!")
    print("   export ANTHROPIC_API_KEY='your-api-key-here'")
    print("\nSupported image formats: JPG, PNG, GIF, WEBP")
    print("Works with photos, screenshots, and scanned documents!")


if __name__ == "__main__":
    main()
