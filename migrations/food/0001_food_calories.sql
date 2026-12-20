-- Food vision, calorie calculation, and meal confirmation tables.
-- Compatible with SQLite (local dev) and adaptable to Postgres.

CREATE TABLE IF NOT EXISTS food_reference_items (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    default_serving_g REAL NOT NULL CHECK (default_serving_g > 0),
    default_unit TEXT NOT NULL DEFAULT 'g',
    kcal_per_100g REAL CHECK (kcal_per_100g IS NULL OR kcal_per_100g >= 0),
    protein_per_100g REAL CHECK (protein_per_100g IS NULL OR protein_per_100g >= 0),
    carbs_per_100g REAL CHECK (carbs_per_100g IS NULL OR carbs_per_100g >= 0),
    fat_per_100g REAL CHECK (fat_per_100g IS NULL OR fat_per_100g >= 0),
    allergens_json TEXT,
    source_name TEXT NOT NULL,
    source_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS food_uploads (
    image_ref TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    object_key TEXT NOT NULL,
    declared_content_type TEXT NOT NULL,
    declared_size_bytes INTEGER NOT NULL CHECK (declared_size_bytes > 0),
    actual_content_type TEXT,
    actual_size_bytes INTEGER,
    width_px INTEGER,
    height_px INTEGER,
    status TEXT NOT NULL CHECK (status IN ('pending', 'uploaded', 'committed', 'deleted')),
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    uploaded_at TEXT,
    deleted_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_food_uploads_user ON food_uploads(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_food_uploads_cleanup ON food_uploads(status, expires_at);

CREATE TABLE IF NOT EXISTS food_analyses (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    image_ref TEXT NOT NULL REFERENCES food_uploads(image_ref),
    image_deleted INTEGER NOT NULL DEFAULT 0 CHECK (image_deleted IN (0, 1)),
    provider TEXT NOT NULL,
    model_version TEXT NOT NULL,
    source TEXT NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    attempt INTEGER NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
    lease_owner TEXT,
    lease_expires_at TEXT,
    heartbeat_at TEXT,
    error_code TEXT,
    error_message TEXT,
    uncertainty_note TEXT,
    budget_day_taipei TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_food_analyses_user ON food_analyses(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_food_analyses_queue ON food_analyses(status, lease_expires_at);

CREATE TABLE IF NOT EXISTS food_analysis_items (
    id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL REFERENCES food_analyses(id) ON DELETE CASCADE,
    food_code TEXT,
    name TEXT NOT NULL,
    estimated_grams REAL CHECK (estimated_grams IS NULL OR estimated_grams > 0),
    estimated_unit TEXT NOT NULL DEFAULT 'g',
    estimated_quantity REAL CHECK (estimated_quantity IS NULL OR estimated_quantity > 0),
    corrected_grams REAL CHECK (corrected_grams IS NULL OR corrected_grams > 0),
    corrected_unit TEXT NOT NULL DEFAULT 'g',
    corrected_quantity REAL CHECK (corrected_quantity IS NULL OR corrected_quantity > 0),
    kcal REAL CHECK (kcal IS NULL OR kcal >= 0),
    protein_g REAL CHECK (protein_g IS NULL OR protein_g >= 0),
    carbs_g REAL CHECK (carbs_g IS NULL OR carbs_g >= 0),
    fat_g REAL CHECK (fat_g IS NULL OR fat_g >= 0),
    kcal_per_100g REAL CHECK (kcal_per_100g IS NULL OR kcal_per_100g >= 0),
    protein_per_100g REAL CHECK (protein_per_100g IS NULL OR protein_per_100g >= 0),
    carbs_per_100g REAL CHECK (carbs_per_100g IS NULL OR carbs_per_100g >= 0),
    fat_per_100g REAL CHECK (fat_per_100g IS NULL OR fat_per_100g >= 0),
    confidence TEXT NOT NULL DEFAULT 'medium' CHECK (confidence IN ('high', 'medium', 'low')),
    nutrient_source TEXT NOT NULL,
    nutrient_version TEXT NOT NULL,
    is_missing_nutrition INTEGER NOT NULL DEFAULT 0 CHECK (is_missing_nutrition IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_food_analysis_items_aid ON food_analysis_items(analysis_id, sort_order);

CREATE TABLE IF NOT EXISTS meals (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    analysis_id TEXT REFERENCES food_analyses(id),
    eaten_at TEXT NOT NULL,
    local_day TEXT NOT NULL,
    meal_type TEXT NOT NULL DEFAULT 'meal' CHECK (meal_type IN ('breakfast', 'lunch', 'dinner', 'snack', 'meal')),
    note TEXT,
    source TEXT NOT NULL CHECK (source IN ('model_estimate', 'manual', 'mixed')),
    total_kcal REAL CHECK (total_kcal IS NULL OR total_kcal >= 0),
    total_protein_g REAL CHECK (total_protein_g IS NULL OR total_protein_g >= 0),
    total_carbs_g REAL CHECK (total_carbs_g IS NULL OR total_carbs_g >= 0),
    total_fat_g REAL CHECK (total_fat_g IS NULL OR total_fat_g >= 0),
    has_missing_nutrients INTEGER NOT NULL DEFAULT 0 CHECK (has_missing_nutrients IN (0, 1)),
    formula_snapshot_json TEXT NOT NULL,
    nutrition_sync_status TEXT NOT NULL DEFAULT 'not_configured',
    nutrition_sync_detail TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_meals_user_day ON meals(user_id, eaten_at DESC);

CREATE TABLE IF NOT EXISTS meal_items (
    id TEXT PRIMARY KEY,
    meal_id TEXT NOT NULL REFERENCES meals(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    confirmed_grams REAL CHECK (confirmed_grams IS NULL OR confirmed_grams > 0),
    confirmed_unit TEXT NOT NULL DEFAULT 'g',
    confirmed_quantity REAL CHECK (confirmed_quantity IS NULL OR confirmed_quantity > 0),
    nutrient_snapshot_json TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_meal_items_mid ON meal_items(meal_id, sort_order);

CREATE TABLE IF NOT EXISTS food_idempotency_records (
    user_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    response_json TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    PRIMARY KEY (user_id, operation, idempotency_key)
);

CREATE TABLE IF NOT EXISTS food_vision_budgets (
    scope_key TEXT NOT NULL,
    day_taipei TEXT NOT NULL,
    used_count INTEGER NOT NULL DEFAULT 0 CHECK (used_count >= 0),
    reserved_count INTEGER NOT NULL DEFAULT 0 CHECK (reserved_count >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (scope_key, day_taipei)
);
