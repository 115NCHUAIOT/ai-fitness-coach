-- Where price_twd comes from: retail = shelf price checked in store/official page;
-- wholesale = converted from government wholesale data; estimate = rough estimate.
ALTER TABLE nutrition_product ADD COLUMN price_basis TEXT
    CHECK (price_basis IS NULL OR price_basis IN ('retail','wholesale','estimate'));
