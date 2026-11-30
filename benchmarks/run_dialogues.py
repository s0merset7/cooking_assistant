#!/usr/bin/env python3
"""Score the assistant on whole CONVERSATIONS, not one-off prompts.

Every earlier benchmark here sent each question to a fresh session, which is why follow-up bugs ("what about with pork",
"something new") survived them all. This one replays each dialogue turn by turn in a single session, exactly as a voice
loop would, and checks three things per turn:
  * the action it chose (reply.kind) matches what the turn asked for,
  * the words it must / must not say,
  * that the answer is short enough to be spoken aloud, where the turn says so.

Usage:  PYTHONPATH=. python benchmarks/run_dialogues.py [--db DB] [--tag context] [--out results.json] [--quiet]
Needs Ollama running unless SOUS_CHEF_LLM=fake.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sous_chef.assistant.chefs import ChefIndex          # noqa: E402
from sous_chef.assistant.engine import Assistant         # noqa: E402
from sous_chef.assistant.flavor import FlavorBase        # noqa: E402
from sous_chef.assistant.knowledge import KnowledgeBase  # noqa: E402
from sous_chef.assistant.llm import OllamaBackend        # noqa: E402
from sous_chef.assistant.voice import speakable          # noqa: E402
from sous_chef.models import make_session_factory        # noqa: E402

HERE = Path(__file__).resolve().parent


def sentences(text: str) -> int:
    body = re.sub(r"https?://\S+", "", text or "")
    bullets = [ln for ln in body.splitlines() if ln.strip().startswith(("•", "-", "*"))]
    prose = "\n".join(ln for ln in body.splitlines() if not ln.strip().startswith(("•", "-", "*")))
    return len([p for p in re.split(r"(?<=[.!?])\s+|\n", prose) if p.strip()]) + len(bullets)


def check(turn: dict, reply, expect_mode: str = "") -> list[str]:
    """Return the reasons this turn failed; empty means it passed."""
    bad = []
    if expect_mode and reply.mode != expect_mode:
        bad.append(f"mode={reply.mode} wanted {expect_mode}")
    if (want_step := turn.get("expected_step")) and reply.kind.startswith("cook"):
        shown = re.search(r"step (\d+) of", (reply.text or "").lower())
        if not shown or int(shown.group(1)) != want_step:
            bad.append(f"on step {shown.group(1) if shown else '?'} wanted {want_step}")
    want = turn.get("allow_kinds") or ([turn["kind"]] if turn.get("kind") else [])
    if want and reply.kind not in want:
        bad.append(f"kind={reply.kind or '-'} wanted {'/'.join(want)}")
    low = (reply.text or "").lower()
    for s in turn.get("must_include", []):
        if s.lower() not in low:
            bad.append(f"missing {s!r}")
    for s in turn.get("must_not_include", []):
        if s.lower() in low:
            bad.append(f"said {s!r}")
    # Length is judged on what a SPEAKER would read out (reply.speech), not the screen text: the web page can carry a
    # full ingredient list, but a voice reading 34 lines aloud is useless.
    if (cap := turn.get("max_sentences")) and (n := sentences(reply.speech or reply.text)) > cap:
        bad.append(f"{n} spoken sentences > {cap}")
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=".scratch/live_new.db")
    ap.add_argument("--set", default=str(HERE / "voice_dialogues.json"))
    ap.add_argument("--tag", default="", help="only dialogues carrying this tag")
    ap.add_argument("--name", default="", help="only dialogues whose name contains this")
    ap.add_argument("--out", default="")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--speech", action="store_true", help="also print the text-to-speech version of each reply")
    args = ap.parse_args()

    data = json.loads(Path(args.set).read_text(encoding="utf-8"))
    dialogues = [d for d in data["dialogues"]
                 if (not args.tag or args.tag in d.get("tags", [])) and (not args.name or args.name in d["name"])]

    Session = make_session_factory(f"sqlite:///{args.db}")
    bot = Assistant(Session, OllamaBackend(os.environ.get("SOUS_CHEF_MODEL", "llama3.2:3b")),
                    KnowledgeBase(os.environ.get("SOUS_CHEF_KNOWLEDGE_DB", ".scratch/none_k.db")),
                    flavor=FlavorBase("flavor.db"), chefs=ChefIndex("chefs_cache.db"))

    results, t_all = [], time.time()
    for d in dialogues:
        sid, turns, cooking = None, [], False
        for turn in d["turns"]:
            # A hands-free invariant the corpus can't state per-turn: once cooking has started, an interruption
            # (a question, a substitution, a timer) must NOT drop us out of cooking mode.
            expect_mode = "cooking" if (cooking and "mid-cook" in d.get("tags", [])
                                        and turn.get("kind") != "cook_stop") else ""
            t0 = time.time()
            try:
                reply = bot.handle(sid, turn["say"])
                err = ""
            except Exception as e:                     # a crash is a failure, not a reason to stop the run
                reply, err = None, f"{type(e).__name__}: {e}"
            took = time.time() - t0
            sid = reply.session_id if reply else sid
            bad = [err] if err else check(turn, reply, expect_mode)
            if reply is not None:
                cooking = reply.mode == "cooking"
            turns.append({"say": turn["say"], "want": turn.get("kind") or turn.get("allow_kinds"),
                          "mode": reply.mode if reply else "-",
                          "got": reply.kind if reply else "-", "ok": not bad, "why_fail": bad,
                          "seconds": round(took, 2), "text": (reply.text if reply else "")})
            if not args.quiet:
                mark = "ok  " if not bad else "FAIL"
                print(f"[{mark}] ({took:4.1f}s) {d['name']}: {turn['say'][:70]}")
                if bad:
                    print(f"         -> {'; '.join(bad)}")
                    print("         | " + (reply.text if reply else "").replace("\n", "\n         | ")[:400])
                elif args.speech and reply:
                    print("         🔊 " + (reply.speech or speakable(reply.text)).replace("\n", " / ")[:200])
        results.append({"name": d["name"], "tags": d.get("tags", []), "turns": turns,
                        "ok": all(t["ok"] for t in turns)})

    flat = [t for r in results for t in r["turns"]]
    passed = sum(t["ok"] for t in flat)
    print(f"\nTURNS      {passed}/{len(flat)} = {passed / max(1, len(flat)):.0%}")
    whole = sum(r["ok"] for r in results)
    print(f"DIALOGUES  {whole}/{len(results)} = {whole / max(1, len(results)):.0%}  (every turn right)")
    times = sorted(t["seconds"] for t in flat)
    if times:
        print(f"LATENCY    median {times[len(times) // 2]:.1f}s   p90 {times[int(len(times) * 0.9)]:.1f}s   "
              f"max {times[-1]:.1f}s   over-3s {sum(x > 3 for x in times)}/{len(times)}")
    by_tag: dict[str, list[bool]] = {}
    for r in results:
        for tag in r["tags"]:
            by_tag.setdefault(tag, []).extend(t["ok"] for t in r["turns"])
    for tag, oks in sorted(by_tag.items(), key=lambda kv: sum(kv[1]) / len(kv[1])):
        print(f"  {tag:<10} {sum(oks)}/{len(oks)} = {sum(oks) / len(oks):.0%}")
    print(f"total {time.time() - t_all:.0f}s")
    if args.out:
        Path(args.out).write_text(json.dumps({"results": results}, indent=1), encoding="utf-8")
        print(f"wrote {args.out}")
    return 0 if passed == len(flat) else 1


if __name__ == "__main__":
    raise SystemExit(main())
