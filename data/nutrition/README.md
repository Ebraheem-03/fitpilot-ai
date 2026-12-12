# Approved nutrition data (FR-08, ADR-0013)

The only food data the meal planner may use. The model chooses recipes and servings from here; every number a member sees is computed by the API from `ingredients.json` and shown as a range.

```
ingredients.json        # ~150 everyday ingredients, per 100 g, with FDC ids
recipes/<recipe_id>.json # authored recipes: per-serving grams of approved ingredients only
```

Schemas: `IngredientTable` and `Recipe` in `packages/exercise-contracts/src/nutrition.ts`, mirrored in `services/api/app/schemas/nutrition.py`. Both test suites load these files; a malformed entry or a recipe using an ingredient that is not in the table fails CI.

## Source and status

- **Source:** USDA FoodData Central (public domain, CC0). Mostly SR Legacy entries; `fdc_description` is the FDC description the values were taken from, so an entry can be found by search even if its id is wrong.
- **Status: transcribed, not downloaded** (`values_source`: "USDA FoodData Central, transcribed; verify before hosting"). The build shell can't reach fdc.nal.usda.gov, so the values and ids were entered from knowledge of the FDC data. A test checks each entry's energy against 4/4/2/9 kcal per gram of protein, available carbohydrate, fibre and fat (±25 % or 20 kcal) to catch slips, but it can't prove a value matches FDC.
- **Before hosting (M5):** open `https://fdc.nal.usda.gov/food-details/<fdc_id>/nutrients` for the entries below, check energy, protein, carbohydrate, fat and fibre per 100 g, fix any that differ, bump `table_version`, and change `values_source` to say they were verified and when.

### Check first

These have the largest effect on plan totals (energy-dense, or in many recipes), or an id I am least sure of:

| id                                                                  | why                                                                             |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| `olive_oil`, `rapeseed_oil`, `butter`, `peanut_butter`              | energy-dense and in many recipes                                                |
| `rolled_oats`, `brown_rice_cooked`, `white_rice_cooked`             | staples; cooked vs dry entries are easy to mix up                               |
| `pasta_cooked`, `whole_wheat_pasta_cooked`                          | cooked pasta values vary between FDC entries; id 168910 is uncertain            |
| `chicken_breast`, `chicken_thigh`, `turkey_mince`                   | raw "meat only" entries; ids 172385 and 171506 are uncertain                    |
| `beef_mince_lean`, `beef_sirloin`, `lamb_leg`                       | cut and trim level change the values a lot; ids uncertain                       |
| `salmon`, `mackerel`, `trout`                                       | farmed vs wild differ; ids 175119 and 175154 are uncertain                      |
| `soy_drink`, `almond_drink`                                         | FDC coverage of plant drinks is mostly branded; ids 175215 and 174832 uncertain |
| `cottage_cheese`, `mozzarella`, `ricotta`, `greek_yogurt_nonfat`    | ids recalled with low confidence                                                |
| `rye_crispbread`, `rice_cakes`, `whole_wheat_pita`, `corn_tortilla` | ids recalled with low confidence                                                |
| `coconut_milk`, `dark_chocolate`, `hummus`, `tahini`                | energy-dense; values differ between products                                    |

`onion` is used for both white and red onion (one FDC entry). Allergens follow the EU's 14 (Regulation 1169/2011, Annex II); oats are marked `gluten` as the EU lists them. Cheese is tagged vegetarian and halal-compatible on the assumption, stated in every plan, that it is made with microbial rennet; parmesan (animal rennet by definition) is not. Shellfish is not tagged halal-compatible (schools differ).

## Recipes

Per one serving: `ingredients` lists grams of approved ingredients (raw weight for meat, fish and vegetables; cooked weight where the ingredient says cooked). A recipe's allergens, diet compatibility and cost tier are derived from its ingredients by the API, never tagged by hand. Adding or editing a recipe changes what the model sees, so rerun `make eval-ai-nutrition` afterwards.
