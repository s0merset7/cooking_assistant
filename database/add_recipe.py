from database_setup import session, Recipe, Ingredient, Instruction, Tag, Note, Version

# Create a recipe
recipe = Recipe(
    title="Test Spaghetti",
    source_url="https://example.com/spaghetti",
    servings="4",
    total_time_minutes=30,
    image_url="https://example.com/spaghetti.jpg",
    rating=4.5
)

# Ingredients
recipe.ingredients = [
    Ingredient(name="Spaghetti", quantity=200, unit="g"),
    Ingredient(name="Tomato Sauce", quantity=1, unit="cup"),
    Ingredient(name="Salt", quantity=1, unit="tsp")
]

# Instructions
recipe.instructions = [
    Instruction(step_number=1, text="Boil water in a pot."),
    Instruction(step_number=2, text="Add spaghetti and cook for 10 minutes."),
    Instruction(step_number=3, text="Drain and add sauce.")
]

# Tags
recipe.tags = [
    Tag(tag_type="dish_type", tag_value="pasta"),
    Tag(tag_type="dish_ethnicity", tag_value="Italian"),
    Tag(tag_type="type_of_meal", tag_value="dinner")
]

# Version
recipe.versions = [Version(changes="Initial creation")]

# Add recipe to session and commit
session.add(recipe)
session.commit()

print("✅ Recipe added to the database!")
