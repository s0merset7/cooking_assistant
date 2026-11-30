"""The assistant: message in -> Reply out. Rules handle unambiguous commands; the model only picks a tool."""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .. import service
from ..models import ChatMessage, ChatSession, PendingAction, Recipe
from . import chefs as chefs_mod, cook, dialog, edits, riff, scaling, substitutions, units, voice
from .chefs import ChefIndex
from .flavor import FlavorBase
from .knowledge import KnowledgeBase
from .llm import LLMBackend, LLMError, ToolCall
from .resolver import fold as resolver_fold, resolve_recipe
from .tools import TOOLS

SYSTEM = (
    "You are Sous-Chef, a kitchen assistant for the user's personal recipe library. "
    "Pick exactly ONE tool for the user's message. Use search_recipes to find recipes, edit_recipe to change a recipe, "
    "add_note to record what happened when cooking, scale_recipe for servings, convert_units for unit conversions, "
    "substitute for ingredient swaps, start_cooking to walk through a recipe, show_recipe to display one, "
    "and explain for any other cooking question."
)
EXPLAIN_SYSTEM = (
    "You are an experienced, practical home-cooking teacher. Answer in at most 3 short sentences. "
    "Be accurate; if you are not sure, say so rather than guessing. Use food-safety-correct advice."
)
YES = re.compile(r"^(yes|y|yep|yeah|yup|confirm|confirmed|do it|apply|apply it|ok|okay|sure|go ahead|looks good)[.!]*$", re.I)
NO = re.compile(r"^(no|n|nope|cancel|never ?mind|discard|don'?t|stop)[.!]*$", re.I)


@dataclass
class Reply:
    text: str
    session_id: int = 0
    recipes: list[dict] = field(default_factory=list)      # [{id, title}] for the UI to link
    links: list[dict] = field(default_factory=list)        # [{title, url, source}] pages on the chefs' own sites
    pending: dict | None = None                            # {id, summary, diff:[[sign,text],...]}
    timers: list[dict] = field(default_factory=list)
    recipe_id: int | None = None
    mode: str = "chat"
    kind: str = ""                                         # action label: search / show / missing / cook_step ...
    speech: str = ""                                       # the same answer as a speaker would read it (voice.speakable)
    error: bool = False

    def as_dict(self) -> dict:
        return self.__dict__.copy()


_ACTION_SYNONYMS = {
    "add": "add_ingredient", "increase": "adjust_amount", "decrease": "adjust_amount", "reduce": "adjust_amount",
    "more": "adjust_amount", "less": "adjust_amount", "adjust": "adjust_amount", "change_amount": "adjust_amount",
    "update_amount": "adjust_amount", "modify": "adjust_amount", "set": "set_amount", "change": "set_amount",
    "update": "set_amount", "remove": "remove_ingredient", "delete": "remove_ingredient", "drop": "remove_ingredient",
    "replace": "set_ingredient", "swap": "set_ingredient", "rate": "set_rating", "rating": "set_rating",
    "tag": "add_tag", "untag": "remove_tag", "servings": "set_servings", "time": "set_time",
}


def _fix_edit_op(op: dict, text: str) -> None:
    """A 3B model often mixes up 'add more' vs 'make it exactly' and drops words. The user's own sentence decides."""
    t = text.lower()
    act = op.get("action")
    if act not in edits.ACTIONS:                       # synonyms the model invents ("increase", "add_more", "delete"...)
        key = re.sub(r"[^a-z]+", "_", str(act or "").lower()).strip("_")
        mapped = _ACTION_SYNONYMS.get(key) or next((v for k, v in _ACTION_SYNONYMS.items() if k in key), None)
        if mapped is None and op.get("ingredient") and op.get("amount") not in (None, ""):
            mapped = "adjust_amount"                   # an ingredient + an amount can only mean an amount change
        if mapped:
            act = op["action"] = mapped
    if act in ("adjust_amount", "set_amount") and op.get("amount") not in (None, ""):
        if re.search(r"\b(more|extra|another|additional|increase|bump up|add)\b", t) and not re.search(r"\b(only|instead|exactly|just)\b", t):
            op["action"], op["direction"] = "adjust_amount", "add"
        elif re.search(r"\b(less|reduce|fewer|decrease|cut back|cut down|lower|take out|remove)\b", t):
            op["action"], op["direction"] = "adjust_amount", "subtract"
        elif re.search(r"\b(only|instead|exactly|just|change|make it|set)\b", t):
            op["action"] = "set_amount"
            op.pop("direction", None)
    if op.get("action") == "add_ingredient":
        m = re.search(r"\badd\s+(.+?)\s+(?:to|into|in)\s+(?:the\s+|my\s+)?[\w' -]+$", text, re.I)
        if m and not re.search(r"\b(step|rating|tag|note)\b", m.group(1), re.I):
            op["text"] = m.group(1).strip()


_FILLER = {"the", "and", "with", "recipe", "recipes", "quick", "easy", "something", "make", "dish", "dishes", "under", "minutes",
           "minute", "hour", "hours", "less", "than", "within", "any", "take", "takes", "that", "can", "what", "find", "show",
           "give", "list", "some", "best", "rated", "good", "great", "favorite", "favourite", "ideas", "idea", "for", "all", "have",
           "more", "stars", "star", "which", "recipes", "got", "ive", "any", "something", "after", "how", "much", "many", "need", "needed",
           "longest", "quickest", "fastest", "shortest", "slowest", "most", "time", "makes", "make", "meals", "meal", "weeknight",
           "highest", "top", "favorites", "favourites", "rated", "stars"}


def _rating_from_text(given, text) -> int | None:
    try:
        if given not in (None, "", 0, "0"):
            return max(1, min(5, int(float(given))))
    except (TypeError, ValueError):
        pass
    m = re.search(r"(\d)\s*(?:\+|stars?\s*(?:or|and)\s*(?:more|up|higher|better|above)|(?:or|and)\s*(?:more|up|higher|better|above))", (text or "").lower())
    return int(m.group(1)) if m and 1 <= int(m.group(1)) <= 5 else None


def _factor_from_text(text) -> float | None:
    t = (text or "").lower()
    if re.search(r"\b(in half|half|halve|halved)\b", t):
        return 0.5
    if re.search(r"\b(double|twice)\b", t):
        return 2.0
    return 3.0 if re.search(r"\btriple\b", t) else None


_SCALE_CUES = re.compile(r"\b(scale|scaled|scaling|double|doubled|twice|triple|tripled|halve|half|times|servings?|people|persons|portions|"
                         r"feed|feeding|serves?|bigger|larger|smaller|batch|guests|adults|\d+x|for\s+\d+)\b", re.I)


def _servings_from_text(text) -> float | None:
    m = re.search(r"(\d+)\s*(?:people|persons|servings?|portions|guests|adults|mouths)\b|\b(?:feed(?:ing)?|serves?|for)\s+(\d+)\b", (text or "").lower())
    return float(next(g for g in m.groups() if g)) if m else None


_MORE = re.compile(r"(?:(?P<amt>\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?|half|quarter|one|two|three|an?)\s*(?P<unit>[a-zA-Z.]+)?\s+)?"
                   r"(?:more|extra|another|an additional|additional)\s+(?P<noun>.+?)(?:\s+(?:to|in|into|on|for)\b.*)?$", re.I)


def _more_phrase(r, text: str) -> dict | None:
    """'add 1 tablespoon more olive oil' / 'an extra egg' -> {ingredient, amount, unit} for an ingredient that exists."""
    m = _MORE.search(text.strip().rstrip(".!"))
    if not m:
        return None
    ing = edits.guess_ingredient(r, m.group("noun"))
    if not ing:
        return None
    unit = m.group("unit")
    if unit and not (units.canon_unit(unit) in units.VOLUME or units.canon_unit(unit) in units.WEIGHT or unit.lower() in edits._UNIT_WORDS):
        unit = None
    out = {"ingredient": ing, "amount": m.group("amt") or 1}
    if unit:
        out["unit"] = unit
    return out


def _minutes(v):
    try:
        return int(float(v)) if v not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        return None


def _minutes_from_text(text) -> int | None:
    """'under 30 minutes', 'in 20 min', 'less than an hour' -> minutes (the 3B model often leaves this blank)."""
    t = (text or "").lower()
    m = re.search(r"(?:under|less than|within|in|at most|no more than|<)\s*(\d+)\s*(?:-)?\s*(min|minute|minutes|mins|hour|hours|hr|hrs)\b", t)
    if m:
        return int(m.group(1)) * (60 if m.group(2).startswith(("h")) else 1)
    if re.search(r"(?:under|less than|within|in)\s+(?:an|1|one)\s+hour", t):
        return 60
    m = re.search(r"(\d+)\s*-?\s*minute", t)
    return int(m.group(1)) if m else None


def _first_sentences(text: str, n: int) -> str:
    """Spoken answers get cut to the first few sentences. The screen keeps the whole thing."""
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    out = " ".join(parts[:n]).strip()
    return out if len(parts) <= n else out


def _step_speech(step: str) -> str:
    """A step as a speaker should read it: no 'say next when you're ready' boilerplate on every single step."""
    return re.sub(r"\n+(?:Say 'next'.*|That's the last step\..*)$", "", step, flags=re.S).strip()


def _title_list(rs):
    return [{"id": r.id, "title": r.title} for r in rs]


class Assistant:
    def __init__(self, Session: sessionmaker, backend: LLMBackend, knowledge: KnowledgeBase | None = None,
                 flavor: FlavorBase | None = None, chefs: ChefIndex | None = None, searxng: str | None = None):
        self.Session, self.backend, self.kb = Session, backend, knowledge
        self.flavor, self.chefs, self.searxng = flavor, chefs, searxng
        self._local = threading.local()      # the web app serves requests on a threadpool: one focus per thread, never shared

    @property
    def focus(self) -> dialog.Focus:
        f = getattr(self._local, "focus", None)
        if f is None:
            f = self._local.focus = dialog.Focus()
        return f

    @focus.setter
    def focus(self, f: dialog.Focus) -> None:
        self._local.focus = f

    # ------------------------------------------------------------------ public API
    def handle(self, session_id: int | None, text: str, recipe_id: int | None = None) -> Reply:
        text = (text or "").strip()
        with self.Session() as s:
            chat = s.get(ChatSession, session_id) if session_id else None
            if chat is None:
                chat = ChatSession()
                s.add(chat)
                s.flush()
            if recipe_id and s.get(Recipe, recipe_id):
                chat.current_recipe_id = recipe_id
            if not text:
                return self._finish(s, chat, Reply("Say something like 'what can I make with chicken and rice?'"), None)
            s.add(ChatMessage(session_id=chat.id, role="user", text=text))
            s.commit()                      # persist the session + message first so a later rollback can't lose them
            spoken = voice.normalize(text)  # what they said, cleaned up: fillers, wake word, spelled-out numbers
            self.focus = dialog.Focus.load(chat.context)
            try:
                reply = self._dispatch(s, chat, spoken)
            except LLMError as e:
                s.rollback()
                chat = s.get(ChatSession, chat.id) or chat
                reply = Reply(str(e), error=True)
            except Exception as e:  # never leak a traceback into the chat
                s.rollback()
                chat = s.get(ChatSession, chat.id) or chat
                reply = Reply(f"Sorry, something went wrong ({type(e).__name__}). Nothing was changed.", error=True)
            return self._finish(s, chat, reply, text)

    def confirm(self, session_id: int) -> Reply:
        return self.handle(session_id, "yes")

    def cancel(self, session_id: int) -> Reply:
        return self.handle(session_id, "cancel")

    def undo(self, session_id: int) -> Reply:
        return self.handle(session_id, "undo")

    # ------------------------------------------------------------------ plumbing
    def _finish(self, s: Session, chat: ChatSession, reply: Reply, user_text) -> Reply:
        reply.session_id, reply.mode = chat.id, chat.mode
        reply.speech = reply.speech or voice.speakable(reply.text)
        if getattr(self._local, "focus", None) is not None:
            self.focus.last_kind = reply.kind or self.focus.last_kind
            chat.context = self.focus.dump()
        reply.recipe_id = reply.recipe_id or chat.current_recipe_id
        if user_text is not None:
            s.add(ChatMessage(session_id=chat.id, role="assistant", text=reply.text))
        s.commit()
        return reply

    def _pending(self, s, chat) -> PendingAction | None:
        return s.scalars(select(PendingAction).where(PendingAction.session_id == chat.id,
                                                     PendingAction.status == "pending")
                         .order_by(PendingAction.id.desc())).first()

    def _dispatch(self, s: Session, chat: ChatSession, text: str) -> Reply:
        low = text.strip()
        pend = self._pending(s, chat)
        if pend and YES.match(low):
            r = self._apply_pending(s, chat, pend)
            r.kind = r.kind or "confirm"
            return r
        if pend and NO.match(low):
            pend.status = "cancelled"
            return Reply("Okay, I won't change anything.", kind="cancel")
        if re.match(r"^(undo|revert|take (that|it) back|undo (that|the last (change|edit)))[.!]*$", low, re.I):
            r = self._undo(s, chat)
            r.kind = r.kind or "undo"
            return r

        if chat.mode == "cooking":
            cmd = cook.parse_command(low)
            if cmd:
                r = self._cook_command(s, chat, *cmd)
                r.kind = r.kind or {"stop": "cook_stop", "ingredients": "cook_ingredients", "explain": "cook_explain",
                                    "timer": "timer"}.get(cmd[0], "cook_step")
                return r
        if not pend and (YES.match(low) or NO.match(low)):
            return Reply("There's nothing waiting for a yes or no right now.", kind="clarify")

        for rule in (self._rule_note, self._rule_rating, self._rule_servings, self._rule_remove, self._rule_lookup,
                     self._rule_attribute, self._rule_from_library, self._rule_have, self._rule_followup, self._rule_new_idea, self._rule_riff,
                     self._rule_swap_search, self._rule_substitute, self._rule_cook_start,
                     self._rule_scale, self._rule_convert, self._rule_show, self._rule_search):
            reply = rule(s, chat, low)
            if reply is not None:
                reply.kind = reply.kind or self._RULE_KIND.get(rule.__name__, "")
                return reply
        if chat.mode == "cooking" and self._asking_about_the_step(low):
            return self._cook_question(s, chat, low)
        return self._route_with_model(s, chat, low)

    _QUESTION = re.compile(r"\?\s*$|^(?:why|how|what|when|which|is|are|do|does|did|can|should|could|would|will|am i|"
                           r"i don'?t (?:know|understand)|tell me)\b", re.I)
    _LIBRARY_CUE = re.compile(r"\b(?:what can i (?:make|cook)|find me|search|recipes?|my library|what else can i make|"
                              r"something (?:else|new) to (?:make|cook))\b", re.I)

    def _asking_about_the_step(self, text: str) -> bool:
        """Mid-cook, a question is almost always about what's in front of them - answer it without leaving the recipe."""
        return bool(self._QUESTION.search(text)) and not self._LIBRARY_CUE.search(text)

    def _cook_question(self, s, chat, text) -> Reply:
        r = service.get_recipe(s, chat.current_recipe_id) if chat.current_recipe_id else None
        step = r.instructions[min(chat.cook_step, len(r.instructions) - 1)].text if (r and r.instructions) else ""
        q = (f"While cooking '{r.title}', at this step: {step}\n\nThe cook asks: {text}" if step else text)
        out = self._explain(s, chat, q, research=False, thread=False)
        out.kind = "cook_explain"
        return out

    _RULE_KIND = {"_rule_note": "note", "_rule_rating": "rating", "_rule_servings": "servings", "_rule_remove": "remove",
                  "_rule_lookup": "lookup", "_rule_from_library": "search", "_rule_have": "search", "_rule_attribute": "show", "_rule_new_idea": "new_idea", "_rule_swap_search": "search",
                  "_rule_substitute": "substitute", "_rule_cook_start": "cook_start", "_rule_scale": "scale",
                  "_rule_convert": "convert", "_rule_search": "search", "_rule_show": "show", "_rule_followup": "search"}

    # ------------------------------------------------------------------ rules
    def _recipe(self, s, chat, name):
        res = resolve_recipe(s, name, chat.current_recipe_id)
        if res.recipe:
            chat.current_recipe_id = res.recipe.id
            return res.recipe, None
        if res.candidates:
            return None, Reply("Which one do you mean?", recipes=_title_list(res.candidates), kind="clarify")
        return None, Reply(res.error or "I couldn't find that recipe.", kind="clarify")

    # ------------------------------------------------------------------ riffing and chef lookups
    _REQUEST_WORDS = set("""how can could would should do does i you me we us want need like wish to make push turn take give shift
        nudge steer riff on it this that its into toward towards more of a an the my taste tastes be flavor flavour flavors style twist
        feel get have some bit little please lets let's up version""".split())
    _CUISINE_WORDS = "|".join(sorted([*riff.CUISINES, *riff.CUISINE_ALIASES], key=len, reverse=True))

    def _riff_recipe(self, s, chat, text):
        """The recipe being riffed on: one named in the message ('...the chili'), else the current one. -> (recipe|None, error|None)"""
        m = re.search(r"\b(?:from|in|for|with|about|on)\s+(?:the\s+|my\s+)?(.+?)[?.!]*$", text, re.I)
        if m and m.group(1).lower() not in {"it", "this", "that", "the dish", "dish"}:
            res = resolve_recipe(s, m.group(1), None)
            if res.recipe:
                chat.current_recipe_id = res.recipe.id
                return service.get_recipe(s, res.recipe.id), None
        if chat.current_recipe_id and s.get(Recipe, chat.current_recipe_id):
            return service.get_recipe(s, chat.current_recipe_id), None
        return None, None

    def _rule_riff(self, s, chat, text):
        low = text.strip()
        # 1. "what goes with lime?" / "what pairs well with fish sauce"
        m = re.match(r"^(?:what|which|any|anything|ingredients?|flavou?rs?)\b.*?\b(?:(?:go(?:es)?|pair(?:s|ed)?|work(?:s)?|match(?:es)?)\s+(?:really\s+)?(?:well\s+)?(?:with|together with)|compl[ie]ments?(?:\s+with)?)\s+(.+?)[?.!]*$", low, re.I)
        if m and not re.match(r"^(this|it|that|the dish|the recipe)\b", m.group(1), re.I):
            return Reply(riff.pairs_with(self.flavor, m.group(1)), kind="pairs")
        # 2. "make this more Thai" / "give it a Mexican twist"
        cm = re.search(rf"\b({self._CUISINE_WORDS})\b", low, re.I)
        if cm and re.search(r"\b(make|push|turn|take|give|shift|nudge|steer|riff|twist|taste|more)\b", low, re.I) \
                and not re.search(r"\b(find|search|show|list|recipes|dinners?|ideas?)\b", low, re.I):
            before = re.sub(rf"\b({self._CUISINE_WORDS})\b.*$", "", low, flags=re.I)
            # what's left after the request words is a recipe's name ("shift the lime pork toward ..." -> "lime pork")
            named = " ".join(w for w in re.findall(r"[\w'-]+", before) if w.lower() not in self._REQUEST_WORDS)
            refers_to_dish = bool(re.search(r"\b(it|this|that|dish|recipe|meal)\b", low, re.I))
            if named:                                                               # a recipe is named; if it isn't ours, not a riff
                res = resolve_recipe(s, named, None)
                r = service.get_recipe(s, res.recipe.id) if res.recipe else None
            elif refers_to_dish:                                                    # "make it more Thai": the recipe in front of us
                r, _ = self._riff_recipe(s, chat, "")
                if r is None:
                    return Reply(f"Which recipe should I push toward {cm.group(1).title()}? Open one first, or say 'cook <recipe name>'.",
                                 kind="clarify")
            else:
                r = None                                                            # "how do I make a Thai curry": a general question
            if r is not None:
                chat.current_recipe_id = r.id
                return Reply(riff.toward_cuisine([i.raw for i in r.ingredients], self.flavor, cm.group(1), r.title),
                             recipe_id=r.id, kind="cuisine")
        # 3. "tastes flat" / "too salty" / "something's missing"
        complaint = riff.complaint_from_text(low)
        missing = re.search(r"(?:what'?s|what is|something'?s?|something is)\s+(?:\w+\s+)?(?:missing|off|lacking)|missing (?:something|a)|needs? something|"
                            r"can'?t (?:quite )?(?:place|put my finger)|something (?:is |'?s )?not (?:right|there)|what (?:else )?(?:does|should|could|can|might) (?:it|this) (?:still )?(?:need|use|take)|needs? a little something|"
                            r"what am i missing|any ideas? to (?:fix|improve|brighten)|(?:fix|improve|save|rescue|brighten|fix up) (?:it|this)\b", low, re.I)
        if complaint or missing:
            r, _ = self._riff_recipe(s, chat, low)
            if r is None:
                if complaint:
                    return Reply(riff.whats_missing([], self.flavor, complaint), kind="missing")
                return Reply("Which recipe are you working on? Open one, or say 'what's missing from the chili'.", kind="clarify")
            dessert = any(re.search(r"dessert|cake|cookie|sweet|pie", v, re.I) for v in r.tag_values("dish_type") + r.tag_values("meal_type"))
            return Reply(riff.whats_missing([i.raw for i in r.ingredients], self.flavor, complaint, dessert, r.title),
                         recipe_id=r.id, kind="missing")
        return None

    # ------------------------------------------------------------------ "something I haven't made before"
    _NEW_ASK = re.compile(r"\b(?:something|anything|somethin|a recipe|recipes?|recipies?|dish(?:es)?|meals?|ideas?|dinner|lunch|suggest\w*|try)\b.*?"
                          r"(?:\bnew\b|\bdifferent\b|\bnovel\b|haven'?t (?:made|tried|done|cooked|had|got)|never (?:made|tried|cooked|done|had)|"
                          r"not (?:made|tried|cooked) (?:yet|before)|surprise me|out of my comfort)|"
                          r"(?:\bnew\b|\bdifferent\b|haven'?t (?:made|tried|done|cooked)|never (?:made|tried|cooked|done)|surprise me)\b.*?"
                          r"\b(?:something|recipes?|recipies?|dish(?:es)?|meals?|ideas?|dinner|lunch)\b", re.I)
    _NOT_TOPIC = set("""something anything new different novel have haven made make tried try done cooked cook before never yet ever
        recipe recipes recipie recipies dish dishes meal meals idea ideas dinner lunch want like what should that this the and with for
        some can you find suggest suggestion give show another one other more about instead please maybe thing things
        could would will shall how why when where which who there here now today tonight tomorrow night good great nice
        best easy quick fast simple fun cool interesting tasty delicious""".split())

    def _recent_topic(self, s, chat, text: str, current: list[str] | None = None) -> list[str]:
        """Food words in this message that the library or the flavor data know; else those from the last few user messages."""
        def foods(msg):
            out = []
            for w in re.findall(r"[a-z]+", msg.lower()):
                if len(w) < 3 or w in self._NOT_TOPIC:
                    continue
                base = w[:-1] if w.endswith("s") and len(w) > 3 else w
                if (self.flavor and self.flavor.ready() and self.flavor.known(base)) or service.search(s, w, limit=1):
                    out.append(base)
            return list(dict.fromkeys(out))
        found = foods(text)
        if found:
            return found
        prior = s.scalars(select(ChatMessage).where(ChatMessage.session_id == chat.id, ChatMessage.role == "user")
                          .order_by(ChatMessage.id.desc()).limit(6)).all()
        for m in prior[1:]:                                   # [0] is the message we're answering
            found = foods(m.text)
            if found:
                return found
        return []

    _BORED = re.compile(r"\b(?:bored|tired|sick) of (?:everything|all|my|the|what|cooking)|same (?:thing|stuff|meals?) "
                        r"(?:every|all the time)|stuck in a rut|out of ideas|rotation\b|usual ones?\b|"
                        r"weekend project|something i'?d have to work at|challenge me|push myself", re.I)

    _HAVE = re.compile(r"^(?:i(?:'ve| have)? (?:got|have)|i'?ve got|we(?:'ve| have)? (?:got|have)|there'?s|"
                       r"all i(?:'ve| have)? (?:got|have) is)\s+(.+?)"
                       r"(?:[,.]?\s*(?:what (?:should|can|could|do) (?:i|we) (?:do|make|cook)(?: with (?:it|them|that))?|"
                       r"any ideas?|what now|got anything|what can i make))\s*[?.!]*$", re.I)

    def _rule_have(self, s, chat, text):
        """'I've got ground beef and potatoes, what should I do' - the ingredients-on-hand question, answered from the library."""
        m = self._HAVE.match(text.strip())
        if not m:
            return None
        words = [w for w in re.findall(r"[\w'-]+", m.group(1)) if w.lower() not in self._NOT_TOPIC and len(w) > 2]
        if not words:
            return None
        return self._tool_search(s, chat, {"ingredients": words[:4], "_text": text})

    def _rule_new_idea(self, s, chat, text):
        fresh = self._NEW_ASK.search(text) or self._BORED.search(text)
        # "give me something new" ... "uh with pork i think": the second turn is still the same hunt.
        following = (self.focus.last_kind == "new_idea" and dialog.refers_back(text)
                     and not self._ANOTHER.match(text.strip()))
        if (not fresh and not following) or re.search(
                r"\b(scale|rate|note|substitut\w*|convert|edit|change|remove|cook (?:the|my))\b", text, re.I):
            return None
        terms = self._recent_topic(s, chat, text)
        have = {re.sub(r"\W+", " ", r.title.lower()).strip() for r in service.search(s, "")}
        lines, links = [], []
        if terms:
            q = " ".join(terms)
            hits = [h for h in (self.chefs.search(q, k=12) if self.chefs else [])
                    if re.sub(r"\W+", " ", h.title.lower()).strip() not in have][:5]
            if hits:
                lines.append(f"New to you, from your chefs ({q}):")
                for h in hits:
                    lines.append(f"• {h.title} ({h.source}) {h.url}")
                    links.append({"title": h.title, "url": h.url, "source": h.source})
        untried = [r for r in (service.search(s, " ".join(terms), made=False, limit=50) if terms
                               else service.search(s, "", made=False, limit=50)) if not r.rating][:5]
        if untried:
            # Counted, not listed. Naming them is what made the original "something new with steak" answer useless.
            what = f" with {' and '.join(terms)}" if terms else ""
            lines.append(f"\n(You've also got {len(untried)} saved{what} you've never made - say 'from my library' "
                         f"to see those instead.)")
        if terms:
            owned = [r.title for r in service.search(s, " ".join(terms), limit=12)]
            ask = (f"Suggest 3 different dinner ideas built around {' and '.join(terms)}. "
                   + (f"The cook already has these, so do not repeat them: {', '.join(owned)}. " if owned else "")
                   + "One line each: dish name, then a few words on the flavor. No recipes, no intro.")
            try:
                out = self.backend.chat([{"role": "system", "content": "You are a creative, practical home cook."},
                                         {"role": "user", "content": ask}], tools=None, max_tokens=140).text
            except LLMError:
                out = ""
            if out:
                lines.append("\nIdeas from the model (untested, say 'look up <dish>' to find a real recipe):\n" + out.strip())
            lines.append(f"\nMore: {chefs_mod.web_links(q)[1]}")
            links.append({"title": "Search the web", "url": chefs_mod.web_links(q)[1], "source": "Web"})
        if not lines:
            return Reply("New with what? Try 'something new with steak' or 'a dish I haven't made with shrimp'.", kind="clarify")
        return Reply("\n".join(lines).strip(), recipes=_title_list(untried), links=links)

    # facts we already hold: answering these from the database is instant, and a model would only get them wrong
    _ATTR = re.compile(r"^(?:and\s+|so\s+|ok(?:ay)?\s+)?(?:how long|how much time|how many servings|how many people|"
                       r"how many steps|how many ingredients|what(?:'s| is) the rating|how did i rate|have i made)\b", re.I)

    def _rule_attribute(self, s, chat, text):
        """'how long does that take' about the dish in front of us."""
        if not self._ATTR.match(text.strip()):
            return None
        rid = chat.current_recipe_id or (self.focus.offered[0] if len(self.focus.offered) == 1 else None)
        if not rid or not (r := service.get_recipe(s, rid)):
            return None
        low = text.lower()
        if "how long" in low or "how much time" in low:
            if not r.total_time_minutes:
                return Reply(f"{r.title} doesn't have a time saved.", kind="show", recipe_id=r.id)
            return Reply(f"{r.title} takes about {r.total_time_minutes} minutes.", kind="show", recipe_id=r.id)
        if "serving" in low or "people" in low:
            return Reply(f"{r.title} is written for {r.servings}." if r.servings else
                         f"{r.title} doesn't say how many it serves.", kind="show", recipe_id=r.id)
        if "steps" in low:
            return Reply(f"{r.title} has {len(r.instructions)} steps.", kind="show", recipe_id=r.id)
        if "ingredients" in low:
            return Reply(f"{r.title} has {len(r.ingredients)} ingredients.", kind="show", recipe_id=r.id)
        if r.rating:
            return Reply(f"You rated {r.title} {r.rating} out of 5.", kind="show", recipe_id=r.id)
        return Reply(f"You haven't rated {r.title} yet.", kind="show", recipe_id=r.id)

    # ------------------------------------------------------------------ follow-ups that lean on the last turn
    _QUICKER = re.compile(r"\b(quick(?:er|est)?|fast(?:er|est)?|sooner|less time|shorter|something short)\b", re.I)
    _BETTER = re.compile(r"\b(better|higher rated|best|top rated|favou?rites?)\b", re.I)
    # "what else" means "give me another suggestion" only when nothing follows it; "what else could this use?" is riffing.
    _ANOTHER = re.compile(r"^(?:(?:what|how) about )?(?:something|anything|any ?thing|one|a recipe|an option) ?else"
                          r"(?:\s+(?:have you got|do you have|you got|is there|then))?\s*[?.!]*$|"
                          r"^(?:what else|anything else)(?:\s+(?:have you got|do you have|you got|is there))?\s*[?.!]*$|"
                          r"^(?:something different|another(?: one| idea)?|more(?: options| ideas)?|"
                          r"next(?: one)?|others?|keep going|show me more)\s*[?.!]*$", re.I)

    def _rule_followup(self, s, chat, text):
        """'the second one' / 'something quicker' / 'what else' — only meaningful next to what we just said."""
        f = self.focus
        # 1. picking out of the list we just read out
        if f.offered and (rid := dialog.pick(text, f.offered)) and (r := s.get(Recipe, rid)):
            return self._tool_show(s, chat, {"recipe": r.title})
        if f.offered and (hit := self._pick_by_word(s, text, f.offered)):
            return self._tool_show(s, chat, {"recipe": hit.title})
        if not dialog.refers_back(text) and not self._ANOTHER.match(text.strip()):
            return None
        # 2. "something else" / "what else have you got"
        if self._ANOTHER.match(text.strip()) and f.last_kind in {"search", "new_idea", "show"}:
            return self._more_like(s, chat, f)
        # 3. "something quicker" / "anything better rated" — same hunt, tighter filter
        if f.terms and (self._QUICKER.search(text) or self._BETTER.search(text)):
            filters = dict(f.filters)
            if self._QUICKER.search(text):
                cap = _minutes_from_text(text)
                known = [r.total_time_minutes for r in service.search(s, " ".join(f.terms)) if r.total_time_minutes]
                filters["max_minutes"] = cap or (min(known) if known and self._ANOTHER.match("") else
                                                 (sorted(known)[max(0, len(known) // 3)] if known else 30))
            if self._BETTER.search(text):
                filters["min_rating"] = max(4, int(filters.get("min_rating") or 0) + 1)
            return self._tool_search(s, chat, {"ingredients": f.terms, "_text": text,
                                               "max_minutes": filters.get("max_minutes"),
                                               "min_rating": filters.get("min_rating")})
        return None

    def _pick_by_word(self, s, text, offered):
        """'the one with the quiona' / 'khao soy that one' - naming any distinguishing word from the list we read out."""
        # Only an explicit pick. Anything looser swallows ordinary questions ("what flavors complement pork").
        if not re.search(r"\b(?:that|this) one\b|\bthe one (?:with|that|which)\b|\b(?:let'?s|make|do|cook) (?:that|this) one\b",
                         text, re.I):
            return None
        said = {w for w in re.findall(r"[a-z']{3,}", resolver_fold(text)) if w not in self._NOT_TOPIC}
        if not said:
            return None
        best = None
        for rid in offered:
            if not (r := s.get(Recipe, rid)):
                continue
            words = set(re.findall(r"[a-z']{3,}", resolver_fold(r.title)))
            words |= {w for i in r.ingredients for w in re.findall(r"[a-z']{4,}", resolver_fold(i.raw))}
            if n := len(words & said):
                if best is None or n > best[0]:
                    best = (n, r)
        return best[1] if best else None

    def _more_like(self, s, chat, f) -> Reply:
        """Keep suggesting from the same hunt, skipping whatever we've already offered."""
        found = [r for r in service.search(s, " ".join(f.terms), **{k: v for k, v in f.filters.items()
                                                                    if k in ("min_rating", "meal_type", "dish_type", "ethnicity")})
                 if r.id not in f.shown]
        if cap := f.filters.get("max_minutes"):
            found = [r for r in found if r.total_time_minutes and r.total_time_minutes <= cap]
        found = sorted(found, key=lambda r: (-(r.rating or 0), r.title.lower()))[:5]
        if not found:
            what = " ".join(f.terms) or "that"
            more = self._research(what) if self.chefs else None
            if more and more.links:
                return Reply(f"That's everything in your library for {what}. From your chefs:\n{more.text}",
                             links=more.links, kind="lookup")
            return Reply(f"That's everything I have for {what}. Want me to look outside your library?", kind="clarify")
        f.remember(offered=[r.id for r in found])
        return Reply("Also:\n" + "\n".join(f"• {r.title}" + (f" — {'★' * r.rating}" if r.rating else "") +
                                            (f", {r.total_time_minutes} min" if r.total_time_minutes else "") for r in found),
                     recipes=_title_list(found), kind="search")

    def _rule_from_library(self, s, chat, text):
        """The escape hatch from a 'something new' answer back to your own untried recipes."""
        if not re.match(r"^(?:from|in|show me|what'?s in|just)?\s*(?:my |the )?(?:own )?(?:library|collection|recipes)"
                        r"(?:\s+(?:then|instead|please))?\s*[?.!]*$", text.strip(), re.I):
            return None
        terms = self.focus.terms
        untried = [r for r in service.search(s, " ".join(terms), made=False, limit=50) if not r.rating][:8]
        if not untried:
            return Reply("Nothing saved and unmade matches that." if terms else "Nothing saved is unmade.", kind="search")
        self.focus.remember(kind="search", offered=[r.id for r in untried])
        return Reply("Saved but never made:\n" + "\n".join(
            f"• {r.title}" + (f", {r.total_time_minutes} min" if r.total_time_minutes else "") for r in untried),
            recipes=_title_list(untried), kind="search")

    def _chef_named(self, text: str) -> bool:
        """'what would brian lagerstrom do with that' / 'has weissman done anything like this'."""
        if not self.chefs:
            return False
        for src in self.chefs.sources:
            for part in re.split(r"[\s()]+", src.name.lower()):
                if len(part) > 4 and re.search(rf"\b{re.escape(part)}\b", text, re.I):
                    return True
        return False

    def _rule_lookup(self, s, chat, text):
        if self._chef_named(text) and not re.match(r"^(?:cook|make|scale|rate|note)\b", text, re.I):
            topic = " ".join(self.focus.terms) if dialog.refers_back(text) else text
            if reply := self._research(topic or text, force=True):
                return reply
        m = re.match(r"^(?:please\s+)?(?:look\s*up|google|research|search(?:\s+(?:online|the web|the internet|my chefs|chefs))?(?:\s+for)?|"
                     r"check (?:my )?chefs?(?:\s+for)?|ask (?:my )?chefs?(?:\s+about)?|what do (?:my )?chefs (?:say|have)(?:\s+(?:about|on|for))?)\s+(.+?)[?.!]*$", text, re.I)
        if not m:
            return None
        reply = self._research(m.group(1), force=True)
        return reply or Reply("I don't have a way to look that up yet.")

    def _research(self, question: str, force: bool = False, answer: str = "") -> Reply | None:
        """Ask the favorite chefs first, then the wider web. Returns a Reply with links, or None if there's nothing to add."""
        hits = self.chefs.search(question) if self.chefs else []
        lines, links = [], [{"title": h.title, "url": h.url, "source": h.source} for h in hits]
        if hits:
            lines.append("From your chefs:")
            lines += [f"• {h.title} ({h.source}) {h.url}" for h in hits]
        uncertain = force or not answer.strip() or re.search(
            r"not sure|don'?t know|do not know|don'?t have|can'?t (?:say|tell)|unsure|not certain|i'm not|depends on", answer, re.I)
        if uncertain and not hits and self.chefs:
            lines.append("None of your chefs' pages match that by title. Worth a look yourself:")
            for name, blurb, url in self.chefs.search_links(question)[:4]:
                links.append({"title": f"{name}: {blurb}", "url": url, "source": name})
                lines.append(f"• {name} ({blurb}) {url}")
        if uncertain:
            try:
                web, note = chefs_mod.web_links(question, searxng=self.searxng)
            except Exception:
                web, note = [], ""
            if web:
                lines.append("Then from the web:")
                for h in web:
                    links.append({"title": h.title, "url": h.url, "source": "Web"})
                    lines.append(f"• {h.title} {h.url}")
            elif note:
                links.append({"title": "Search the web", "url": note, "source": "Web"})
                lines.append(f"Or search the web: {note}")
        if not lines:
            return None
        return Reply("\n".join(lines), links=links)

    def _rule_note(self, s, chat, text):
        m = re.match(r"^(?:please\s+)?(?:add\s+|save\s+|make\s+)?(?:a\s+)?note\s+(?:on|for|to)\s+(.+?)\s*[:\-–]\s*(.+)$", text, re.I | re.S)
        if m:
            return self._tool_add_note(s, chat, {"recipe": m.group(1), "text": m.group(2)})
        m = re.match(r"^(?:add\s+|save\s+)?(?:a\s+)?note\s*[:\-–]\s*(.+)$", text, re.I | re.S)
        if m:
            body = m.group(1).strip()
            res = resolve_recipe(s, body, None) if not chat.current_recipe_id else None     # name inside the note, if no context
            return self._tool_add_note(s, chat, {"recipe": res.recipe.title if res and res.recipe else None, "text": body})
        m = re.match(r"^(?:ok(?:ay)?,?\s+)?save (?:that|this|it)(?: idea| swap| one| change)?(?: for later| on the recipe| "
                     r"to the recipe)?\s*[.!]*$", text, re.I)
        if m:                                                  # "save that idea for later": the note is the last thing said
            last = s.scalars(select(ChatMessage).where(ChatMessage.session_id == chat.id, ChatMessage.role == "assistant")
                             .order_by(ChatMessage.id.desc())).first()
            body = _first_sentences(last.text, 2) if last else ""
            if not body or not chat.current_recipe_id:
                return Reply("Save it on which recipe? Open one and say 'note: ...' with what you want kept.", kind="clarify")
            return self._tool_add_note(s, chat, {"recipe": None, "text": body})
        m = re.match(r"^(?:please\s+)?(?:remember|write down|jot down|make a note|keep in mind)(?:\s+for next time)?\s*[:,\-–]?\s*(?:that\s+)?(.+)$", text, re.I | re.S)
        if m:                                                  # "remember: the chili was too spicy" -> recipe named inside, else current
            body = m.group(1).strip()
            res = resolve_recipe(s, body, None)
            return self._tool_add_note(s, chat, {"recipe": res.recipe.title if res.recipe else None, "text": body})
        return None

    def _rule_cook_start(self, s, chat, text):
        m = re.match(r"^(?:let'?s\s+|i want to\s+|help me\s+)?(?:start\s+)?cook(?:ing)?(?:\s+with me)?(?:\s+(?:the\s+)?(.+?))?(?:\s+recipe)?[.!]?$", text, re.I)
        if not m or text.lower().startswith("cook time"):
            return None
        name = m.group(1)
        if name and re.fullmatch(r"(?:with me|it|this|that|that one|this one|the dish|the recipe|them)", name.strip(), re.I):
            name = None                                   # "let's cook that": whatever we were just looking at
        if text.rstrip().endswith("?"):
            return None                                   # a question ("how long to cook rice?"), not a command
        if name:
            res = resolve_recipe(s, name, None)
            if not res.recipe and not res.candidates:
                return None                               # "cook rice in the oven" isn't one of your recipes: ask the model
        elif not chat.current_recipe_id and not re.search(r"(let'?s|start|with me|help me|want to)", text, re.I):
            return None
        return self._tool_start_cooking(s, chat, {"recipe": name})

    def _rule_scale(self, s, chat, text):
        m = re.match(r"^(?:please\s+)?(?:scale|make|adjust|convert)\s+(?:the\s+)?(.+?)\s+(?:recipe\s+)?(?:for|to|serves?)\s+(\d+)\s*(?:servings?|people|portions)?[.!]?$", text, re.I)
        if m:
            return self._tool_scale(s, chat, {"recipe": m.group(1), "servings": int(m.group(2))})
        m = re.match(r"^(?:please\s+)?(?:cut|reduce|make)\s+(?:the\s+)?(.+?)(?:\s+recipe)?\s+(?:in half|by half|half(?: the size| as big)?)[.!]?$", text, re.I)
        if m:
            return self._tool_scale(s, chat, {"recipe": m.group(1), "factor": 0.5})
        m = re.match(r"^(?:please\s+)?(double|halve|triple|half)\s+(?:the\s+)?(.+?)(?:\s+recipe)?[.!]?$", text, re.I)
        if m:
            f = {"double": 2, "triple": 3, "halve": 0.5, "half": 0.5}[m.group(1).lower()]
            name = re.sub(r"\s+to serve \d+.*$", "", m.group(2), flags=re.I).strip()
            if re.fullmatch(r"(?:it|this|that|the recipe|recipe|everything|the whole thing|batch|the batch)", name, re.I):
                name = None                                  # "double the recipe to serve 8": the dish in front of us
            if name is None and not chat.current_recipe_id:
                return None
            if served := re.search(r"to serve (\d+)", m.group(2), re.I):
                return self._tool_scale(s, chat, {"recipe": name, "servings": int(served.group(1))})
            return self._tool_scale(s, chat, {"recipe": name, "factor": f})
        return None

    def _rule_convert(self, s, chat, text):
        m = re.match(r"^(?:please\s+)?convert\s+([\d./ ]+?)\s*°?\s*([A-Za-z ]+?)\s+(?:to|into|in)\s+°?\s*([A-Za-z ]+?)[.!?]?$", text, re.I)
        if m:
            return self._tool_convert(s, chat, {"value": m.group(1), "from_unit": m.group(2), "to_unit": m.group(3)})
        m = re.match(r"^how many\s+([A-Za-z ]+?)\s+(?:are |is )?in\s+(?:a |an |one |1 )?([A-Za-z ]+?)[.!?]?$", text, re.I)
        if m:
            return self._tool_convert(s, chat, {"value": 1, "from_unit": m.group(2), "to_unit": m.group(1)})
        # Spoken forms. Hands are busy and the answer is pure arithmetic, so it must never wait on the model:
        # "what's 2 cups in tablespoons", "how much is 200 grams in ounces", "350 fahrenheit in celsius".
        m = re.match(r"^(?:what(?:'s| is)|how much is|how many is)?\s*([\d./ ]+?)\s*°?\s*([A-Za-z ]+?)\s+"
                     r"(?:to|into|in|as)\s+°?\s*([A-Za-z ]+?)[.!?]?$", text, re.I)
        if m and re.match(r"^[\d./ ]+$", m.group(1).strip()):
            return self._tool_convert(s, chat, {"value": m.group(1), "from_unit": m.group(2), "to_unit": m.group(3)})
        return None

    def _rule_remove(self, s, chat, text):
        m = re.match(r"^(?:please\s+)?(?:take|remove|delete|drop|get rid of|leave out|cut)\s+(?:the\s+)?(.+?)\s+(?:out of|from|off|out)\s+(?:the\s+|my\s+)?(.+?)(?:\s+recipe)?[.!]?$", text, re.I)
        if not m and chat.current_recipe_id:
            # spoken and elliptical: "take the peppers out" / "leave out the cilantro, my kid won't eat it"
            m2 = (re.match(r"^(?:please\s+)?(?:take|leave|cut)\s+(?:the\s+)?(.+?)\s+out\b[,.]?(?:\s+\w[^.?!]*)?[.!]?$", text, re.I)
                  or re.match(r"^(?:please\s+)?(?:remove|delete|drop|get rid of|leave out|skip|without|no)\s+(?:the\s+)?"
                              r"([\w' -]{2,30}?)[,.]?(?:\s+(?:my|i|we|it|they|he|she)\b[^.?!]*)?[.!]?$", text, re.I))
            if m2 and len(m2.group(1).split()) <= 3:
                return self._tool_edit(s, chat, {"recipe": None, "action": "remove_ingredient",
                                                 "ingredient": m2.group(1).strip()})
        if not m or re.search(r"\bin half\b", text, re.I):
            return None
        what, recipe = m.group(1).strip(), m.group(2).strip()
        if re.match(r"^(?:out\s+)?\d|^(?:out\s+)?(?:a|an|one|two|half)\b\s+\w*\s*(?:cup|tsp|tbsp|egg|clove)", what, re.I):
            return None                                       # has an amount ("take out 1 egg"): not a whole-ingredient removal
        if (st := re.fullmatch(r"step\s+(\d+)", what, re.I)):
            return self._tool_edit(s, chat, {"recipe": recipe, "action": "remove_step", "step": int(st.group(1))})
        return self._tool_edit(s, chat, {"recipe": recipe, "action": "remove_ingredient", "ingredient": what})

    def _rule_rating(self, s, chat, text):
        lead = r"^(?:please\s+)?(?:(?:i'?d|i would|i'll|i will|let'?s|i)\s+)?"
        star = r"(?:a\s+)?(\d)\s*(?:-?\s*stars?|out of 5|/5)\s*(?:please)?[.!]?$"
        m = (re.match(lead + r"(?:rate|give)\s+(?:the\s+)?(.+?)\s+" + star, text, re.I)
             or re.match(lead + r"(?:rate|give)\s+(?:it|this(?: recipe)?)\s+" + star, text, re.I)
             or re.match(r"^(?:the\s+)?(.+?)\s+(?:gets|deserves|is a|is)\s+" + star, text, re.I)
             or re.match(lead + r"(?:call|consider|mark|label)\s+(?:the\s+)?(.+?)\s+(?:a|an)\s+(\d)[\s-]*stars?(?:\s+recipe|\s+dish|\s+meal)?[.!]?$", text, re.I))
        if not m:
            return None
        name, stars = (m.group(1), m.group(2)) if m.lastindex == 2 else (None, m.group(1))
        return self._tool_edit(s, chat, {"recipe": name, "action": "set_rating", "value": stars})

    def _rule_servings(self, s, chat, text):
        m = (re.match(r"^(?:please\s+)?set\s+(?:the\s+)?(.+?)\s+(?:to\s+)?(?:serve|serves|servings?)\s+(?:to\s+)?(\d+)[.!]?$", text, re.I)
             or re.match(r"^(?:please\s+)?set\s+(?:the\s+)?(.+?)(?:'s)?\s+servings?\s+to\s+(\d+)[.!]?$", text, re.I))
        m = m or re.match(r"^(?:the\s+)?(.+?)\s+(?:serves|feeds)\s+(\d+)(?:\s+people)?[.!]?$", text, re.I)
        if m:
            return self._tool_edit(s, chat, {"recipe": m.group(1), "action": "set_servings", "value": m.group(2)})
        # "make it 4 servings" / "actually 6" - said about the dish already in front of us, with no name at all
        m = re.match(r"^(?:make|set)\s+(?:it|this|that|the recipe)\s+(?:to\s+)?(?:serve\s+)?(\d+)(?:\s*(?:servings?|people|portions))?[.!]?$", text, re.I) \
            or re.match(r"^(?:actually\s+|no\s+|sorry\s+)*(\d+)(?:\s*(?:servings?|people|portions))(?:\s+(?:then|instead|sorry|please))?[.!]?$", text, re.I)
        if m and chat.current_recipe_id:
            return self._tool_edit(s, chat, {"recipe": None, "action": "set_servings", "value": m.group(1)})
        return None

    # ------------------------------------------------------------------ "what if I used shrimp instead?"
    _SWAP = (r"^(?:ok(?:ay)?,?\s+)?(?:but\s+)?(?:what if (?:i|we) (?:used?|try|tried|did|went with)|how about|what about|"
             r"any(?:thing)?(?: with)?|can (?:i|we) (?:use|do)|(?:let'?s )?try|(?:something|anything) (?:with|using)|with|using)\s+"
             r"(.+?)\s+(?:instead|rather than.*|in(?:stead)? of .*)?[?.!]*$")

    def _rule_swap_search(self, s, chat, text):
        """After a list of recipes (no single dish in focus), 'what if I used shrimp instead?' means: search again for shrimp.
        With a recipe open it is a genuine substitution question, so we leave it to _rule_substitute."""
        if chat.current_recipe_id:
            return None
        m = re.match(self._SWAP, text, re.I)
        if not m or not re.search(r"\binstead\b|\brather than\b|\bin place of\b", text, re.I):
            return None
        what = [w for w in re.findall(r"[\w'-]+", m.group(1)) if w.lower() not in self._NOT_TOPIC]
        if not what or len(what) > 4:
            return None
        return self._tool_search(s, chat, {"ingredients": what, "_text": text})

    def _rule_substitute(self, s, chat, text):
        for pat in (r"^(?:(?:i'?m|we'?re|i am|we are|we have|i have|we ran|i ran)\s+)?(?:all\s+|totally\s+|completely\s+)?(?:out of|ran out of)\s+(.+?)(?:[,?.!]|\s+what|\s+can|$)",
                    r"(?:what(?:'s| is)? (?:a |the )?)?(?:substitute|substitution|replacement|swap)s? (?:for|of)\s+(.+?)[?.!]?$",
                    r"what can (?:i|we) (?:use|do|put) (?:instead of|in place of|for)\s+(.+?)[?.!]?$",
                    r"(?:instead of|in place of)\s+(.+?)[?.!]?$",
                    r"^(?:i|we)\s+(?:don'?t|do not|didn'?t)\s+have\s+(?:any\s+|enough\s+)?(.+?)(?:[,?.!]|\s+what|$)"):
            m = re.search(pat, text, re.I)
            if m and len(m.group(1).split()) <= 4 and not re.search(r"\d", m.group(1)) and not re.search(r"\b(make|cook|recipes?|dinner|tonight)\b", text, re.I):
                return self._tool_substitute(s, chat, {"ingredient": m.group(1)})
        return None

    # The commonest thing anyone says to this. It should never wait on a model.
    _FIND = re.compile(r"^(?:find|search(?: for)?|look for|get|give|pull up|bring up)\s+(?:me\s+)?(?:some\s+)?(.+?)[?.!]*$|"
                       r"^what can (?:i|we) (?:make|cook|do)(?: with)?\s+(.+?)[?.!]*$|"
                       r"^(?:do (?:i|we) have|have (?:i|we) got|got)\s+(?:any(?:thing)?\s+)?(?:recipes?\s+)?"
                       r"(?:with|using|for|that uses?)\s+(.+?)[?.!]*$|"
                       r"^(?:any(?:thing)?|some(?:thing)?)\s+(?:recipes?\s+)?(?:with|using|for)\s+(.+?)[?.!]*$|"
                       r"^(.+?)\s+recipes[?.!]*$", re.I)

    def _rule_search(self, s, chat, text):
        m = self._FIND.match(text.strip())
        if not m:
            return None
        said = next(g for g in m.groups() if g)
        words = [w for w in re.findall(r"[\w'-]+", said) if w.lower() not in self._NOT_TOPIC and len(w) > 2]
        if not words or len(words) > 5:
            return None
        # Only take it in code when at least one word really is in the library. Superlatives ("my quickest recipes"),
        # moods and made-up words need the model's judgement, and _tool_search's ordering, so they're left to it.
        if not any(service.search(s, w, limit=1) for w in words):
            return None
        if re.search(r"\b(?:quickest|fastest|longest|slowest|shortest|best|worst|favou?rite|healthiest|easiest)\b", text, re.I):
            return None
        return self._tool_search(s, chat, {"ingredients": words, "_text": text})

    def _rule_show(self, s, chat, text):
        m = (re.match(r"^(?:show|open|display|read|pull up)\s+(?:me\s+)?(?:the\s+)?(.+?)(?:\s+recipe)?[.!]?$", text, re.I)
             or re.match(r"^what(?:'s| is| are)\s+(?:in|the ingredients (?:in|for|of))\s+(?:the\s+)?(.+?)(?:\s+recipe)?[?.!]?$", text, re.I)
             or re.match(r"^(?:what are |show |list )?(?:the )?ingredients (?:in|for|of)\s+(?:the\s+)?(.+?)(?:\s+recipe)?[?.!]?$", text, re.I)
             or re.match(r"^what(?:'s| is| do)?\s+(?:i |we )?(?:need|needed|required)\s+(?:for|to make)\s+(?:the\s+)?(.+?)(?:\s+recipe)?[?.!]?$", text, re.I))
        if not m:
            if not re.search(r"[?]|^(?:what|how|why|when|can|should|is|are|do|does|find|make|add|give|tell)\b", text, re.I) \
                    and 1 <= len(text.split()) <= 7:
                want = re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split()
                for r in service.search(s, " ".join(want), limit=50):      # a bare recipe name: open it
                    if re.sub(r"[^a-z0-9 ]+", " ", r.title.lower()).split() == want:
                        return self._tool_show(s, chat, {"recipe": r.title})
            return None
        res = resolve_recipe(s, m.group(1), None)
        if res.recipe:
            return self._tool_show(s, chat, {"recipe": res.recipe.title})
        return None

    # ------------------------------------------------------------------ model routing
    def _route_with_model(self, s, chat, text):
        msgs = [{"role": "system", "content": SYSTEM}]
        if chat.current_recipe_id and (r := s.get(Recipe, chat.current_recipe_id)):
            msgs.append({"role": "system", "content": f"The recipe currently being discussed is '{r.title}'."})
        # No earlier turns on purpose: a small model reuses old ingredients/filters ("Italian dinners" came back as
        # "chicken rice"). The remembered current recipe above covers "it" / "this recipe".
        msgs.append({"role": "user", "content": text})
        reply = self.backend.chat(msgs, tools=TOOLS, max_tokens=200)
        call = reply.tool_call
        if call is None:                                  # answered in prose: ask once more, insisting on a tool
            retry = msgs[:-1] + [{"role": "system", "content": "Respond ONLY by calling one tool. For a general cooking "
                                  "question, call explain."}, msgs[-1]]
            call = self.backend.chat(retry, tools=TOOLS, max_tokens=200).tool_call
        if call is None:                                  # still no action: treat it as a general question
            return self._explain(s, chat, text)
        call.arguments = dict(call.arguments or {}, _text=text)
        handler = {
            "search_recipes": self._tool_search, "show_recipe": self._tool_show, "edit_recipe": self._tool_edit,
            "add_note": self._tool_add_note, "scale_recipe": self._tool_scale, "convert_units": self._tool_convert,
            "substitute": self._tool_substitute, "start_cooking": self._tool_start_cooking,
        }.get(call.name)
        kind = {"search_recipes": "search", "show_recipe": "show", "edit_recipe": "edit", "add_note": "note",
                "scale_recipe": "scale", "convert_units": "convert", "substitute": "substitute",
                "start_cooking": "cook_start"}.get(call.name, "explain")
        if handler is None:                       # explain / answer / anything unknown -> a proper plain-text answer
            return self._explain(s, chat, text)
        out = handler(s, chat, call.arguments or {})
        out.kind = out.kind or kind
        return out

    # ------------------------------------------------------------------ tools
    def _tool_search(self, s, chat, a):
        said = (a.get("_text") or "") + " " + str(a.get("query") or "")
        ings = [str(x).strip() for x in (a.get("ingredients") or []) if str(x).strip()]
        terms = ings or [t for t in re.findall(r"[A-Za-z]{3,}", str(a.get("query") or "")) if t.lower() not in _FILLER]
        kw = {k: a.get(k) for k in ("dish_type", "meal_type", "ethnicity") if a.get(k)}
        if re.search(r"\b(sweet|dessert|desserts|treat|treats|after dinner)\b", said, re.I) and "meal_type" not in kw:
            kw["meal_type"] = "Dessert"                       # "something sweet" means dessert, not the word 'sweet'
            terms = [t for t in terms if t.lower() not in {"sweet", "dessert", "desserts", "treat", "treats", "after", "dinner"}]
        min_rating = _rating_from_text(a.get("min_rating"), a.get("_text"))
        mx = _minutes(a.get("max_minutes")) or _minutes_from_text(a.get("_text"))
        order = ("longest" if re.search(r"\b(longest|slowest|most time)\b", said, re.I)
                 else "quickest" if re.search(r"\b(quickest|fastest|shortest)\b", said, re.I) else None)
        constrained = bool(mx or min_rating or kw or order)

        def _hits(t):
            return bool(service.search(s, t, **kw))
        terms = [t[:-1] if (t.lower().endswith("s") and len(t) > 3 and not _hits(t) and _hits(t[:-1])) else t for t in terms]  # dinners -> dinner
        dropped = [t for t in terms if not _hits(t)]                        # words that match nothing ("weeknight")
        live = [t for t in terms if t not in dropped]
        if dropped and not live and not constrained:
            return self._none_found(f"I didn't find any recipes matching {' '.join(dropped)} in your library.", terms)
        found = service.search(s, " ".join(live), min_rating=min_rating, **kw)
        relaxed = False
        if not found and len(live) > 1:                    # relax: rank by how many terms match
            scored = {}
            for t in live:
                for r in service.search(s, t, **kw):
                    scored[r.id] = (scored.get(r.id, (0, r))[0] + 1, r)
            def _rank(x):
                n, r = x
                in_title = sum(1 for term in live if term.lower() in r.title.lower())
                return (-n, -in_title, -(r.rating or 0), r.title.lower())
            found = [r for n, r in sorted(scored.values(), key=_rank) if n >= max(1, len(live) // 2)]
            relaxed = bool(found)
        if mx:
            found = [r for r in found if r.total_time_minutes and r.total_time_minutes <= mx]
        if order:
            found = sorted([r for r in found if r.total_time_minutes], key=lambda r: r.total_time_minutes, reverse=(order == "longest"))
            found = found[:1] if order == "longest" else found[:3]
        else:
            found = sorted(found, key=lambda r: (-sum(1 for term in live if term.lower() in r.title.lower()),
                                                 -(r.rating or 0), r.title.lower()))[:8]
        if not found:
            what = " ".join(terms) or "that"
            return self._none_found(f"I didn't find any recipes matching {what}" + (f" in under {mx} minutes" if mx else "") +
                                    " in your library.", terms)
        self.focus.remember(kind="search", terms=live or terms,
                            filters={"max_minutes": mx, "min_rating": min_rating, **kw},
                            offered=[r.id for r in found])
        head = "Here's what I found" + (" (closest matches)" if relaxed else "") + ":"
        if dropped and live:
            head = f"No recipes mention {', '.join(dropped)}. Here's what matches {' and '.join(live)}:"
        lines = [f"• {r.title}" + (f" — {'★' * r.rating}" if r.rating else "") +
                 (f", {r.total_time_minutes} min" if r.total_time_minutes else "") for r in found]
        return Reply(head + "\n" + "\n".join(lines), recipes=_title_list(found), kind="search")

    def _none_found(self, msg: str, terms: list[str]) -> Reply:
        """Nothing in the library: see whether one of the favorite chefs has a page on it."""
        more = self._research(" ".join(terms)) if terms and self.chefs else None
        if more and more.links:
            return Reply(msg + "\n" + more.text, links=more.links)
        return Reply(msg)

    def _tool_show(self, s, chat, a):
        res = resolve_recipe(s, a.get("recipe"), chat.current_recipe_id)
        if not res.recipe and not res.candidates and a.get("_text"):      # model gave a bogus name: search what was said
            return self._tool_search(s, chat, {"query": a["_text"], "_text": a["_text"]})
        r, err = self._recipe(s, chat, a.get("recipe"))
        if err:
            return err
        r = service.get_recipe(s, r.id)
        self.focus.remember(kind="show", terms=[w for w in re.findall(r"[a-z]+", r.title.lower()) if len(w) > 3][:3],
                            offered=[r.id])
        meta = " · ".join(x for x in [f"Serves {r.servings}" if r.servings else "",
                                       f"{r.total_time_minutes} min" if r.total_time_minutes else "",
                                       "★" * r.rating if r.rating else ""] if x)
        ings = "\n".join(f"• {i.raw}" for i in r.ingredients)
        steps = "\n".join(f"{n}. {i.text}" for n, i in enumerate(r.instructions, 1)) or "(no steps saved yet)"
        spoken = ", ".join(x for x in [r.title, f"{r.rating} stars" if r.rating else "",
                                       f"{r.total_time_minutes} minutes" if r.total_time_minutes else "",
                                       f"serves {r.servings}" if r.servings else ""] if x)
        tail = (f" {len(r.ingredients)} ingredients and {len(r.instructions)} steps. "
                f"Say 'ingredients', or 'cook it' to start." if r.instructions else
                f" {len(r.ingredients)} ingredients, but no steps saved.")
        return Reply(f"{r.title}\n{meta}\n\nIngredients:\n{ings}\n\nSteps:\n{steps}", recipes=_title_list([r]),
                     recipe_id=r.id, speech=spoken + "." + tail, kind="show")

    def _tool_edit(self, s, chat, a):
        r, err = self._recipe(s, chat, a.get("recipe"))
        if err:
            return err
        r = service.get_recipe(s, r.id)
        op = {k: v for k, v in a.items() if k not in ("recipe", "_text") and v not in (None, "")}
        _fix_edit_op(op, a.get("_text") or "")
        if op.get("action") == "add_ingredient" and (more := _more_phrase(r, a.get("_text") or "")):
            op = {"action": "adjust_amount", "direction": "add", **more}        # "1 tbsp more oil" / "an extra egg" = increase what exists
        if op.get("action") in ("adjust_amount", "set_amount", "set_ingredient", "remove_ingredient") and not op.get("ingredient"):
            guess = edits.guess_ingredient(r, a.get("_text") or "")
            if guess:
                op["ingredient"] = guess
        try:
            plan = edits.plan_edit(r, op)
        except edits.EditError as e:
            return Reply(str(e))
        for old in s.scalars(select(PendingAction).where(PendingAction.session_id == chat.id, PendingAction.status == "pending")):
            old.status = "cancelled"
        pa = PendingAction(session_id=chat.id, recipe_id=r.id, payload=json.dumps(op), summary=plan.summary)
        s.add(pa)
        s.flush()
        return Reply(f"Here's the change I'd make to {r.title}. Apply it?",
                     pending={"id": pa.id, "summary": plan.summary, "diff": [list(d) for d in plan.diff]}, recipe_id=r.id)

    def _apply_pending(self, s, chat, pend: PendingAction):
        try:
            edits.apply_edit(s, pend.recipe_id, json.loads(pend.payload), pend.summary)
        except edits.EditError as e:
            pend.status = "cancelled"
            return Reply(f"I couldn't apply that any more: {e}", error=True)
        pend.status = "applied"
        r = s.get(Recipe, pend.recipe_id)
        chat.current_recipe_id = pend.recipe_id
        return Reply(f"Done: {pend.summary} ({r.title}). Say 'undo' to revert it.", recipe_id=pend.recipe_id)

    def _undo(self, s, chat):
        res = edits.undo_last(s, chat.current_recipe_id) or edits.undo_last(s, None)
        if not res:
            return Reply("There's nothing to undo.")
        rev, r = res
        chat.current_recipe_id = r.id
        return Reply(f"Undone: {rev.reason} ({r.title}).", recipe_id=r.id)

    def _tool_add_note(self, s, chat, a):
        r, err = self._recipe(s, chat, a.get("recipe"))
        if err:
            return err
        text = str(a.get("text") or "").strip()
        if not text:
            return Reply("What should the note say?")
        if (m := re.fullmatch(r"(\d)\s*(?:stars?|out of 5|/5)", text, re.I)):          # "4 stars" is a rating, not a note
            return self._tool_edit(s, chat, {"recipe": a.get("recipe"), "action": "set_rating", "value": m.group(1),
                                             "_text": a.get("_text")})
        service.add_note(s, r.id, text)
        return Reply(f"Saved a note on {r.title}: “{text}”. You can edit it on the recipe page.", recipe_id=r.id)

    def _tool_scale(self, s, chat, a):
        r, err = self._recipe(s, chat, a.get("recipe"))
        if err:
            return err
        r = service.get_recipe(s, r.id)
        try:
            servings = float(a["servings"]) if a.get("servings") not in (None, "") else None
            factor = float(a["factor"]) if a.get("factor") not in (None, "") else None
            if (servings or factor) and a.get("_text") and not _SCALE_CUES.search(a["_text"]):
                return Reply(f"Do you want to scale all of {r.title}, or change the amount of one ingredient? "
                             f"(For example: 'scale {r.title} to 8 servings' or 'change the rice to 3 cups'.)")
            said = _servings_from_text(a.get("_text"))
            if said and not re.search(r"\b(double|triple|halve|half|times|x)\b", a.get("_text", "").lower()):
                servings, factor = said, None        # "for 8 people" means 8 servings, whatever number the model put where
            if servings is None and factor is None:
                factor = _factor_from_text(a.get("_text"))
            f, lines = scaling.scale_recipe(r, servings, factor)
            if abs(f - 1) < 1e-9:
                return Reply(f"That's already what {r.title} is written for ({r.servings or 'its current'} servings).")
        except (ValueError, TypeError) as e:
            return Reply(str(e))
        label = f"{servings:g} servings" if servings and factor is None else f"×{units.format_quantity(f)}"
        note = "\n(This is only a preview; the saved recipe is unchanged.)"
        return Reply(f"{r.title} scaled to {label}:\n" + "\n".join(f"• {l}" for l in lines) + note, recipe_id=r.id)

    def _tool_convert(self, s, chat, a):
        try:
            val = units.to_float(units.normalize(str(a.get("value"))).strip())
            out = units.convert(val, str(a.get("from_unit")), str(a.get("to_unit")))
        except (ValueError, ZeroDivisionError, TypeError) as e:
            return Reply(str(e) if "can't convert" in str(e) else "I couldn't work out that conversion.")
        fu, tu = str(a.get("from_unit")).strip(), str(a.get("to_unit")).strip()
        return Reply(f"{val:g} {fu} = {out:.2f}".rstrip("0").rstrip(".") + f" {tu}")

    def _tool_substitute(self, s, chat, a):
        name = str(a.get("ingredient") or "").strip()
        if not name:
            return Reply("Which ingredient do you want a substitute for?")
        hit = substitutions.lookup(name)
        if hit:
            key, options = hit
            return Reply(f"Substitutes for {key}:\n" + "\n".join(f"• {o}" for o in options))
        return self._explain(s, chat, f"What can I use as a substitute for {name} in cooking or baking?")

    def _tool_start_cooking(self, s, chat, a):
        r, err = self._recipe(s, chat, a.get("recipe"))
        if err:
            return err
        r = service.get_recipe(s, r.id)
        if not r.instructions:
            return Reply(f"{r.title} has no steps saved yet, so I can't walk you through it.")
        chat.mode, chat.cook_step = "cooking", 0
        step, timers = cook.show_step(r, 0)
        ings = "\n".join(f"• {i.raw}" for i in r.ingredients)
        self.focus.remember(kind="cook_start", offered=[r.id])
        return Reply(f"Let's cook {r.title}! You'll need:\n{ings}\n\nSay 'next', 'back', 'repeat', 'step N', 'ingredients', "
                     f"'explain', or 'stop'.\n\n{step}", timers=timers, recipe_id=r.id,
                     speech=f"Let's cook {r.title}, {len(r.instructions)} steps. {_step_speech(step)}", kind="cook_start")

    def _cook_command(self, s, chat, cmd, arg):
        r = service.get_recipe(s, chat.current_recipe_id) if chat.current_recipe_id else None
        if r is None:
            chat.mode = "chat"
            return Reply("I lost track of the recipe, so I've left cooking mode.")
        n = len(r.instructions)
        if cmd == "stop":
            chat.mode = "chat"
            return Reply(f"All done with {r.title}! Want me to save a note about how it went? "
                         f"Say 'note: ...' and I'll add it.")
        if cmd == "ingredients":
            return Reply("Ingredients:\n" + "\n".join(f"• {i.raw}" for i in r.ingredients))
        if cmd == "explain":
            st = r.instructions[chat.cook_step].text
            return self._explain(s, chat, f"Explain this cooking step simply, for {r.title}: {st}",
                                 research=False, thread=False)   # the step text is already in the question
        idx = chat.cook_step
        if cmd == "next":
            if idx >= n - 1:
                return Reply("That was the last step! Say 'done' to finish, or 'back' to go over a step again.")
            idx += 1
        elif cmd == "back":
            idx = max(0, idx - 1)
        elif cmd == "restart":
            idx = 0
        elif cmd == "goto":
            if not 1 <= arg <= n:
                return Reply(f"{r.title} has {n} steps; pick a step from 1 to {n}.")
            idx = arg - 1
        elif cmd == "timer":
            if arg:                                    # "set a timer for 25 minutes" carries its own duration
                mins = arg / 60
                label = f"{mins:g} minutes" if mins >= 1 else f"{arg} seconds"
                return Reply(f"Timer set for {label}.", timers=[{"label": label, "seconds": int(arg)}])
            _, timers = cook.show_step(r, idx)
            if timers:
                return Reply(f"This step needs {timers[0]['label']}.", timers=timers)
            return Reply("There's no time mentioned in this step. Say 'set a timer for 10 minutes' if you want one.")
        chat.cook_step = idx
        step, timers = cook.show_step(r, idx)
        return Reply(step, timers=timers, speech=_step_speech(step))

    # ------------------------------------------------------------------ explain
    def _explain(self, s, chat, question: str, research: bool = True, thread: bool = True) -> Reply:
        ctx = []
        if self.kb and self.kb.count():
            passages = self.kb.search(question)
            if passages:
                ctx.append("Reference material (cite the source name in brackets if you use it):\n" +
                           "\n".join(f"[{p.source}] {p.text}" for p in passages))
        if chat.current_recipe_id and (r := s.get(Recipe, chat.current_recipe_id)):
            ctx.append(f"The user is looking at the recipe '{r.title}'.")
        msgs = [{"role": "system", "content": EXPLAIN_SYSTEM + ("\n\n" + "\n\n".join(ctx) if ctx else "")}]
        if thread and dialog.refers_back(question):
            # Only for open questions, and only here: the TOOL router still gets no history, because a 3B model
            # reuses old ingredients and filters when it can see them. An explanation needs the thread; routing doesn't.
            past = list(s.scalars(select(ChatMessage).where(ChatMessage.session_id == chat.id)
                                  .order_by(ChatMessage.id.desc()).limit(5)))[::-1][:-1]
            msgs += [{"role": "assistant" if m.role == "assistant" else "user", "content": m.text[:400]} for m in past]
        msgs.append({"role": "user", "content": question})
        out = self.backend.chat(msgs, tools=None, max_tokens=170)
        text = out.text or "Sorry, I don't have a good answer for that."
        extra = self._research(question, answer=out.text or "") if (self.chefs and research) else None
        said = _first_sentences(text, 3)
        if extra:
            return Reply(f"{text}\n\n{extra.text}", links=extra.links, kind="explain", speech=said)
        return Reply(text, kind="explain", speech=said)
