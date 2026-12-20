CREATE TABLE IF NOT EXISTS nutrition_food (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, diet TEXT NOT NULL,
    allergens TEXT, fdc_id INTEGER NOT NULL,
    kcal REAL NOT NULL, protein_g REAL NOT NULL, carbs_g REAL NOT NULL, fat_g REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS nutrition_recipe (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, occasion TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS nutrition_ingredient (
    recipe_id TEXT NOT NULL REFERENCES nutrition_recipe(id),
    food_id TEXT NOT NULL REFERENCES nutrition_food(id),
    grams REAL NOT NULL CHECK (grams > 0), PRIMARY KEY(recipe_id, food_id)
);
CREATE TABLE IF NOT EXISTS nutrition_plan (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, request_key TEXT NOT NULL,
    fingerprint TEXT NOT NULL, day TEXT NOT NULL, snapshot TEXT NOT NULL,
    UNIQUE(owner, request_key)
);
CREATE INDEX IF NOT EXISTS nutrition_plan_history ON nutrition_plan(owner, day);
-- Updated by the confirmed-meal workflow. A suggested plan is never a consumed meal.
CREATE TABLE IF NOT EXISTS nutrition_intake (
    owner TEXT NOT NULL, meal_id TEXT NOT NULL, day TEXT NOT NULL,
    kcal REAL NOT NULL CHECK(kcal >= 0), protein_g REAL NOT NULL CHECK(protein_g >= 0),
    carbs_g REAL NOT NULL CHECK(carbs_g >= 0), fat_g REAL NOT NULL CHECK(fat_g >= 0),
    PRIMARY KEY(owner, meal_id)
);
CREATE INDEX IF NOT EXISTS nutrition_intake_day ON nutrition_intake(owner, day);
