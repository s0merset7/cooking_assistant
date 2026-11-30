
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

### **Phase 2 – Assistant Core (Text-Based MCP Layer)** ✅ *Implemented – see [Phase 2 guide](#-phase-2-guide) below*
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

### Bulk-import file format (starting from scratch)

`import-md <folder>` accepts a folder of Markdown files, **one recipe per file** (subfolders are fine; file names don't matter,
the `# Title` line does). Working examples live in [`examples/`](examples/) and are checked by the test suite.

```markdown
# Weeknight Chicken Fried Rice

Best For: Dinner, Lunch
Dish Type: Rice, Chicken
Dish Ethnicity: Asian
Rating: ⭐⭐⭐⭐
Total Time (Prep+Cook): 30

Notes:
Day-old rice works best. Double the sauce next time.

Servings: 4

Ingredients:

- [ ]  2 cups cooked and chilled rice
- [ ]  1 lb chicken breast, diced
- [ ]  For the Sauce:
- [ ]  3 tbsp soy sauce
- [ ]  1 tbsp oyster sauce

Directions:

1. Mix the sauce ingredients in a small bowl and set aside.
2. Heat the oil in a large pan over high heat and cook the chicken until golden.
3. Return the chicken, pour in the sauce, toss for 2 minutes.

Link: https://example.com/chicken-fried-rice
```

| Part | Rules |
|---|---|
| `# Title` | Required (first heading). If missing, the file name is used. |
| `Best For:` `Dish Type:` `Dish Ethnicity:` | Comma-separated values → meal type / dish type / ethnicity tags. `Unknown` is ignored. Any value is allowed. |
| `Rating:` | One ⭐ per star (1–5), or a digit 1–5. `Havent Made` or blank = unrated and not made. |
| `Total Time (Prep+Cook):` | Minutes, a number. |
| `Servings:` | Free text (`4`, `4-6`). |
| `Notes:` | Free text, saved as the first dated note. |
| `Ingredients:` | One per line, `- [ ] text` or `- text`. A line ending in `:` (`Sauce:`, `For the Sauce:`, `SAUCE:`) starts a **group**. |
| `Directions:` | Numbered (`1.`) or bulleted steps. `Instructions:` and `Method:` also work. Unnumbered lines continue the previous step. |
| `Link:` | A URL (plain or `[text](url)`). Used as the source, and by `enrich` to fill in anything missing. |

Everything except the title is optional. A file needs at least *some* ingredients, steps, a link or notes to be imported;
a blank template is rejected and listed in `import_report.csv`. A link-only file (see `examples/Link_Only_Recipe.md`) is fine:
run `enrich` afterwards to pull the ingredients, steps and photo from that page. Importing the same folder again is safe.

### How import works

1. `parse_md.py` reads the Notion export: header fields (Best For, Dish Type, Dish Ethnicity, Rating, Servings, Total Time, Link), Notes,
   Ingredients, Directions/Instructions/Method, sub-headings such as `SAUCE:`. "Havent Made" = unrated and not made.
2. `importer.py` stores each file once (keyed by file path; duplicate URLs are skipped and reported). One bad file never stops the batch.
3. `enrich` / `scraper.py` use `recipe-scrapers` (generic schema.org parsing for unsupported sites). Your own text is **never** overwritten.
4. Imported text is cleaned of Markdown link syntax, `**` markers and invisible Unicode.

### Known limitations

- Some sites (EatingWell, AllRecipes, Food Network, …) answer scripts with **403**, and Instagram pages have no recipe data. The tool reports
  these in `enrich_report.csv` instead of evading the block; add those recipes by hand (paste steps, upload a photo).
- **36 of the 80 recipes in the library are incomplete, and 26 have no steps at all** — a consequence of the 403s above. Cook-with-me cannot run on a recipe
  with no steps, so this is the single biggest limitation of the assistant, and it is a *data* gap rather than a code one. `python tools/recipes_to_finish.py`
  regenerates **`recipes_to_finish.md`**: a checklist of what each recipe is missing with its source link, followed by a fill-in-the-blanks block per recipe
  (existing ingredients reproduced in place, blanks as `____`). It is written to be filled in on a phone, away from this machine, and bulk-imported later.
  Three have no source link and must come from memory: Khao Soy, Red Velvet Cake, Yolky Gnocci.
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
examples/             sample import files (documented above, tested)
tests/                pytest suite (run: .venv/bin/python -m pytest tests)
Recipe_Collection/    your Notion markdown export (source data)
recipes.db, images/   your library (git-ignored - back up!)
archive/              original Notion zip exports (git-ignored)
```

### Testing

`.venv/bin/python -m pytest tests` runs ~140 tests (≈20 s): parser, ingredient parsing, database/service rules, search (incl. wildcard safety),
importer idempotency and failure isolation, scraping from saved HTML (no network), photo validation/storage, DB migration, every web route,
and card rendering (page size, photo only on front, nothing clipped, long-method continuation). One test imports the **real** 79-file
collection and checks specific recipes. Trial results at hand-off: 78 recipes imported; 34 of 57 link-only recipes filled in by scraping;
49 photos; all 80 cards render with every ingredient and step present (76 two-page, 3 three-page, 1 four-page).

---

## 💬 Phase 2 Guide

A chat assistant that works on your recipe library: find and recommend recipes, change recipes (with preview + undo), save notes,
explain / substitute / scale / convert, and walk you through a recipe step by step.

### Setup

```bash
curl -fsSL https://ollama.com/install.sh | sh      # once (needs sudo)
ollama pull llama3.2:3b                            # ~2 GB, runs on CPU
.venv/bin/python sous_chef_cli.py serve            # then open http://127.0.0.1:8000/chat
.venv/bin/python sous_chef_cli.py chat             # or chat in the terminal
```

Everything runs locally. Environment variables: `SOUS_CHEF_MODEL` (default `llama3.2:3b`), `OLLAMA_HOST`,
`SOUS_CHEF_KNOWLEDGE_DB` (default `knowledge.db`), `SOUS_CHEF_FLAVOR_DB` (default `flavor.db`), `SOUS_CHEF_SEARXNG_URL` (optional web search),
`SOUS_CHEF_CHEFS=off` (skip the weekly chef-sitemap refresh).
> `qwen2.5:3b` produced gibberish on the development laptop (verified file, other models fine), so the default is `llama3.2:3b`.

### What you can say

| Ability | Examples |
|---|---|
| Find / recommend | "what can I make with chicken and rice?" · "Italian dinners" · "anything under 30 minutes" |
| Edit a recipe | "add 1 tsp more salt to the carbonara" · "remove the garlic from the carbonara" · "give the fried rice 5 stars" · "change step 2 of the chili to …" · "tag the chili as spicy" · "set the chili to serve 6" |
| Notes | "note on the chili: needed more cumin" · "note: kids loved it" (uses the recipe you're discussing) |
| Scale / convert | "double the chili" · "scale the carbonara to 8 servings" · "convert 350 F to C" · "how many tbsp in a cup" |
| Substitute / explain | "I'm out of buttermilk" · "what does deglaze mean" · "why rest meat" |
| Cook with me | "let's cook the carbonara", then **next · back · repeat · step 3 · ingredients · explain · timer · stop** (timers appear as buttons) |
| Riff (works mid-cook too) | "something's missing" · "this tastes flat" · "it's too salty" · "what goes with fish sauce?" · "make this more Thai" · "what would go well with lime and pork?" |
| Ask your chefs first | "look up smash burgers" · "what do my chefs say about brining" · any question the assistant is unsure about |

Every recipe page also has an **Ask about this recipe** box.

### How it stays safe
- **Edits are previewed, then confirmed.** The assistant shows a before/after diff; nothing changes until you say *yes* / click **Apply**.
  Every applied edit saves a snapshot first, so **undo** (button or "undo") restores it. Undo can be repeated to walk back several edits.
- The model **never writes to the database**. It only chooses an action (`search_recipes`, `edit_recipe`, …) and fills in arguments; ordinary,
  tested code validates them and does the work. Ambiguous or impossible requests become a question ("which one?"), not a guess.
- Obvious commands (next/back, yes/no/undo, "note on …", "double …", "convert …", "show …") are handled by rules and never wait for the model.
- Scaling and conversion are exact arithmetic in code, never the model's guess. Scaled amounts are a preview; your saved recipe is unchanged.
- If Ollama isn't running you get a plain message, and the rule-based features keep working.

### Code map (`sous_chef/assistant/`)
`engine.py` (dispatch, sessions, confirm/undo, cook mode) · `llm.py` (Ollama + fake backend behind one interface; add a cloud backend here later) ·
`tools.py` (tool schemas) · `edits.py` (plan / diff / apply / snapshot / undo) · `resolver.py` ("the spaghetti recipe" → recipe) ·
`scaling.py`, `units.py` · `substitutions.py` (curated table) · `cook.py` (step navigation, timers) · `knowledge.py` (research library) ·
`flavor.py` (ingredient-pairing data) · `riff.py` (taste-balance advice) · `chefs.py` (favorite-chef lookup) ·
`voice.py` (clean up a speech transcript in, shorten the answer for a speaker out) · `dialog.py` (what the conversation is currently about).
Chat history, pending changes and undo snapshots live in the same SQLite database (`chat_*`, `pending_actions`, `recipe_revisions` tables).

### Built for talking, not typing (Phase 3 groundwork)
The end goal in the roadmap is hands-free: a microphone in the kitchen, no screen, both hands busy. Two modules exist for that,
and they are already load-bearing in the text chat.

**What you say** goes through `voice.py` first, because a transcript is not typing: it has no punctuation, a wake word on the
front, filler in the middle, numbers spelled out, and mistakes. It strips "hey sous-chef" (and the mis-hearing "sue chef"),
drops "um"/"uh", keeps only what follows a correction ("make it five, no wait, four servings" → `make it 4 servings`), and turns
spoken numbers into digits **only where they are quantities** — so "serve eight" becomes `serve 8` while **One** Pot Teriyaki
Chicken Bowl and "convert 1 cup **to** oz" are left exactly alone. A short list of mis-hearings is corrected ("recipie",
"tumeric", "ad a note", "rate it **for** out of five"), each narrow enough that it cannot fire on a real word.

**What it says back** is produced twice. `reply.text` is for the screen and holds everything; `reply.speech` is what a
text-to-speech voice should read. Opening a recipe shows the whole card but says *"Classic Shrimp Scampi, 3 stars, 30 minutes,
serves 4. 4 ingredients and 3 steps. Say 'ingredients', or 'cook it' to start."* Lists are cut to three with "...and 4 more",
URLs and ★ symbols never reach the speaker, and a cooking step is read **in full** — truncating one could drop "remove from heat".

**What it remembers** is `dialog.py`: the food in play, the filters in force, and the recipes *in the order they were read out*.
That is what makes "the second one", "the last one", "the one with the noodles", "something quicker" and "what else" mean
anything. It is deliberately small, explicit and code-owned — the model never writes it. The tool router still sees **no**
conversation history (a 3B model reuses stale filters when it can see them); only open-ended explanations get the thread.

**Speed is the design constraint.** Anything that reaches the model costs seconds on this CPU, which is unusable over a hot pan,
so the common turns are plain Python and instant: searching your library, picking from a list, every cook-mode command, timers,
unit conversions, scaling, notes, ratings, substitutions, riffing, and questions answered from the database ("how long does that
take"). The model is for genuinely open questions.

### Riffing: "something's missing, but I can't place it"
Works while you cook (it never leaves cook-with-me mode) and answers **instantly**, with no model, so it's the same answer every time.
One-time setup: `.venv/bin/python sous_chef_cli.py build-flavor` (downloads three small CSV files from the public
[FlavorGraph](https://github.com/lamypark/FlavorGraph) project, ~5 MB, and builds `flavor.db`; the data is not committed to this repo).

How it decides, in two parts you can read and change in `riff.py`:
1. **What the dish lacks.** Each ingredient line is checked for eight basic roles: acid, salt, umami, fat, fresh herb, heat, sweet, and an aromatic base. A
   missing role becomes a suggestion list. Telling it *how* it tastes switches to the classic fixes: flat → acid/salt; too salty → dilute, then acid or sugar;
   too spicy → fat/dairy; too rich → acid and herbs; too sweet → acid and salt; bitter → salt, sweet, fat.
2. **Which candidate suits THIS dish.** FlavorGraph scores how often ingredients are combined in real recipes (built from a large public recipe collection;
   Park et al., *Scientific Reports* 2021). Candidates are ranked by how strongly they go with what is already in your recipe, and the reply says why
   ("lime juice: a squeeze (goes with fish sauce and ginger in this dish)"). "Make this more Thai" ranks a hand-written signature list for 13 cuisines the same way.
   `what goes with lime and fish sauce?` ranks ingredients that go with all of them.

**Honest limits.** FlavorGraph reflects what people *do* combine, which includes noise (it pairs lime with basmati rice, not just cilantro) and skews toward
the recipes on the internet. Treat results as inspiration to taste against, not rules; the replies say so. The role and cuisine tables are my own
conservative simplifications, not research. The Epicure paper you shared (arXiv 2605.22391) describes a stronger embedding built on FlavorGraph-style data, but its
authors state that code and trained artefacts are not released, so it can't be used directly. If they publish them later, `flavor.py` is the one file to swap.

### Your favorite chefs come first (before any web search)
Your sources are listed in `chef_sources.json` (edit it to add or remove chefs). When you say "look up …", or a question comes back from the model as unsure,
or your library has nothing on it, the assistant checks them in this order: your recipe library → your research library → **your chefs** → the wider web.

What it does and does not do, on purpose:
- **Brian Lagerstrom and The Cooking Guy** publish sitemaps that their robots.txt allows. `refresh-chefs` (or the server, weekly in the background) saves their page
  *titles and links* and nothing else. Your question is matched against those titles **on your computer**, so it is never sent to those sites. You get the title and
  a link back to their page. No recipe text is copied or stored.
- **Fallow Chefs (Substack) and Joshua Weissman** forbid automated copying in their terms, and **Olivia Tiedemann, Marco Pierre White and Adam Byatt** have no site
  of their own. These are never fetched. You get a search link to click yourself (for example a YouTube search for Marco Pierre White).
- **General web search** sends nothing by itself: you get a DuckDuckGo link. If you run your own [SearXNG](https://github.com/searxng/searxng) and set
  `SOUS_CHEF_SEARXNG_URL`, the top results are listed in the chat instead.
- The assistant only adds this block when it's useful: a chef page matches the question, or the model says it's unsure, or you asked explicitly. Confident answers stay clean.
Matching is by page title, so "how to sear a steak" will find nothing if no page is titled like that. In that case you get the search links instead.

### Research library (for your cooking research)
Put `.md` / `.txt` documents in a folder (e.g. `knowledge/`) and run `sous_chef_cli.py index-knowledge knowledge/`. Explanations and substitutions
then include the most relevant passages and cite the file name. This retrieval approach needs no training and is easy to update;
fine-tuning the model is only worth considering if retrieval proves insufficient. *(PDFs: convert to text first; PDF ingestion is a planned addition.)*

### Measured on the development laptop (CPU only, i5-8350U, 15 GB RAM)
Model `llama3.2:3b` (Q4, CPU only). **Latency:** rule-handled commands (next/back, undo, notes, scaling, conversions, substitutions, ratings, "show X")
are instant; a message that needs the model to choose an action takes **~2.5 s** (p90 ~9 s); a written explanation takes **~10 s** (CPU generation speed).

**Accuracy** on `benchmarks/*.json` (104 realistic prompts across search, edit, notes, scale, convert, substitute, cook, show, explain), scored on the
*outcome the user sees* (e.g. the exact before/after of a proposed edit), not just on which tool was chosen:

| Prompt set | First run on unseen prompts | After fixing what that run exposed |
|---|---|---|
| `cooking_questions.json` (34, the original set) | 71% | 34/34 |
| `heldout_questions.json` (24) | 75% | 24/24 |
| `heldout2_questions.json` (24) | 88% | 24/24 |
| `heldout3_questions.json` (22) | 64% | 21/22 (the miss now asks "scale the whole recipe, or change one ingredient?") |

**Conversations are scored separately, and score far lower.** Every set above sends each prompt to a *fresh* session, which is why follow-up bugs survived
them all ("something new that I haven't made" losing the topic, a mid-cook question dropping you out of cooking mode). `benchmarks/voice_dialogues.json` is
70 dialogues / 224 turns replayed turn-by-turn in **one** session, scoring the action chosen, the words that must or must not appear, and — against the
*spoken* form of the reply — whether it is short enough to read aloud:

| Run | Turns | Whole dialogues | Latency (median / p90 / max) |
|---|---|---|---|
| Baseline, before the dialogue work | 55/224 = **25%** | 4/70 = 6% | 2.6 s / 21.1 s / 64.2 s |
| After the voice + dialogue layer | 93/224 = **42%** | 9/70 = 13% | 2.2 s / 11.0 s / 47.2 s |

By tag, latest run: edit 58%, new 55%, context 45%, hard 38%, mid-cook 35%, ASR 35%, riff 25%. This is the honest state of the thing: it handles the common
kitchen turns well and still breaks on more than half of the harder conversations. The median improved while the model got *more* capable because more turns
stop reaching the model at all — the rule layer answers them in 0.0 s. Run it with `python benchmarks/run_dialogues.py` (needs Ollama; `--tag mid-cook`,
`--name`, `--speech` to hear what TTS would say).

**Read this honestly:** the right-hand column is on prompts I then tuned against, so it is optimistic. The left column is the better estimate of how a
3B model copes with phrasing it has not seen: roughly **65–90% (about three in four) correct first time**. A wrong guess is low-risk by design: edits
are previewed and need your confirmation, and "which recipe/ingredient?" questions replace guesses. Each round of failures was fixed in *general* code (e.g.
amounts/units the model puts in the wrong field, "more/extra X", phrasing rules, plural/singular matching), and the rule layer now handles the most
common phrasings without the model. Add your own phrasings to a benchmark file and re-run to keep measuring. A 7-8B model would likely score higher but
answers in 10-30 s on this hardware; swap it with `SOUS_CHEF_MODEL`.

Issues found only by running against the real library and the real model (and fixed): old chat turns leaking into new searches (so routing now sees only
the current message plus the current recipe), a loose "out of" rule hijacking "take the beans out of the chili", the model erasing an ingredient's name when
asked to change its amount, and the model writing tool calls as text.

### Testing
`pytest tests` (251 tests, ~25 s) covers the assistant with a scripted fake model: every edit action with preview → confirm → undo, stale/deleted-recipe cases,
cancel/supersede, rules vs. model routing, resolver ambiguity and typos, search relaxation, scaling/conversion math, cook-mode navigation and timers,
knowledge retrieval, error handling, and the chat HTTP endpoints. Riffing and chef lookups are tested offline with a tiny fixture graph and fake
sitemaps (variant folding, staple filtering, robots.txt and offline handling, never fetching forbidden sites, link-only fallbacks), plus a 52-phrase routing set
(`benchmarks/riff_phrases.json`: 36 riffing phrasings and 16 that must *not* be riffing). First contact with phrasings I had not tuned against: 45/50 caught
or correctly ignored (90%); the misses were fixed in general rules. After adding the riff rules, the model benchmarks were re-run and one regression turned up
("how do I know when oil is hot enough" was read as "too hot"); it is fixed and the sentence is now in the test set. The real-model benchmark is separate:
`python benchmarks/run_benchmark.py` (needs Ollama; edit `benchmarks/cooking_questions.json` to add your own cases).

`tests/test_dialogue.py` tests **conversations** rather than single messages, and does it with a fake model whose script is *empty* — so any turn that needs
the model fails by construction. That is the point: on a kitchen speaker, anything reaching a 3B model on a CPU costs seconds, so the follow-ups people say
most often ("the second one", "how long does that take", "next step", "set a timer for twenty five minutes", "what's 2 cups in tablespoons" mid-step) must be
answered in plain code. `tests/test_voice.py` covers transcript cleanup and the spoken form, including the cases where a "fix" would be *wrong* — `convert 1
cup to oz` must not become `2 oz`, and `one pot teriyaki chicken bowl` must keep its words.

---

## 🚀 Next Steps
1. **Phase 2 follow-ups** – research library ingestion (PDFs), optional cloud model backend, tune prompts from real use, a stronger pairing source if the Epicure authors release theirs.
2. Fill the remaining 23 recipes that sites blocked (paste steps / upload photos from the web UI).
3. Phase 3+ voice pipeline per the roadmap above.

---

*This roadmap is a living document and will evolve as features are tested and refined.*
