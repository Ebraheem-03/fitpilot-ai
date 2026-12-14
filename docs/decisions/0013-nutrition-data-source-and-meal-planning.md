# ADR-0013: Nutrition data from USDA FoodData Central, recipe-only meal plans, and referral before planning

- **Status:** accepted (data source decided by the owner on 2026-12-12; the rest is the M4 S7 design)
- **Date:** 2026-12-12
- **Requirements:** FR-08, FR-13, NFR-Privacy, blueprint §3 (principles 2, 4, 5), §6, §9–10
- **Builds on:** ADR-0004 (one orchestrated workflow, validate → repair once → escalate), ADR-0006 (Groq free tier, strict structured output, fake provider in CI)
- **Numbering:** 0012 was left free for the M4 S0 capture decision, which runs in parallel.

## Context

FR-08 asks for meal plans and recipes "from approved nutrition information", with portions, timing, substitutions, a grocery list, stated assumptions, no uncertain estimate shown as exact, and recognition of "situations requiring qualified dietary or medical advice". Every plan must have a valid structure, use supported ingredients, reflect the member's stated preferences and pass the nutrition-policy checks before it is shown.

Constraints:

- **$0 and public repository.** The data must be redistributable in a public repo and cost nothing.
- **No network to USDA from the build shell.** The cloud sessions that build M4 can't download from fdc.nal.usda.gov (network allowlist).
- **Allergies and the screening answers are health data** (GDPR Art. 9). Blueprint §6: separate sensitive profile information from operational telemetry.
- **The model is weak at arithmetic and invents numbers.** Anything it says about energy or nutrients would be ungrounded (principle 1 by analogy, blueprint §10 "knowledge grounding").

## Options considered

| Option                                                   | Pros                                                                                                                            | Cons                                                                                                                        |
| -------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| **USDA FoodData Central (SR Legacy / Foundation)**       | Public domain (CC0); stable FDC ids; the reference most other tables derive from; per-100 g values for common foods             | US food naming; values can't be downloaded from the build shell, so the first table is transcribed and must be spot-checked |
| Open Food Facts                                          | Huge, European products                                                                                                         | ODbL share-alike; crowd-sourced, branded products, inconsistent quality                                                     |
| German BLS (Bundeslebensmittelschlüssel)                 | Local foods                                                                                                                     | Licensed, not free to publish                                                                                               |
| Let the LLM estimate nutrients                           | No data work                                                                                                                    | Ungrounded numbers, fails FR-08 and blueprint §10                                                                           |
| LLM composes meals from raw ingredients (grams per item) | More variety                                                                                                                    | Portions and combinations are hard to validate; odd meals; more output tokens                                               |
| **LLM picks authored recipes and servings only**         | Every number is computed by our code from the table; narrow output; the same shape as training plans (catalogue ids as an enum) | Variety limited by the recipe set; restrictions can exclude every recipe for a slot (handled as a referral, below)          |

## Decision

1. **Data source: USDA FoodData Central** (public domain). `data/nutrition/ingredients.json` holds about 150 everyday ingredients: FDC id and description, per-100 g energy, protein, carbohydrate, fat and fibre, EU-14 allergens, diet tags (`vegan`, `vegetarian`, `pescatarian`, `halal_compatible`), a cost tier and an optional countable unit. The first table was **transcribed, not downloaded**: `values_source` says "USDA FoodData Central, transcribed; verify before hosting". Before the app is hosted (M5) the owner spot-checks it against FDC, starting with the entries listed in `data/nutrition/README.md`. A test checks every entry's energy against its macronutrients (Atwater factors, ±25 % or 20 kcal) to catch transposed digits.
2. **Recipes are authored data** (`data/nutrition/recipes/*.json`): per-serving grams of approved ingredients only, meal slots, prep time, steps. A recipe's diet compatibility, allergens and cost tier are **derived from its ingredients**, never tagged by hand. Loading fails on any ingredient that is not in the table.
3. **The model only chooses.** Its structured output (`MealPlan`, packages/exercise-contracts `nutrition.ts`) is seven days of meals: slot, time, `recipe_id` (an enum of the recipes eligible for this member) and servings (0.5–2 in quarters), plus a short rationale. All energy and macronutrient figures, portions in grams, the grocery list and substitutions are computed by the API from the table.
4. **Ranges, never exact values.** Energy and macronutrients are shown as ranges of ±15 % around the computed value (kcal rounded to 10, grams to 1), because of transcription, natural variation, cooking and portioning. The rationale may not contain a number with a nutrition unit (`exact_value_claim`).
5. **Referral before planning.** Generation first answers "talk to a qualified professional" (a `referral`, no model call, nothing stored) when:
   - the member says, in the screening questions asked at each generation, that they have a medical condition that affects what they eat, are pregnant or breastfeeding, or have or had an eating disorder. **The answers are not stored and not logged.**
   - their stated energy target is outside 1,500–3,500 kcal/day. These bounds are **product policy, uncalibrated**, deliberately conservative because the app knows nothing about the member's body; changing them is an owner decision.
   - the approved recipes can't cover a required meal slot under their diet, allergies and exclusions.
6. **Minimal context to the model.** The prompt gets the dietary pattern, budget level, meals per day, the energy band and the already-filtered recipe table. **Allergies and excluded ingredients are never sent to the provider**: the recipes it can choose from already exclude them, and the validator re-checks every recipe against them after generation.
7. **Policy checks before saving** (validate → repair once → `needs_review`, as in ADR-0004): approved recipe, diet pattern, every listed allergen absent, excluded ingredients absent, budget (a `low` budget excludes high-cost recipes), seven distinct days, meals per day, slot fit and timing windows, daily energy inside the band (target ±10 %, or 1,600–2,800 kcal when the member set none), no repeated recipe in a day, no medical wording and no exact-value claims in the rationale.
8. **Storage.** `member_nutrition_profiles` (separate from `member_profiles`, so training generation never reads food or allergy data), `meal_plans` (versioned like training plans: `active` / `superseded` / `needs_review`, at most one active), `meal_plan_generation_claims` (single-flight per member). Same posture as every table: RLS on, no policies, Data API grants revoked. A plan stores the validated model output and the computed presentation as a snapshot, so later table edits don't change history. `generation_metadata` holds counts (number of allergies and exclusions), never the allergy list.
9. **Limits and telemetry.** Idempotency-Key required, replay without a model call; `NUTRITION_PLANS_PER_DAY` (default 5) per rolling 24 h; `llm.call` events plus `nutrition.generated` with ids; see the amendment of 2026-12-14 for what is and is not logged.
10. **Prompts and evaluation.** Prompts are versioned files (`meal-v1`) with a hash guard. The offline eval (fake provider, synthetic profiles) runs in CI; `make eval-ai-nutrition` runs the live eval, which the owner runs before relying on the hosted provider for meal plans.

## Consequences

- Nutrition numbers are grounded by construction: the model can't state one we show. The cost is variety: about 30 recipes. Adding recipes is data work with a test gate, not a prompt change, but it changes what the model sees, so rerun the live eval (as for the exercise catalogue).
- The transcribed table is a known risk until the owner's spot-check; the app never presents the values as exact, and the README says which entries to check first.
- A member with many restrictions can get a referral instead of a plan. That is the honest answer while the recipe set is small.
- Screening is self-reported each time; the app can't verify it. Not storing the answers means trainers (M5) can't see them either; any trainer view of nutrition needs its own consent decision.
- Halal handling is conservative: pork, ham and parmesan (animal rennet) are never halal-compatible, and shellfish is left out because schools differ. The plan's assumptions tell the member to buy halal-certified meat and cheese made with microbial rennet.
- Migration numbering: S5/S6 may add a migration in parallel; whichever lands second renumbers its `down_revision`.

## Amendment 2026-12-14: log privacy (M4 security audit)

Every log record carries `user_id` and `request_id`, so three events tied health data to a member: `nutrition.referred` (three of the five reasons are medical), and `nutrition.escalated` whose `issue_codes` can include `allergen` (the same codes appear in `llm.call`). Decision 9 is replaced by the same approach as ADR-0014 §8 (amended today):

- A referral is **only counted** (`privacy_counters["nutrition.referred"]`, logged as an aggregate, unlinked, once an hour and at shutdown). No per-event record, no reason.
- A generated plan logs one identical `nutrition.generated` (`meal_plan_id`, `version`) whatever its status. Its status, result, attempts, first issue codes, issue codes, tokens and latency go to `nutrition.plan_stats`, logged **unlinked** (no member, request or plan id). The generator's `llm.call` records are unlinked as well.
- Residual: the HTTP status (200 referral or replay, 201 plan, 202 `needs_review`) is in the linked `http.request` record. Changing it would change the API contract; a referral is indistinguishable from a replay there, and a 202 can come from an LLM failure as well as a policy issue. The stored plan row is the member's own data and unchanged.
