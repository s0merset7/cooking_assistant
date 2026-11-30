#!/usr/bin/env python3
"""Real-model benchmark: do realistic prompts reach the right action with the right arguments, and how fast?

Needs Ollama running. Not part of the pytest run.   Usage:  python benchmarks/run_benchmark.py [--model llama3.2:3b] [--out results.json]
"""
import argparse
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sous_chef import service  # noqa: E402
from sous_chef.assistant.engine import Assistant  # noqa: E402
from sous_chef.assistant.llm import LLMError, OllamaBackend  # noqa: E402
from sous_chef.models import make_session_factory  # noqa: E402


class Recording(OllamaBackend):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.log = []

    def chat(self, messages, tools=None, max_tokens=300):
        t = time.time()
        r = super().chat(messages, tools, max_tokens)
        self.log.append({"tools": bool(tools), "call": r.tool_call, "text": r.text, "sec": time.time() - t})
        return r


def build_library(Session):
    with Session() as s:
        mk = lambda **k: service.create_recipe(s, **k)
        mk(title="Spaghetti Carbonara", servings="4", total_time_minutes=25, rating=5, ethnicities=["Italian"], meal_types=["Dinner"],
           ingredients=["1 lb spaghetti", "1 tsp kosher salt", "3 eggs", "3 cloves garlic", "1 cup pecorino"], dish_types=["Pasta"],
           instructions=["Boil pasta.", "Whisk eggs and cheese.", "Toss together."])
        mk(title="Chicken Fried Rice", servings="4", total_time_minutes=20, rating=4, ethnicities=["Asian"], meal_types=["Dinner"],
           ingredients=["2 cups cooked rice", "1 lb chicken", "3 eggs", "1/2 cup peas"], instructions=["Cook chicken.", "Add rice."])
        mk(title="Beef Chili", servings="4", total_time_minutes=90, rating=3, meal_types=["Dinner"],
           ingredients=["1 lb ground beef", "2 tbsp chili powder", "1 can beans"], instructions=["Brown beef.", "Simmer 45 minutes."])
        mk(title="Lemon Cake", servings="8", total_time_minutes=60, meal_types=["Dessert"], dish_types=["Cake"],
           ingredients=["2 cups flour", "1 cup sugar", "2 lemons"], instructions=["Mix.", "Bake 40 minutes."])
        s.commit()


def outcome(case, reply):
    """Outcome check: what the user actually sees (reply text / proposed change), regardless of who produced it."""
    blob = (reply.text + " " + " ".join(f"{a}{b}" for a, b in (reply.pending or {}).get("diff", []))
            + " " + " ".join(r["title"] for r in reply.recipes)).lower()
    for needle in case.get("reply_has", []):
        if needle.lower() not in blob:
            return False, f"result lacks {needle!r}"
    for needle in case.get("reply_not", []):
        if needle.lower() in blob:
            return False, f"result wrongly contains {needle!r}"
    return True, ""


def check(case, bot_log, reply):
    """Return (ok, why). Cases with reply_has/reply_not are judged by outcome; others by the chosen tool + args."""
    exp = case["tool"]
    calls = [x for x in bot_log if x["tools"]]
    if "reply_has" in case or "reply_not" in case:
        return outcome(case, reply)
    if exp == "RULE":
        return (not bot_log, "model was called but a rule should have handled it" if bot_log else "")
    if not calls:
        return False, "no model routing call"
    call = calls[0]["call"]
    got = call.name if call else None
    if exp == "explain":
        if got not in ("explain", "answer", None):
            return False, f"routed to {got}"
        text = (reply.text or "").lower()
        if len(text) < 20:
            return False, "answer too short"
        kws = case.get("keywords") or []
        if kws and not any(k in text for k in kws):
            return False, "answer lacks any expected keyword"
        return True, ""
    if got != exp:
        return False, f"routed to {got}"
    args = {k: str(v).lower() for k, v in (call.arguments or {}).items()}
    blob = json.dumps(call.arguments or {}).lower()
    for k, v in case["args"].items():
        if k == "ingredients":
            if not all(i in blob for i in v):
                return False, f"missing ingredients {v}"
        elif k == "any":
            if not any(i in blob for i in v):
                return False, f"expected one of {v}"
        elif k == "any_action":
            if args.get("action") not in v:
                return False, f"action {args.get('action')}"
        elif v.lower() not in args.get(k, ""):
            return False, f"arg {k}={args.get(k)!r}, wanted {v!r}"
    return True, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--only", default=None, help="run only this category")
    ap.add_argument("--cases", default="cooking_questions.json", help="case file in benchmarks/ (heldout_questions.json = unseen prompts)")
    a = ap.parse_args()
    cases = json.loads((Path(__file__).parent / a.cases).read_text())
    if a.only:
        cases = [c for c in cases if c["cat"] == a.only]
    Session = make_session_factory(f"sqlite:///{tempfile.mkdtemp()}/bench.db")
    build_library(Session)
    be = Recording(a.model)
    bot = Assistant(Session, be)
    print(f"model: {be.name}  cases: {len(cases)}")
    rows = []
    for c in cases:
        be.log.clear()
        t = time.time()
        try:
            reply = bot.handle(None, c["say"])
        except LLMError as e:
            print("LLM ERROR:", e)
            return 1
        sec = time.time() - t
        ok, why = check(c, be.log, reply)
        rows.append({**c, "ok": ok, "why": why, "sec": round(sec, 1), "reply": reply.text[:160]})
        print(f"{'PASS' if ok else 'FAIL'} {sec:5.1f}s [{c['cat']:9}] {c['say'][:58]:58} {why}")
    by = {}
    for r in rows:
        by.setdefault(r["cat"], []).append(r["ok"])
    print("\nAccuracy by category:")
    for k, v in by.items():
        print(f"  {k:10} {sum(v)}/{len(v)}")
    allok = [r["ok"] for r in rows]
    secs = [r["sec"] for r in rows]
    print(f"\nOVERALL {sum(allok)}/{len(allok)} = {100*sum(allok)/len(allok):.0f}%   median {statistics.median(secs):.1f}s   p90 {sorted(secs)[int(len(secs)*0.9)-1]:.1f}s   max {max(secs):.1f}s")
    if a.out:
        Path(a.out).write_text(json.dumps({"model": be.name, "rows": rows}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
