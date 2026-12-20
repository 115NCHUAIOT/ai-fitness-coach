-- USDA FoodData Central SR Legacy, April 2018. Per 100 g of edible food.
-- Allergen tags describe the plain ingredients only; NULL means unreviewed.
INSERT INTO nutrition_food VALUES
 ('rice','熟糙米飯','vegan','[]',169704,123,2.74,25.58,0.97),
 ('egg','水煮蛋','vegetarian','["egg"]',173424,155,12.58,1.12,10.61),
 ('soy','熟毛豆仁','vegan','["soy"]',168411,121,11.91,8.91,5.2),
 ('banana','香蕉','vegan','[]',173944,89,1.09,22.84,0.33),
 ('chicken','烤去皮雞腿肉','omnivore','[]',172388,179,24.76,0,8.15)
ON CONFLICT(id) DO NOTHING;
INSERT INTO nutrition_recipe VALUES
 ('egg-rice','糙米飯配水煮蛋','after_run'),('soy-rice','糙米毛豆碗','after_run'),
 ('chicken-rice','雞腿糙米飯','after_run'),('chicken-soy','雞腿毛豆飯','after_run'),
 ('banana-rice','香蕉與小份糙米飯','before_run'),('banana-egg','香蕉配水煮蛋','before_run')
ON CONFLICT(id) DO NOTHING;
INSERT INTO nutrition_ingredient VALUES
 ('egg-rice','rice',180),('egg-rice','egg',100),
 ('soy-rice','rice',180),('soy-rice','soy',100),
 ('chicken-rice','rice',180),('chicken-rice','chicken',100),
 ('chicken-soy','rice',150),('chicken-soy','chicken',80),('chicken-soy','soy',60),
 ('banana-rice','banana',100),('banana-rice','rice',80),
 ('banana-egg','banana',100),('banana-egg','egg',50)
ON CONFLICT(recipe_id,food_id) DO NOTHING;
