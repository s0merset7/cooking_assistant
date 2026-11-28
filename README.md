
# 🍳 Digital Sous-Chef Project Roadmap
IDK WTF I'm doing so there is going to be a LOT of AI assistance here :P

## 🧠 Overview
The **Digital Sous-Chef** is a voice-activated, locally hosted cooking assistant that can:
- Store, categorize, and modify recipes (from URLs or manually).
- Help during cooking through conversational guidance.
- Learn from user feedback and track personal notes, adjustments, and ratings.
- Operate hands-free via repurposed Echo Dots or Raspberry Pi voice assistants.

The long-term goal: **a private, personalized JARVIS for the kitchen.**

---

## 🧩 Core Objectives

1. **Recipe Intelligence**
   - Import recipes from URLs (auto-scraping all metadata).
   - Categorize and tag recipes with attributes like:
     - Dish Type (pasta, soup, etc.)
     - Rating (0–5 stars)
     - Dish Ethnicity (Italian, Mexican, etc.)
     - Type of Meal (lunch, dinner, dessert, etc.)
   - Support structured data storage and easy retrieval.
   - Export to printable recipe cards (for physical collections).

2. **Conversational Cooking Assistant**
   - Interact via natural speech (voice recognition + TTS).
   - Guide user through steps with “Next,” “Repeat,” and “Explain” commands.
   - Modify recipes verbally and log personal notes for future reference.
   - Suggest substitutes and explain cooking terminology or techniques.
   - Recommend meals based on available ingredients or mood.

3. **Self-Hosted Voice AI**
   - Fully local speech-to-text (STT) and text-to-speech (TTS).
   - Custom wake word (e.g. “Hey Sous-Chef”).
   - Optional use of reflashed Echo Dots or Raspberry Pi for microphones/speakers.
   - Privacy-first design (no cloud dependence unless chosen).

4. **LLM-Powered Reasoning**
   - Natural language understanding (NLU) to interpret intent.
   - Routing via MCP-like server to determine action (query, edit, explain, etc.).
   - Conversational context retention (“remind me what we did last time with the lasagna”).

---

## 🧱 Project Phases

### **Phase 1 – Foundation: Recipe Data & Storage** ✅ *Complete – see [Phase 1 guide](#-phase-1-guide) below*
**Goal:** Build local infrastructure for recipe ingestion, tagging, and export.

**Features:**
- URL-based recipe scraper → JSON/SQLite storage.
- CLI or web UI for browsing and editing recipes.
- Printable recipe card generator (PDF format).
- Support for tagging (dish type, meal type, rating, ethnicity).

**Tech Stack:**
- Python (FastAPI or Flask)
- SQLite (or PostgreSQL later)
- BeautifulSoup / Recipe-Scraper library
- Jinja2 + WeasyPrint (for recipe cards)

---

### **Phase 2 – Assistant Core (Text-Based MCP Layer)**
**Goal:** Enable natural language interaction through text (as a POC).

**Features:**
- Natural command parsing (e.g. “Add 1 tsp more salt to spaghetti recipe”).
- Context-aware query routing (search, edit, explain).
- Chat-style UI for interacting with recipes.

**Tech Stack:**
- FastAPI backend
- LangChain or LlamaIndex for intent classification
- Local LLM (Mistral, LLaMA 3) or GPT-4 API
- Redis for short-term context memory
- Streamlit or lightweight React frontend

---

### **Phase 3 – Voice Integration**
**Goal:** Add voice interaction pipeline (speech input/output).

**Features:**
- Voice commands for querying and modifying recipes.
- Step-by-step cooking narration.
- Local TTS (e.g. Coqui or Piper) and STT (e.g. Vosk or Whisper.cpp).
- Optional Alexa Skill integration for cloud-based testing.

**Tech Stack:**
- Speech-to-Text: Whisper.cpp / Vosk
- Text-to-Speech: Coqui TTS / Piper
- Rhasspy or Porcupine for wake-word detection
- Raspberry Pi or Echo Dot hardware bridge

---

### **Phase 4 – Hardware Integration**
**Goal:** Create standalone local device(s) for the kitchen.

**Features:**
- Repurpose old Amazon Echo Dots (if reflashing possible) **or**
- Raspberry Pi voice node with mic + speaker
- Local network connection to sous-chef server
- Simple OLED or LED indicator for active listening and feedback

**Tech Stack:**
- Raspberry Pi OS / Debian
- Flask or MQTT bridge for device-server communication
- GPIO or USB-based mic/speaker module
- Optional enclosure design (3D printed or Echo Dot repurposed shell)

---

### **Phase 5 – Advanced Personalization**
**Goal:** Make the sous-chef adaptive and “learn” user preferences.

**Features:**
- Track frequently used ingredients, timing adjustments, and taste notes.
- Suggest recipe variations based on past edits.
- Dynamic substitution recommendations.
- Support for user profiles (dietary preferences, allergies, etc.).

**Tech Stack:**
- Machine learning for ingredient similarity
- Embedding search for recipe similarity (FAISS / Chroma)
- Persistent memory system (PostgreSQL + vector DB)
- Fine-tuned conversational model (optional)

---

## ⚙️ System Architecture (Conceptual)

```

Voice Input  ─┐
▼
[ Speech-to-Text ]
▼
[ MCP Interpreter ]
├──> Recipe DB (query, edit, retrieve)
├──> LLM Assistant (explanations, substitutions)
├──> Context Memory (Redis / DB)
└──> TTS Output
▼
[ Audio Output (speaker) ]

```

---

## 🧩 Future Ideas
- “Pantry mode”: scan or speak your ingredients and get matching recipes.
- “Cook with me” sessions that walk you through the recipe step-by-step.
- Meal planning integration (weekly schedule, grocery list exports).
- Mobile companion app for browsing and editing recipes on the go.
- AI-generated recipes based on custom constraints (flavor, time, skill level).

---

## 🧰 Development Notes
- Emphasis on **privacy and local control.**
- Modular architecture (each subsystem replaceable/upgradable).
- Fallback to cloud APIs allowed only if explicitly enabled.
- Design for **voice-first UX** but test via text interface initially.
- Code in Python (backend) + React (frontend).

---

---

## 📘 Phase 1 Guide

Phase 1 is a local recipe library: import → store → browse/edit → print cookbook-style cards. Everything runs on your machine;
the only network traffic is fetching recipe pages and their photos when *you* ask it to.

### Quick start

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python sous_chef_cli.py import-md Recipe_Collection   # load the Notion markdown export
.venv/bin/python sous_chef_cli.py enrich                        # fill in missing steps/ingredients/photos from each recipe's link
.venv/bin/python sous_chef_cli.py serve                         # open http://127.0.0.1:8000
```

Cards need WeasyPrint's system libraries (Pango); `pdftotext` (poppler-utils) is only used by the tests.

### Command line

| Command | What it does |
|---|---|
| `import-md <dir>` | Imports every `.md` file under `<dir>`. Safe to re-run (never duplicates). Writes `import_report.csv`. |
| `enrich` | For recipes with a link but missing ingredients/steps/photo, scrapes the page and fills **only the gaps**. Writes `enrich_report.csv`. |
| `fetch-images` | Downloads missing photos (recipe-schema image, else the page's `og:image`). |
| `import-url <url>` | Adds one recipe from a web page (with its photo). |
| `list [query]` / `show <id>` | Search and print recipes in the terminal. |
| `card <id> [-o file.pdf]` | Writes the printable card. |
| `serve [--port N] [--host H]` | Starts the web UI. |

Global options (before the command): `--db sqlite:///recipes.db` and `--images images`.

### Web UI

- **Browse**: thumbnails, text search (title, ingredients, tags), filters for dish type, meal type, cuisine, minimum rating, made/not made.
- **Recipe page**: photo, tags, rating, source, ingredients (with groups like "Sauce"), steps, dated notes log, *Print card (PDF)*.
- **Add/Edit**: rating, meal type, dish type and ethnicity are dropdowns. The tag dropdowns are pre-filled from
  `sous_chef/presets.py` plus everything already in your library, and each has an **Add new** box. **Source** accepts a URL *or* free text
  ("Grandma", "Joy of Cooking p.212"). Upload, replace or remove the picture. One ingredient/step per line; a line ending in `:` starts a group.
- **Import from URL** page, same as the CLI command.

### Printable cards

7 × 5 in landscape PDF, two sides.

- **Front**: title and tags on top, photo on the left, ingredients on the right (plus rating, servings, time under the photo).
- **Back**: instructions in the largest type that fits, your notes, 2 ruled lines for handwriting, and a source line. If the source is a link it
  prints as the site name only ("https://www.foodandwine.com/…" → *Food and Wine*); free-text sources print as written.
  Site names come from `sous_chef/sources.py` – add a line there for any site that prints oddly.
- Type size is chosen by *measuring* the real layout, so nothing is clipped. Very long methods (about 2,000+ characters) continue onto an extra page
  rather than shrinking to unreadable type; ingredient-heavy recipes get a smaller photo to make room.

### Data model (`sous_chef/models.py`, SQLite)

`recipes` (title, source_url, source_text, servings, total_time_minutes, rating 1–5 or NULL, made, image_file, image_url, source_file …) ·
`ingredients` (position, **raw text as written**, best-effort quantity/unit/name, group) · `instructions` (position, text, group) ·
`tags` (kind = meal_type | dish_type | ethnicity, value) · `notes` (timestamped log). Older databases are upgraded automatically on open.

### How import works

1. `parse_md.py` reads the Notion export: header fields (Best For, Dish Type, Dish Ethnicity, Rating, Servings, Total Time, Link), Notes,
   Ingredients, Directions/Instructions/Method, sub-headings such as `SAUCE:`. "Havent Made" = unrated and not made.
2. `importer.py` stores each file once (keyed by file path; duplicate URLs are skipped and reported). One bad file never stops the batch.
3. `enrich` / `scraper.py` use `recipe-scrapers` (generic schema.org parsing for unsupported sites). Your own text is **never** overwritten.
4. Imported text is cleaned of Markdown link syntax, `**` markers and invisible Unicode.

### Known limitations

- Some sites (EatingWell, AllRecipes, Food Network, …) answer scripts with **403**, and Instagram pages have no recipe data. The tool reports
  these in `enrich_report.csv` instead of evading the block; add those recipes by hand (paste steps, upload a photo).
- Instagram photos are reel thumbnails (may show a play button).
- Ingredient quantity/unit parsing is best-effort; the raw text is always kept and is what the UI and cards show.
- No users/auth: the web UI is for your own machine/LAN. Don't expose it to the internet.

### Project layout

```
sous_chef/            application package (all logic; CLI and web are thin wrappers)
  models.py service.py   schema + all database operations
  parse_md.py importer.py ingredients.py   Markdown import
  scraper.py images.py sources.py          web scraping, photos, source labels
  cards.py               PDF cards      presets.py   dropdown suggestions
  web/app.py web/templates/              FastAPI app + Jinja templates (card.html is the print layout)
sous_chef_cli.py      command line
tests/                pytest suite (run: .venv/bin/python -m pytest tests)
Recipe_Collection/    your Notion markdown export (source data)
recipes.db, images/   your library (git-ignored - back up!)
archive/              original Notion zip exports (git-ignored)
```

### Testing

`.venv/bin/python -m pytest tests` runs ~75 tests (≈20 s): parser, ingredient parsing, database/service rules, search (incl. wildcard safety),
importer idempotency and failure isolation, scraping from saved HTML (no network), photo validation/storage, DB migration, every web route,
and card rendering (page size, photo only on front, nothing clipped, long-method continuation). One test imports the **real** 79-file
collection and checks specific recipes. Trial results at hand-off: 78 recipes imported; 34 of 57 link-only recipes filled in by scraping;
49 photos; all 80 cards render with every ingredient and step present (76 two-page, 3 three-page, 1 four-page).

---

## 🚀 Next Steps
1. **Phase 2** – text assistant: natural-language commands ("add 1 tsp more salt to the spaghetti recipe") routed to `sous_chef/service.py`,
   which already exposes every operation the assistant will need (search, update, add note…).
2. Fill the remaining 23 recipes that sites blocked (paste steps / upload photos from the web UI).
3. Phase 3+ voice pipeline per the roadmap above.

---

*This roadmap is a living document and will evolve as features are tested and refined.*
