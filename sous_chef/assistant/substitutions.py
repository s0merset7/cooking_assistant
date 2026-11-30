"""Curated ingredient substitutions. Deterministic and reviewable; the LLM is only used for things not listed here."""
from __future__ import annotations

import re

# ingredient -> list of "amount-of-substitute" notes (for the typical amount of 1 unit of the original)
SUBS: dict[str, list[str]] = {
    "buttermilk": ["1 cup milk + 1 tbsp lemon juice or white vinegar (rest 5 min)", "3/4 cup plain yogurt + 1/4 cup milk"],
    "egg": ["1 tbsp ground flax + 3 tbsp water (baking, rest 5 min)", "1/4 cup unsweetened applesauce (baking)", "1/4 cup plain yogurt (baking)"],
    "butter": ["7/8 cup neutral oil per 1 cup butter (baking)", "equal amount of margarine", "1 cup olive oil for 1 1/4 cups butter in savory dishes"],
    "heavy cream": ["3/4 cup milk + 1/4 cup melted butter (not for whipping)", "1 cup half-and-half + butter, or full-fat coconut cream"],
    "half and half": ["1/2 cup milk + 1/2 cup heavy cream"],
    "sour cream": ["equal amount of plain Greek yogurt"],
    "yogurt": ["equal amount of sour cream", "buttermilk, thinned (in baking reduce other liquid slightly)"],
    "milk": ["equal amount of unsweetened soy or oat milk", "1/2 cup evaporated milk + 1/2 cup water"],
    "brown sugar": ["1 cup white sugar + 1 tbsp molasses"],
    "powdered sugar": ["1 cup white sugar blended with 1 tbsp cornstarch until fine"],
    "honey": ["equal amount of maple syrup", "1 1/4 cups sugar + 1/4 cup water per cup of honey"],
    "baking powder": ["1/4 tsp baking soda + 1/2 tsp cream of tartar per 1 tsp"],
    "cornstarch": ["2 tbsp all-purpose flour per 1 tbsp cornstarch (thickening)", "1 tbsp arrowroot per 1 tbsp cornstarch"],
    "all purpose flour": ["1 cup cake flour + 2 tbsp (adds a bit more structure)", "equal amount of bread flour (chewier)"],
    "cake flour": ["1 cup all-purpose flour minus 2 tbsp, plus 2 tbsp cornstarch"],
    "wine": ["equal amount of broth + 1 tsp vinegar or lemon juice"],
    "white wine": ["equal amount of chicken broth + 1 tsp lemon juice"],
    "soy sauce": ["tamari (gluten-free)", "coconut aminos (sweeter, use slightly more)"],
    "fish sauce": ["soy sauce + a squeeze of lime (less funky)"],
    "oyster sauce": ["1 tbsp soy sauce + 1/2 tsp sugar per tbsp"],
    "rice vinegar": ["apple cider vinegar + pinch of sugar", "white wine vinegar + pinch of sugar"],
    "lemon juice": ["half the amount of white vinegar", "lime juice 1:1"],
    "garlic": ["1/8 tsp garlic powder per clove"],
    "onion": ["1 tbsp onion powder per medium onion", "equal amount of shallots or leeks"],
    "tomato paste": ["3 tbsp ketchup per 1 tbsp paste (sweeter)"],
    "chicken broth": ["vegetable broth 1:1", "1 bouillon cube + 1 cup hot water"],
    "breadcrumbs": ["crushed crackers or panko 1:1", "rolled oats (meatballs/meatloaf)"],
    "parmesan": ["pecorino romano 1:1 (saltier)", "grana padano 1:1"],
    "ricotta": ["cottage cheese, drained and blended"],
    "cilantro": ["flat-leaf parsley (different flavor, no soapy note)"],
    "basil": ["oregano or thyme, using about half as much if dried"],
    "fresh herbs": ["1/3 the amount of the dried version"],
    "shallot": ["equal amount of mild onion plus a pinch of garlic"],
    "cream cheese": ["mascarpone 1:1", "strained Greek yogurt (tangier)"],
    "mayonnaise": ["equal amount of Greek yogurt or sour cream"],
    "vanilla extract": ["equal amount of maple syrup (or a bit of vanilla bean paste)"],
}
_ALIASES = {"eggs": "egg", "white wine": "white wine", "red wine": "wine", "ap flour": "all purpose flour",
            "flour": "all purpose flour", "all-purpose flour": "all purpose flour", "cream": "heavy cream",
            "whipping cream": "heavy cream", "yoghurt": "yogurt", "scallion": "onion", "parmigiano": "parmesan",
            "parmesan cheese": "parmesan", "lemon": "lemon juice", "herbs": "fresh herbs", "vanilla": "vanilla extract",
            "tamari": "soy sauce", "shallots": "shallot", "garlic clove": "garlic", "cloves of garlic": "garlic"}


def lookup(name: str) -> tuple[str, list[str]] | None:
    n = re.sub(r"[^a-z ]", " ", (name or "").lower()).replace("-", " ")
    n = " ".join(n.split())
    n = _ALIASES.get(n, n)
    if n in SUBS:
        return n, SUBS[n]
    for key in sorted(SUBS, key=len, reverse=True):        # "unsalted butter" -> butter
        if re.search(rf"\b{re.escape(key)}s?\b", n):
            return key, SUBS[key]
    return None
