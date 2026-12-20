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
