"""Turn a recipe's source (URL or free text) into the short label printed on cards."""
from __future__ import annotations

import re
from urllib.parse import urlparse

# registrable domain label -> display name. Anything not listed falls back to a tidy-up of the domain.
SITE_NAMES = {
    "allrecipes": "Allrecipes", "amateurprochef": "Amateur Pro Chef", "anitalianinmykitchen": "An Italian in My Kitchen",
    "bbqhero": "BBQ Hero", "bonappetit": "Bon Appétit", "breadbakebeyond": "Bread Bake Beyond",
    "brianlagerstrom": "Brian Lagerstrom", "chelseasmessyapron": "Chelsea's Messy Apron",
    "damndelicious": "Damn Delicious", "delish": "Delish", "downshiftology": "Downshiftology",
    "eatingwell": "EatingWell", "epicurious": "Epicurious", "essenparadies": "Essen Paradies",
    "everyplate": "EveryPlate", "favfamilyrecipes": "Fav Family Recipes", "foodandwine": "Food and Wine",
    "foodnetwork": "Food Network", "gimmesomeoven": "Gimme Some Oven", "healthyrecipesblogs": "Healthy Recipes Blogs",
    "hellofresh": "HelloFresh", "iheartnaptime": "I Heart Naptime", "instagram": "Instagram",
    "justonecookbook": "Just One Cookbook", "kaynutrition": "Kay Nutrition", "littlespicejar": "Little Spice Jar",
    "minimalistbaker": "Minimalist Baker", "pappardellespasta": "Pappardelle's Pasta",
    "platedcravings": "Plated Cravings", "recipetineats": "RecipeTin Eats",
    "sallysbakingaddiction": "Sally's Baking Addiction", "sipandfeast": "Sip and Feast",
    "spendwithpennies": "Spend with Pennies", "tastesbetterfromscratch": "Tastes Better from Scratch",
    "thecookierookie": "The Cookie Rookie", "thegoodbite": "The Good Bite", "thekitchengirl": "The Kitchen Girl",
    "thekitchn": "The Kitchn", "thespruceeats": "The Spruce Eats", "thewholecook": "The Whole Cook",
    "thewoksoflife": "The Woks of Life", "vikalinka": "Vikalinka",
    # common sites not (yet) in the collection
    "seriouseats": "Serious Eats", "nytimes": "NYT Cooking", "bbcgoodfood": "BBC Good Food", "bbc": "BBC Food",
    "kingarthurbaking": "King Arthur Baking", "budgetbytes": "Budget Bytes", "cookieandkate": "Cookie and Kate",
    "pinchofyum": "Pinch of Yum", "smittenkitchen": "Smitten Kitchen", "tasty": "Tasty", "simplyrecipes": "Simply Recipes",
    "youtube": "YouTube", "youtu": "YouTube", "tiktok": "TikTok", "facebook": "Facebook", "pinterest": "Pinterest",
    "foodnetwork": "Food Network", "cooksillustrated": "Cook's Illustrated", "americastestkitchen": "America's Test Kitchen",
    "marthastewart": "Martha Stewart", "tasteofhome": "Taste of Home", "thepioneerwoman": "The Pioneer Woman",
    "sugarspunrun": "Sugar Spun Run", "halfbakedharvest": "Half Baked Harvest", "loveandlemons": "Love and Lemons",
}
_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "ac"}


def domain_label(host: str) -> str:
    """'www.foodandwine.com' -> 'foodandwine' (handles .co.uk style suffixes)."""
    parts = [p for p in host.lower().split(".") if p]
    if parts and parts[0] == "www":
        parts = parts[1:]
    if len(parts) >= 3 and parts[-2] in _SECOND_LEVEL and len(parts[-1]) == 2:
        return parts[-3]
    return parts[-2] if len(parts) >= 2 else (parts[0] if parts else "")


def source_label(url: str | None, text: str | None = None) -> str | None:
    """Printed-card source: a URL becomes its site name ('Food and Wine'); free text is kept as written."""
    if url:
        try:
            host = urlparse(url.strip()).hostname or ""
        except ValueError:
            host = ""
        label = domain_label(host)
        if label:
            return SITE_NAMES.get(label) or re.sub(r"[-_]+", " ", label).title()
    return (text or "").strip() or None
