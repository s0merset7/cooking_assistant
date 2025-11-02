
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

### **Phase 1 – Foundation: Recipe Data & Storage**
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

## 🚀 Next Steps
1. Finalize database schema (Phase 1).
2. Implement basic recipe scraper and CLI interface.
3. Create FastAPI backend + simple recipe browser UI.
4. Begin designing the MCP interpreter prototype for text commands.
5. Plan voice pipeline integration.

---

*This roadmap is a living document and will evolve as features are tested and refined.*
```