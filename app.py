#!/usr/bin/env python3
"""
Recipe Search Web App
Flask web interface for searching your recipe database.
Run: python app.py  then open http://127.0.0.1:5000
"""

from pathlib import Path
import os

from flask import Flask, Response, abort, redirect, render_template, request, url_for

from recipe_processor import MEAL_CATEGORIES, RECIPE_OWNERS, RecipeProcessor

app = Flask(__name__)

DATABASE_PATH = os.environ.get("RECIPE_DB_PATH") or str(
    Path(__file__).resolve().with_name("recipes.db")
)
API_KEY_PATH = Path(__file__).with_name(".anthropic_key")

# Global processor used for read-only search (doesn't require API key)
search_processor = RecipeProcessor(db_path=DATABASE_PATH)


def load_api_key() -> str:
    """Load the local Anthropic key without exposing it to the browser."""
    try:
        api_key = API_KEY_PATH.read_text(encoding="utf-8-sig").strip()
    except OSError as exc:
        raise RuntimeError(
            f"Could not read the local API key file at {API_KEY_PATH}: {exc}"
        ) from exc
    if not api_key:
        raise ValueError(f"The local API key file is empty: {API_KEY_PATH}")
    return api_key


@app.route("/")
def index():
    """Home page with search form"""
    return render_template("index.html", recipe_owners=RECIPE_OWNERS)


@app.route("/search", methods=["GET", "POST"])
def search():
    """Search recipes by ingredients, meal category, or both."""
    ingredients_str = request.form.get("ingredients", "") or request.args.get("ingredients", "")
    ingredients = [x.strip() for x in ingredients_str.split(",") if x.strip()]
    category = request.form.get("category") or request.args.get("category", "all")
    if category not in ("all", *MEAL_CATEGORIES):
        abort(400)
    original_owner = (
        request.form.get("original_owner")
        or request.args.get("original_owner", "all")
    )
    if original_owner not in ("all", *RECIPE_OWNERS):
        abort(400)

    deleted_title = request.args.get("deleted")
    results = []
    has_search = (
        bool(ingredients)
        or category != "all"
        or original_owner != "all"
        or bool(deleted_title)
        or request.method == "POST"
    )
    if has_search:
        results = search_processor.search_recipes(
            ingredients,
            category=None if category == "all" else category,
            original_owner=(
                None if original_owner == "all" else original_owner
            ),
        )
    return render_template(
        "results.html",
        ingredients=ingredients,
        selected_category=category,
        selected_owner=original_owner,
        recipe_owners=RECIPE_OWNERS,
        has_search=has_search,
        results=results,
        query_string=ingredients_str,
        deleted_title=deleted_title,
    )


@app.route("/recipe/<int:recipe_id>/delete", methods=["POST"])
def delete_recipe(recipe_id):
    """Permanently delete one recipe and return to the current search."""
    if request.form.get("confirmed") != "yes":
        abort(400)
    category = request.form.get("category", "all")
    original_owner = request.form.get("original_owner", "all")
    if category not in ("all", *MEAL_CATEGORIES):
        abort(400)
    if original_owner not in ("all", *RECIPE_OWNERS):
        abort(400)

    title = search_processor.delete_recipe(recipe_id)
    if title is None:
        abort(404)
    return redirect(url_for(
        "search",
        ingredients=request.form.get("ingredients", ""),
        category=category,
        original_owner=original_owner,
        deleted=title,
    ))


@app.route("/recipe/<int:recipe_id>/image")
@app.route("/recipe/<int:recipe_id>/image/<int:page_number>")
def recipe_image(recipe_id, page_number=1):
    """Serve a locally stored recipe photo."""
    image = search_processor.get_recipe_image(recipe_id, page_number)
    if not image:
        abort(404)
    return Response(
        image[0],
        mimetype=image[1] or "image/jpeg",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@app.route("/admin", methods=["GET", "POST"])
def admin():
    """
    Simple admin page to run the same loading options as setup_recipes.py:
    - Process website recipe URLs
    - Process PDFs
    - Process images
    - Process Word (.docx) recipes

    This is intended for local use only.
    """
    status = None
    error = None

    if request.method == "POST":
        action = request.form.get("action") or ""
        path = (request.form.get("path") or "").strip()
        original_owner = (request.form.get("original_owner") or "").strip() or None

        try:
            if original_owner is not None and original_owner not in RECIPE_OWNERS:
                raise ValueError("Please choose a valid original recipe owner.")
            admin_processor = RecipeProcessor(
                db_path=DATABASE_PATH,
                api_key=load_api_key(),
                original_owner=original_owner,
            )

            # URL-based options
            if action == "url_single":
                if not path:
                    raise ValueError("Please enter a Website Recipe URL.")
                admin_processor.process_url(path)
                status = f"Processed Website Recipe URL: {path}"

            elif action == "url_file":
                if not path:
                    raise ValueError("Please enter a path to a text file with URLs.")
                if not Path(path).exists():
                    raise ValueError(f"File not found: {path}")
                admin_processor.process_urls_from_file(path)
                status = f"Processed URLs from file: {path}"

            # PDF options
            elif action == "pdf_single":
                if not path:
                    raise ValueError("Please enter a path to a PDF file.")
                if not Path(path).exists():
                    raise ValueError(f"File not found: {path}")
                if not admin_processor.process_pdf(path):
                    raise RuntimeError(
                        "The PDF was not added. Check the Flask terminal for details "
                        "and verify that a valid Anthropic API key was provided."
                    )
                status = f"Added recipe from PDF: {path}"

            elif action == "pdf_folder":
                if not path:
                    raise ValueError("Please enter a path to a folder with PDFs.")
                if not Path(path).exists():
                    raise ValueError(f"Folder not found: {path}")
                admin_processor.process_pdfs_from_folder(path)
                status = f"Processed all PDFs in folder: {path}"

            # Image options
            elif action == "image_single":
                if not path:
                    raise ValueError("Please enter a path to an image file.")
                if not Path(path).exists():
                    raise ValueError(f"File not found: {path}")
                if Path(path).suffix.lower() == ".pdf":
                    if not admin_processor.process_pdf(path):
                        raise RuntimeError(
                            "The PDF was not added. Check the Flask terminal for "
                            "image extraction or Claude API errors."
                        )
                    status = f"Added recipe from PDF: {path}"
                else:
                    if not admin_processor.process_image_file(path):
                        raise RuntimeError(
                            "The image was not added. Check the Flask terminal for "
                            "image extraction or Claude API errors."
                        )
                    status = f"Processed image file: {path}"

            elif action == "image_folder":
                if not path:
                    raise ValueError("Please enter a path to a folder with images.")
                if not Path(path).exists():
                    raise ValueError(f"Folder not found: {path}")
                admin_processor.process_images_from_folder(path)
                status = f"Processed all images in folder: {path}"

            # Word (.docx) options
            elif action == "docx_single":
                if not path:
                    raise ValueError("Please enter a path to a Word (.docx) file.")
                if not Path(path).exists():
                    raise ValueError(f"File not found: {path}")
                if Path(path).suffix.lower() != ".docx":
                    raise ValueError(
                        "Only .docx Word files are supported. Open this .doc file in "
                        "Word and use Save As to convert it to a .docx file."
                    )
                if not admin_processor.process_docx(path):
                    raise RuntimeError(
                        "The Word document was not added. Check the Flask terminal "
                        "for extraction or Claude API errors and verify the local API key."
                    )
                status = f"Added recipe from Word file: {path}"

            elif action == "docx_folder":
                if not path:
                    raise ValueError("Please enter a path to a folder with Word (.docx) files.")
                if not Path(path).exists():
                    raise ValueError(f"Folder not found: {path}")
                admin_processor.process_docx_from_folder(path)
                status = f"Processed all Word (.docx) files in folder: {path}"

            else:
                raise ValueError("Please choose an action.")

        except Exception as exc:  # noqa: BLE001
            error = str(exc)

    return render_template(
        "admin.html",
        status=status,
        error=error,
        recipe_owners=RECIPE_OWNERS,
    )


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
