"""Tool schemas shown to the model. Kept terse: every token costs seconds on a CPU-only machine."""


def _fn(name, desc, props, required=()):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(required)}}}


_S = {"type": "string"}
_N = {"type": "number"}

TOOLS = [
    _fn("search_recipes", "Find recipes in the library by ingredients, text, tags, time or rating.",
        {"query": _S, "ingredients": {"type": "array", "items": _S}, "max_minutes": {"type": "integer"},
         "dish_type": _S, "meal_type": _S, "ethnicity": _S, "min_rating": {"type": "integer"}}),
    _fn("show_recipe", "Display one recipe.", {"recipe": _S}, ["recipe"]),
    _fn("edit_recipe", "Change a recipe. action is one of: adjust_amount (add/subtract: ingredient, amount, unit, direction add|subtract), set_amount (make it exactly: ingredient, amount, unit), "
        "set_ingredient (ingredient, text), add_ingredient (text), remove_ingredient (ingredient), replace_step (step, text), "
        "add_step (text), remove_step (step), set_rating (value 1-5), add_tag/remove_tag (kind meal_type|dish_type|ethnicity, value), "
        "set_servings (value), set_time (value minutes).",
        {"recipe": _S, "action": _S, "ingredient": _S, "amount": _N, "unit": _S, "direction": _S, "text": _S,
         "step": {"type": "integer"}, "value": _S, "kind": _S}, ["recipe", "action"]),
    _fn("add_note", "Save a note about how a recipe turned out or what was changed.", {"recipe": _S, "text": _S}, ["text"]),
    _fn("scale_recipe", "Scale a recipe to a number of servings, or by a factor.",
        {"recipe": _S, "servings": {"type": "integer"}, "factor": _N}, ["recipe"]),
    _fn("convert_units", "Convert a measurement between units.", {"value": _N, "from_unit": _S, "to_unit": _S},
        ["value", "from_unit", "to_unit"]),
    _fn("substitute", "Suggest a substitute for an ingredient.", {"ingredient": _S}, ["ingredient"]),
    _fn("start_cooking", "Walk the user through a recipe step by step.", {"recipe": _S}),
    _fn("explain", "Answer any other cooking question (terms, techniques, food safety).", {"question": _S}, ["question"]),
]
