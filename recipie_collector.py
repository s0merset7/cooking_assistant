import json
import os
from datetime import datetime
from recipe_scrapers import scrape_me
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

# ---------- SETTINGS ----------
OUTPUT_DIR = "recipes"
PDF_DIR = "recipe_pdfs"
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(PDF_DIR, exist_ok=True)
# ------------------------------


def scrape_recipe(url: str):
    """Scrape a recipe from a URL and return structured data."""
    scraper = scrape_me(url)
    data = {
        "title": scraper.title(),
        "source_url": url,
        "servings": scraper.yields(),
        "total_time_minutes": scraper.total_time(),
        "ingredients": scraper.ingredients(),
        "instructions": scraper.instructions_list() if hasattr(scraper, "instructions_list") else scraper.instructions().split("\n"),
        "image_url": scraper.image(),
        "date_saved": datetime.now().isoformat()
    }
    return data


def save_json(recipe_data: dict):
    """Save recipe data to a local JSON file."""
    safe_title = recipe_data["title"].replace(" ", "_").replace("/", "-")
    filename = os.path.join(OUTPUT_DIR, f"{safe_title}.json")
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(recipe_data, f, indent=2, ensure_ascii=False)
    print(f"✅ Recipe saved to {filename}")
    return filename


def recipe_to_pdf(recipe_data: dict):
    """Generate a simple printable PDF recipe card."""
    safe_title = recipe_data["title"].replace(" ", "_").replace("/", "-")
    pdf_path = os.path.join(PDF_DIR, f"{safe_title}.pdf")

    c = canvas.Canvas(pdf_path, pagesize=letter)
    width, height = letter
    y = height - 50

    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, y, recipe_data["title"])
    y -= 20

    c.setFont("Helvetica", 10)
    c.drawString(50, y, f"Servings: {recipe_data['servings'] or 'N/A'}")
    y -= 15
    c.drawString(50, y, f"Time: {recipe_data['total_time_minutes']} min")
    y -= 25

    c.setFont("Helvetica-Bold", 12)
    c.drawString(50, y, "Ingredients:")
    y -= 15
    c.setFont("Helvetica", 10)
    for ing in recipe_data["ingredients"]:
        c.drawString(70, y, f"• {ing}")
        y -= 12
        if y < 100:
            c.showPage()
            y = height - 50

    c.setFont("Helvetica-Bold", 12)
    c.drawString(50, y, "Instructions:")
    y -= 15
    c.setFont("Helvetica", 10)
    for step in recipe_data["instructions"]:
        c.drawString(70, y, f"- {step}")
        y -= 12
        if y < 100:
            c.showPage()
            y = height - 50

    c.save()
    print(f"🖨️ PDF saved to {pdf_path}")
    return pdf_path


if __name__ == "__main__":
    url = input("Enter a recipe URL: ").strip()
    recipe = scrape_recipe(url)
    save_json(recipe)
    make_pdf = input("Generate PDF version? (y/n): ").lower().startswith("y")
    if make_pdf:
        recipe_to_pdf(recipe)
