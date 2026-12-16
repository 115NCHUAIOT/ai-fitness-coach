-- Convenience-store products. Nutrients are PER PACKAGE/SERVING as printed on the label.
-- data_status: verified = checked against the label/official page on verified_on;
--              unverified = derived from a reference database or serving size assumed.
CREATE TABLE IF NOT EXISTS nutrition_product (
    id TEXT PRIMARY KEY,
    store TEXT NOT NULL CHECK (store IN ('7-11','family','hilife','ok','generic')),
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('carb','protein','main','fruit','drink')),
    serving_desc TEXT NOT NULL,
    serving_g REAL CHECK (serving_g IS NULL OR serving_g > 0),
    kcal REAL NOT NULL CHECK (kcal >= 0),
    protein_g REAL NOT NULL CHECK (protein_g >= 0),
    carbs_g REAL NOT NULL CHECK (carbs_g >= 0),
    fat_g REAL NOT NULL CHECK (fat_g >= 0),
    sodium_mg REAL CHECK (sodium_mg IS NULL OR sodium_mg >= 0),
    price_twd INTEGER CHECK (price_twd IS NULL OR price_twd >= 0),
    diet TEXT NOT NULL CHECK (diet IN ('vegan','vegetarian','omnivore')),
    allergens TEXT,
    source_url TEXT NOT NULL,
    verified_on TEXT,
    data_status TEXT NOT NULL CHECK (data_status IN ('verified','unverified'))
);
CREATE INDEX IF NOT EXISTS nutrition_product_store ON nutrition_product(store, role);
