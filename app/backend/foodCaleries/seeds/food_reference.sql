-- Versioned seed data for common Taiwanese foods and runner staples.
-- Nutrients are per 100g edible portion. Does not overwrite user records on startup.

INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES
('tw-white-rice', '白飯', '["米飯","白米飯","steamed rice"]', 180, 'g', 183.0, 3.1, 41.0, 0.3, '[]', 'TFDA食品營養成分資料集', 'tfda-v1'),
('tw-chicken-breast', '舒肥雞胸肉', '["雞胸肉","水煮雞胸","chicken breast"]', 120, 'g', 110.0, 23.0, 0.5, 1.5, '[]', 'TFDA食品營養成分資料集', 'tfda-v1'),
('tw-braised-egg', '滷蛋', '["茶葉蛋","水煮蛋","egg"]', 55, 'g', 144.0, 12.6, 1.7, 9.5, '["egg"]', 'TFDA食品營養成分資料集', 'tfda-v1'),
('tw-broccoli', '水煮花椰菜', '["綠花椰菜","花椰菜","broccoli"]', 100, 'g', 33.0, 3.0, 5.2, 0.4, '[]', 'TFDA食品營養成分資料集', 'tfda-v1'),
('tw-sweet-potato', '烤地瓜', '["地瓜","番薯","sweet potato"]', 150, 'g', 124.0, 1.4, 29.5, 0.2, '[]', 'TFDA食品營養成分資料集', 'tfda-v1'),
('tw-lurou-rice', '滷肉飯', '["魯肉飯","braised pork rice"]', 250, 'g', 198.0, 6.2, 26.0, 7.6, '["soy","gluten"]', 'TFDA食品營養成分資料集', 'tfda-v1'),
('tw-soy-milk', '無糖豆漿', '["豆漿","無加糖豆漿","soy milk"]', 300, 'ml', 35.0, 3.5, 1.4, 1.7, '["soy"]', 'TFDA食品營養成分資料集', 'tfda-v1'),
('tw-banana', '香蕉', '["banana"]', 110, 'g', 85.0, 1.5, 22.1, 0.1, '[]', 'TFDA食品營養成分資料集', 'tfda-v1'),
('tw-salmon', '烤鮭魚', '["鮭魚","鮭魚排","salmon"]', 120, 'g', 208.0, 20.4, 0.0, 13.4, '["fish"]', 'TFDA食品營養成分資料集', 'tfda-v1'),
('tw-dumplings', '豬肉水餃', '["水餃","高麗菜水餃","dumplings"]', 220, 'g', 215.0, 8.8, 25.0, 8.9, '["gluten","soy"]', 'TFDA食品營養成分資料集', 'tfda-v1'),
('tw-homemade-sauce', '特製淋醬（營養待查）', '["特製醬料","unknown sauce"]', 25, 'g', NULL, NULL, NULL, NULL, NULL, '未查得資料', 'missing');

-- 本機影像分類（food-101 15 類）補充品項。整合編號為食藥署資料集編號；沒有合適成品的留 NULL。
-- 炒飯：R0200101 冷凍火腿炒飯
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-fried-rice', '炒飯', '["火腿炒飯","fried rice"]', 300, 'g', 189.0, 5.0, 29.7, 5.6, NULL, 'TFDA食品營養成分資料集', 'tfda-20:R0200101');
-- 拉麵：只有生濕麵條 R2000901，不代表湯麵成品；熱量改用 USDA FNDDS 的熟食湯麵成品（含湯與配料）（美國農業部資料，公有領域）
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-ramen', '拉麵', '["ramen"]', 450, 'g', NULL, NULL, NULL, NULL, NULL, '未查得資料', 'missing');
-- 只補來源仍是 missing 的列，既有資料庫啟動時一併更新，不覆蓋已有數值。
UPDATE food_reference_items SET
    kcal_per_100g = 127.0, protein_per_100g = 7.13, carbs_per_100g = 13.95, fat_per_100g = 4.57,
    source_name = 'USDA FoodData Central：Ramen bowl, NFS', source_version = 'fdc:2709153'
WHERE code = 'tw-ramen' AND source_version = 'missing' AND kcal_per_100g IS NULL;
-- 壽司：R0300301 豆皮壽司，不代表生魚壽司
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-sushi', '壽司', '["豆皮壽司","sushi"]', 200, 'g', 194.0, 6.3, 31.7, 4.7, NULL, 'TFDA食品營養成分資料集', 'tfda-20:R0300301');
-- 味噌湯：只有味噌醬 P1200101；熱量改用 USDA FNDDS 只有「味噌湯或豆腐湯」合併品項（美國農業部資料，公有領域）
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-miso-soup', '味噌湯', '["miso soup"]', 250, 'g', NULL, NULL, NULL, NULL, NULL, '未查得資料', 'missing');
-- 只補來源仍是 missing 的列，既有資料庫啟動時一併更新，不覆蓋已有數值。
UPDATE food_reference_items SET
    kcal_per_100g = 24.0, protein_per_100g = 2.21, carbs_per_100g = 2.3, fat_per_100g = 0.85,
    source_name = 'USDA FoodData Central：Soup, miso or tofu', source_version = 'fdc:2707455'
WHERE code = 'tw-miso-soup' AND source_version = 'missing' AND kcal_per_100g IS NULL;
-- 毛豆：H1100101 毛豆仁（生）
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-edamame', '毛豆', '["毛豆仁","edamame"]', 100, 'g', 129.0, 14.6, 12.5, 3.3, NULL, 'TFDA食品營養成分資料集', 'tfda-20:H1100101');
-- 歐姆蛋：K0150201 以加油炒蛋近似
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-omelette', '歐姆蛋', '["煎蛋捲","omelette"]', 120, 'g', 215.0, 12.9, 4.6, 16.1, NULL, 'TFDA食品營養成分資料集', 'tfda-20:K0150201');
-- 牛排：I0100301 沙朗牛排（生重）
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-steak', '牛排', '["沙朗牛排","steak"]', 150, 'g', 162.0, 20.4, 1.5, 8.3, NULL, 'TFDA食品營養成分資料集', 'tfda-20:I0100301');
-- 咖哩雞：只有咖哩粉與咖哩塊；熱量改用 USDA FNDDS 咖哩雞（不含飯）（美國農業部資料，公有領域）
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-chicken-curry', '咖哩雞', '["chicken curry"]', 250, 'g', NULL, NULL, NULL, NULL, NULL, '未查得資料', 'missing');
-- 只補來源仍是 missing 的列，既有資料庫啟動時一併更新，不覆蓋已有數值。
UPDATE food_reference_items SET
    kcal_per_100g = 107.0, protein_per_100g = 6.48, carbs_per_100g = 6.54, fat_per_100g = 6.48,
    source_name = 'USDA FoodData Central：Chicken curry', source_version = 'fdc:2706437'
WHERE code = 'tw-chicken-curry' AND source_version = 'missing' AND kcal_per_100g IS NULL;
-- 漢堡：只有漢堡包與冷凍漢堡肉；熱量改用 USDA FNDDS 未指定大小的漢堡成品（美國農業部資料，公有領域）
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-hamburger', '漢堡', '["hamburger"]', 200, 'g', NULL, NULL, NULL, NULL, NULL, '未查得資料', 'missing');
-- 只補來源仍是 missing 的列，既有資料庫啟動時一併更新，不覆蓋已有數值。
UPDATE food_reference_items SET
    kcal_per_100g = 288.0, protein_per_100g = 17.51, carbs_per_100g = 20.68, fat_per_100g = 14.38,
    source_name = 'USDA FoodData Central：Hamburger, NFS', source_version = 'fdc:2706920'
WHERE code = 'tw-hamburger' AND source_version = 'missing' AND kcal_per_100g IS NULL;
-- 薯條：只有未油炸的冷凍薯條 R4100401；熱量改用 USDA FNDDS 未指定作法的薯條成品（美國農業部資料，公有領域）
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-french-fries', '薯條', '["french fries"]', 100, 'g', NULL, NULL, NULL, NULL, NULL, '未查得資料', 'missing');
-- 只補來源仍是 missing 的列，既有資料庫啟動時一併更新，不覆蓋已有數值。
UPDATE food_reference_items SET
    kcal_per_100g = 225.0, protein_per_100g = 2.5, carbs_per_100g = 23.23, fat_per_100g = 14.07,
    source_name = 'USDA FoodData Central：Potato, french fries, NFS', source_version = 'fdc:2709456'
WHERE code = 'tw-french-fries' AND source_version = 'missing' AND kcal_per_100g IS NULL;
-- 披薩：R2600101 夏威夷披薩
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-pizza', '披薩', '["比薩","pizza"]', 200, 'g', 270.0, 12.0, 35.9, 8.7, NULL, 'TFDA食品營養成分資料集', 'tfda-20:R2600101');
-- 總匯三明治：R2500101 以火腿蛋三明治近似
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-club-sandwich', '總匯三明治', '["club sandwich"]', 200, 'g', 275.0, 10.9, 28.2, 13.2, NULL, 'TFDA食品營養成分資料集', 'tfda-20:R2500101');
-- 冰淇淋：Q2200201 香草冰淇淋
INSERT OR IGNORE INTO food_reference_items (
    code, name, aliases_json, default_serving_g, default_unit,
    kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
    allergens_json, source_name, source_version
) VALUES ('tw-ice-cream', '冰淇淋', '["香草冰淇淋","ice cream"]', 100, 'g', 182.0, 2.5, 22.6, 9.1, NULL, 'TFDA食品營養成分資料集', 'tfda-20:Q2200201');
