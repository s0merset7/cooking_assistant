"""Suggested values for the tag dropdowns. Users can add more in the UI; those are stored on recipes."""

MEAL_TYPES = ["Breakfast", "Brunch", "Lunch", "Dinner", "Appetizer", "Snack", "Side", "Dessert", "Drink"]

DISH_TYPES = [
    "Pasta", "Rice", "Noodles", "Meat", "Chicken", "Beef", "Pork", "Seafood", "Vegetarian", "Soup", "Stew",
    "Salad", "Sandwich", "Pizza", "Casserole", "Stir Fry", "Curry", "Dumplings", "Eggs", "Potatoes", "Sauce",
    "Dip", "Bread", "Cake", "Cookies", "Pie", "Pastry", "Ice Cream", "Roast", "Grilled", "Slow Cooker",
    "One Pot", "Sheet Pan", "Wings", "Tacos",
]

ETHNICITIES = [
    "American", "Italian", "Mexican", "Chinese", "Japanese", "Korean", "Thai", "Vietnamese", "Indian",
    "Asian", "Mediterranean", "Middle Eastern", "Greek", "French", "Spanish", "German", "British",
    "Southern", "Cajun", "Caribbean", "Latin American", "African", "Fusion",
]

PRESETS = {"meal_type": MEAL_TYPES, "dish_type": DISH_TYPES, "ethnicity": ETHNICITIES}
