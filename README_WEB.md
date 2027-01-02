# Recipe Search - Web & Word version

The local Flask app lets you search recipes, filter by meal category and original owner, and add recipes from Website Recipe URLs or local files.

## First-time setup (Windows PowerShell)

Open PowerShell in the repository folder. Create the virtual environment and install dependencies once:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If `.venv` already exists and the app has been working, skip setup.

Recipe imports need an Anthropic Developer API key in `.anthropic_key` beside `app.py`. Put only the key in that file. It is ignored by Git and is not sent to the browser. Searching does not require an API key.

## Start, stop, and restart Flask

Run this from the repository folder:

```powershell
.\.venv\Scripts\python.exe .\app.py
```

Open **http://127.0.0.1:5000/**. The app listens only on this computer.

To stop Flask, focus the PowerShell window running it and press **Ctrl+C**. To restart after a code or database change, run the start command again in that window. Avoid starting multiple Flask instances.

By default, the app uses the `recipes.db` beside `app.py`, regardless of the current folder. To use another database, set its path in the same PowerShell window before starting:

```powershell
$env:RECIPE_DB_PATH = 'C:\path\to\recipes.db'
```

## Search recipes

1. Enter ingredients separated by commas, such as `chicken, rice`.
2. Optionally choose a meal category (**Breakfast**, **Lunch**, **Dinner**, or **Dessert**) and/or an original owner (**Florence Page**, **Anja Gallus**, or **Linda Gallus**).
3. Select **Search recipes**. Every ingredient term must match the recipe title or an ingredient. Owner and meal filters can be combined with each other and with ingredients, or used alone.

You can choose filters without entering ingredients. Leave ingredients blank and choose **All categories** and **All owners** to browse the full collection. Meal categories are suggestions; new imports use recipe classification and existing recipes are initially classified from their titles and ingredients.

To print a single result, select **Print** beside its title. The printout contains only that recipe and omits its photo.

To remove a recipe, select **Delete** beside its title, then choose **Yes, delete permanently** in the confirmation dialog. Choosing **No, cancel** leaves it in the database. Confirmed deletion permanently removes the recipe, its ingredients, instructions, and images.

To remove a recipe, select **Delete** beside its title, then choose **Yes, delete permanently** in the confirmation dialog. The recipe and its ingredients, instructions, and images are permanently removed from the database.

## Add recipes

1. Choose **Add recipes** in the navigation.
2. Select one Website Recipe URL, a text file of URLs, a PDF, an image, or a Word document.
3. Enter the URL or full path on the computer running Flask.
4. Choose the original owner (**Florence Page**, **Anja Gallus**, or **Linda Gallus**), or leave **Other / not specified** selected. The app does not guess recipe owners. This owner label applies to every recipe added by that submission.
5. Submit the form.

The Admin form accepts paths; it is not a browser file picker. A URL-list `.txt` file should contain one full Website Recipe URL per line. URL import reads the recipe page text; some websites may block automated access, so use a PDF or image if a page cannot be processed. Word imports support `.docx`, not the older `.doc` format; open `.doc` files in Word and use **Save As** to convert them.

PDF imports examine at most the first two pages. For scanned or handwritten recipes, the app sends the largest embedded image from each of those pages for recipe extraction. Both pages are combined into one recipe result, and both page images are displayed on its result card.

Recipe photos are shown when available, and ingredient subsection headings are preserved. The **Ingredient alternatives** link opens FoodSubs in a new tab.

## Troubleshooting

- **A recipe is missing:** By default, Flask searches the `recipes.db` beside `app.py`. If `RECIPE_DB_PATH` is set in the PowerShell window that started Flask, confirm it points to the intended database.
- **An import reports an API error:** Check that `.anthropic_key` contains an active Developer API key. Never paste the key into the browser or chat.
- **The page does not show a recent change:** Stop Flask with **Ctrl+C**, start it again from the repository folder, then refresh **http://127.0.0.1:5000/**.
- **The page is on another port:** This app's default address is port 5000; make sure the browser is showing the Flask instance you restarted.
