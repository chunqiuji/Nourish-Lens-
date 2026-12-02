# Local data and CLI / 本地数据与命令

Python 3.10+; standard library only. Run commands from the skill folder. For the default persistent workflow, first read [state-and-meals.md](state-and-meals.md) and use `daily.py`. This file documents the calculation format and lower-level compatibility CLI. The AI host prepares JSON after reading the image and retrieving/confirming composition data. The scripts do not infer photos, portion size, recipe yield or personal targets.

## Meal input

See [examples/meal.demo.json](../examples/meal.demo.json) for a runnable **synthetic** record.

Required meal fields:

| Field | Meaning |
| --- | --- |
| `meal_id` | Stable ID for the eating event; reuse for corrections. |
| `date` | User-local meal day, `YYYY-MM-DD`; not server “today”. |
| `eaten_at` | Local ISO timestamp with explicit UTC offset; local date must equal `date`. If exact time is unknown, clarify or use an explicitly agreed approximate meal time. |
| `evidence_ids` | Nonempty list of attachment IDs, hashes or text-log IDs tied to this consumed serving; same meal may have multiple images. |
| `assumptions` | List of plain-language assumptions/unknowns; can be empty for fully specified data. |
| `items` | Nonempty list of foods, edible portions only. |
| `demo` | Optional boolean; true marks synthetic output visibly. |

`daily.py log` can fill missing date/time for a current upload using current user-local host context; date-only historical events use `time_precision=date_only`, `eaten_at=null`. Optional `meal_type`, `is_main_meal`, `small_portion` are documented in [state-and-meals.md](state-and-meals.md). Older schema-version-1 ledgers remain readable; absent meal labels are shown as pending instead of being guessed retroactively.

For current input, only sauces/seasonings (not cooking oil), food unidentified after asking, and negligible accompaniments qualify for 0 accounting. Record these in `excluded_items` (name/reason/clarification), or mark an input item `zero_accounting_reason` as `condiment`, `unidentified` or `negligible`, optionally with `zero_accounting_note`. The preparation helper removes its numeric fields and keeps a qualitative exclusion. A normal fruit, grain, protein food or snack must not become zero because exact weight or part of its composition is missing.

The host supplies a conventional estimate for ordinary foods: `amount_g` plus a nonempty `estimate_basis` describing the standard serving, supported visual estimate or assumed preparation. `quantity_reliable=false` means unmeasured and is allowed with an explicit estimate basis; without a portion/basis it raises an actionable error instead of silently excluding the food. The scripts calculate supplied estimates and do not recognize food or invent servings. Fill the six displayed nutrient fields from a suitable source or disclosed matching proxy before logging. Retain additional source/proxy metadata with the item when useful.

Legacy `unquantified_items`, raw nulls and older exclusions remain readable; their zero-fill summary is retained for compatibility, not permission to zero ordinary foods in new analysis. Corrections replace the same meal ID. An all-excluded event is valid only when its foods qualify for zero accounting.

Required item fields:

- `name`: food and preparation.
- `amount_g`: nonnegative number or `{"low": 100, "high": 150}` in **edible consumed grams**. For a shared dish, apply the consumed share before calculating; a second photo is not a second portion.
- Estimated quantities require an honest basis: use the reported count/share and a conventional serving, then state that it is estimated rather than measured. For example, one eaten kiwi can use a database's one-fruit edible mass without requiring the user to weigh it. Preserve `estimate_basis` with the item. Do not manufacture a claim of measurement or an accuracy percentage.
- `weight_basis`: `raw`, `cooked` or `as_sold`.
- `source`: object with `label`, `locator` (URL, record/version ID or label attachment locator), `accessed_date` (`YYYY-MM-DD`) and matching `weight_basis`. Optional provenance fields such as record ID may be retained.
- `nutrients_per_100g`: numbers, intervals or `null`. Omitted keys are also unknown. Only the keys below are accepted; invalid numbers, reversed intervals, negative values, unknown units/keys, and mismatched bases are rejected. No automatic density, cooking-yield or retention conversion occurs.

Canonical keys: `energy_kcal`, `protein_g`, `carbs_total_g`, `carbs_available_g`, `fat_g`, `fiber_g`, `sodium_mg`, `potassium_mg`, `calcium_mg`, `iron_mg`, `zinc_mg`, `vitamin_c_mg`, `vitamin_d_ug`, `vitamin_b12_ug`.

Never add USDA total and EU available carbohydrate together. Enter only source-supported values. Use interval values for rounded bounds when appropriate; do not replace an unbounded unknown with a manufactured numeric range. Do not use a recipe's total nutrients as if they were per 100 g.

## Personal food labels / 私有标签格式

`daily.py food save <json>` (or `--json <path>`) accepts one food object. Example below is **synthetic**, not a real product label:

```json
{
  "name": "Example oat drink",
  "brand": "Demo brand",
  "aliases": ["示例燕麦饮", "example oat milk"],
  "basis": "per_serving_g",
  "per_serving_g": 250,
  "nutrients": {
    "energy_kcal": 150,
    "protein_g": 5,
    "carbs_total_g": 20,
    "fat_g": 5,
    "fiber_g": 2,
    "vitamin_c_mg": null
  },
  "source": "user_label",
  "recorded_date": "2026-12-02"
}
```

`basis=per_100g` leaves label values unchanged. `basis=per_serving_g` requires a positive `per_serving_g` mass; calculated per-100g values multiply original scalar/interval values by `100 / per_serving_g`. Omitted basis infers per-serving when a serving mass is supplied, otherwise per-100g. A per-100g label may explicitly retain a pack mass for later serving-count reuse. Values use the canonical nutrient units; enter supported total or available carbohydrate without silently converting definitions. All six core fields are retained, missing ones as `null`; additional supported nutrients are optional. At least one supported numeric label value is required. Never infer a printed zero from an omitted vitamin field, or store matched proxy values as if printed on the label.

Save generates `id` and calculated `nutrients_per_100g`, preserving original `nutrients`, serving mass, source and record date in private `custom_foods.json`. List/search return these fields. `--replace` updates an existing matching name+brand (or JSON `id`) while preserving its ID. Records are not meal logs. CLI flags and private-path guarantees are documented in [state-and-meals.md](state-and-meals.md).

A consumed meal item can use `{"name":"Example oat drink","custom_food_id":"FOOD_ID","amount_g":250}`; or, with a known cached serving mass, `{"custom_food_id":"FOOD_ID","serving_count":1}`. Use amount or count, not both. `food_query` requests an exact cached name/alias and fails if absent; `food search` can discover partial-name candidates first. Optional `brand` disambiguates exact-name lookup. `daily.py log` resolves cache data before classification/calculation, marks `source.kind=personal_label_cache`, `source.origin=user_label`, `custom_food_id`, `label_recorded_date` and `custom_food_snapshot=true`. Cached packaging data are `as_sold`; they do not substitute for raw/cooked composition.

Known label values take precedence over supplied generic/FDC fields. Independently sourced values for truly omitted fields can remain in the consumed item's `nutrients_per_100g`, with their original source retained in `composition_proxies`; they are not written back as label data. A generic carbohydrate series cannot displace the label's other carbohydrate definition. Without a supported proxy, the field remains unknown with the existing traceable accounting policy. Saved snapshots are not rehydrated from a subsequently edited/deleted cache. Standalone `nutrition.py` calculations accept already-resolved meal items; personal-cache resolution uses `daily.py` and does not contact external services.

Repeats, presets and corrections preserve previously recorded generic composition too, even if a matching label is cached later. Intentionally binding an existing item to a reviewed cache entry requires an explicit `custom_food_id` or `food_query` in the replacement item and removal of the previous generated `custom_food_snapshot` marker, rather than silently upgrading all historical portions.

## Shared dishes / 聚餐分摊

For table dishes/hotpot, the host estimates whole-dish edible weights from supported visual/conventional portions. The user can provide people/share rather than grams for every dish. Meal-level JSON accepts **either** `servings` (positive integer, equal `1/N` share) **or** `my_share` (finite `0 < share <= 1`). Without either, the meal multiplier is 1. Individual item `share_ratio` uses the same range and **overrides** the meal share. Example excerpt:

```json
{
  "servings": 4,
  "cooking_oil_visible": true,
  "items": [
    {"name": "Dish A", "amount_g": 400},
    {"name": "Dish B", "amount_g": 400, "share_ratio": 0.5}
  ]
}
```

Fill normal meal/item source/composition fields as above. Here personal dish weights become 100g and 200g, **not** 100g and 50g. Do not pre-divide `amount_g` and also pass share flags. Amount intervals are scaled endpoint-wise; composition per 100g is unchanged. Once normalized, `amount_g` represents personal consumed grams, with `sharing.original_amount_g`, `sharing.share_ratio`, `sharing.source` and an appended `estimate_basis` note tracing the original dish and allocation. Structured summaries also expose `portion_shares` with original/personal amounts and ratios. Excluded sauces/unidentified/negligible foods retain the existing zero-accounting policy.

**Oil protection:** apply dish shares first, then add exactly one tagged 15g personal cooking-oil proxy if `cooking_oil_visible=true`. Tagged oil never receives the dish share or another division by people; false adds no oil. Use oil-free base dish composition to avoid counting oil twice, and retain natural food fat. Multiple dishes/images do not multiply this allowance. Later `scale` for actual whole-meal leftovers still scales personal dish amounts **and recorded oil**, preserving that scaled oil during subsequent normalization.

Saved `sharing` provenance makes normalization idempotent. Reclassification, `--replace`, repeats and presets retain personal portions and original allocation without dividing again. To change allocation itself, prepare a reviewed input from original dish weights (remove the prior generated `sharing` snapshot); changing a share on already-apportioned input is rejected. To correct only consumed leftovers, use `scale` or single-item `log --replace` as documented, preserving allocation provenance and other foods.

```bash
python scripts/daily.py log /private/shared-meal.json --servings 4
python scripts/daily.py log /private/shared-meal.json --my-share 0.25
python scripts/nutrition.py analyze /private/shared-meal.json --servings 4 --format json
python scripts/nutrition.py record /private/shared-meal.json --store /private/demo-ledger.json --my-share 0.25
```

CLI meal-share flags are mutually exclusive and replace a meal-level JSON share when explicitly supplied; item overrides still take precedence. Invalid shares/people fail before ledger mutation. Previews remain unsaved. The compatibility `record` example is for an explicitly selected ledger; ordinary daily tracking uses `daily.py log` to refresh cumulative reports.

## Compare references

An optional separate JSON object maps nutrient keys to objects:

```json
{
  "fiber_g": {
    "kind": "reference",
    "value": 25,
    "source": "WHO Healthy diet, https://www.who.int/news-room/fact-sheets/detail/healthy-diet",
    "population": "General adult population; contextual reference, not individualized",
    "reference_type": "Population dietary recommendation",
    "review_date": "2026-11-27"
  }
}
```

This is an example of reference metadata, not a complete target profile. The number above is supported by the linked WHO source at maintainer review; verify current applicability before use. Personalized energy and protein are deliberately unset.

- `reference`: positive scalar; progress compares the intake interval to a reference. No automatic deficiency/adequacy decision.
- `range`: positive interval such as `{"low": ..., "high": ...}` from an established individual plan; progress states below/overlapping/above.
- `limit`: positive scalar; output says “limit used”, not attainment. Sodium is accepted only in this mode. The display uses `< value`; use it for strict less-than comparisons. A clinician plan requiring inclusive bounds needs an explicitly described interpretation outside this simple display.

`source`, `population`, `reference_type`, and `review_date` are required for every reference. The nutrient key supplies the unit. Scripts validate structure/arithmetic, not whether a plan is clinically suitable or a source is authentic; the host must check those.

## Remaining gaps / 当日剩余缺口

`daily.py status` and `daily.py log` return a top-level `remaining_gaps` object and `remaining_gaps_date`. The object has exactly six keys: `energy_kcal`, `protein_g`, one carbohydrate series, `fat_g`, `fiber_g`, and `vitamin_c_mg`. Carbohydrate selection matches the dashboard: prefer total when it has known items; otherwise use available when it has known items or is the only configured carbohydrate reference. Never transfer a reference between the two definitions. Sodium is outside these six keys and remains limit-only in separate queries.

Each key is **`null` when its matching saved reference is absent**. If the current local day cannot be resolved, `status` returns all six entries as `null` and `remaining_gaps_date=null`; an unknown day is not a zero-intake day. No default energy target, macro ratio or division is used. Zero/negative reference values remain invalid inputs rather than being substituted silently. Scripts validate reference structure; the host must verify authority and applicability as described above.

For a configured reference, let estimated accounting intake be `[L, H]` and reference endpoints be `[A, B]` (a scalar has `A=B`):

- `to_lower = [max(0, A-H), max(0, A-L)]`
- `to_upper = [max(0, B-H), max(0, B-L)]`
- `excess_over_upper = [max(0, L-B), max(0, H-B)]`

Every interval is encoded as `{"low": ..., "high": ...}`. Thus protein intake 40–50g against a 65–80g reference produces this excerpt:

```json
{
  "protein_g": {
    "unit": "g",
    "reference_kind": "range",
    "reference": {"low": 65, "high": 80},
    "intake": {"low": 40, "high": 50},
    "to_lower": {"low": 15, "high": 25},
    "to_upper": {"low": 30, "high": 40},
    "remaining_allowance": null,
    "excess_over_upper": {"low": 0, "high": 0},
    "status": "below_reference"
  }
}
```

For `reference` or `range`, `status` is `below_reference` when `H<A`, `above_reference` when `L>B`, `within_reference` when the entire intake interval lies in `[A,B]`, otherwise `overlaps_reference`. Differences never go negative when intake exceeds the reference; excess remains separately visible. A positive `to_upper` within a range is **not an instruction to eat more**. Exceeding a reference value does not mean exceeding a clinical tolerable upper intake level.

For a core nutrient explicitly configured as `limit`, `to_lower` and `to_upper` are `null`; only `remaining_allowance` uses the upper-distance formula. Status is `at_or_above_limit` when `L>=B`, `below_limit` when `H<B`, otherwise `may_reach_limit`. An allowance is not a replenishment goal. Sodium references continue to be accepted only as limits and are never part of next-meal gap filling.

Each non-null entry also includes `basis="accounting_total"`, `raw_component_complete`, `nutrient_data_complete`, `missing_items`, `zero_filled_count`, `zero_fills`, `recorded_meal_count`, `day_logging_confirmed`, `source`, `reference_type` and `interpretation`. `raw_component_complete` mirrors the underlying summary's `complete`; `nutrient_data_complete` additionally requires no zero fills. Neither means the full day has been logged. An empty known day has zero accounting intake and full reference distances, with meal count 0 and unconfirmed day logging. Missing/zero-filled data remain traceable and must not be interpreted as nutrient deficiency.

`status` recomputes against today's local ledger and currently saved targets; `log` returns gaps for the logged event's date, also nested in `daily_summary`. `remaining_gaps_date` makes this scope explicit, especially for historical logging. Scaling, replacing or deleting a meal rebuilds its day summary; a later `status` therefore reflects the correction. These are derived outputs, not fixed values stored in meals or presets. See [coaching.md](coaching.md) for turning them into 2–3 flexible next-meal choices without pressure to fill a bar.

## Commands

```bash
# One meal: no file written / 单餐分析，不写入日志
python scripts/nutrition.py analyze examples/meal.demo.json --lang zh
python scripts/nutrition.py analyze examples/meal.demo.json --lang en --format json

# Explicit local record / 明确要求后保存本地日志
python scripts/nutrition.py record examples/meal.demo.json --store data/demo.local.json

# Correction reuses meal_id / 更正时沿用原 meal_id
python scripts/nutrition.py record examples/meal.demo.json --store data/demo.local.json --replace

# User-local day, default recorded-so-far / 用户当地日期，默认记录尚未结束
python scripts/nutrition.py report --store data/demo.local.json --date 2026-11-27 --lang zh
# Add --targets /path/to/references.json only after establishing applicable references.
# Add --day-complete only when the user confirms all food/drinks are logged.
```

`record` rejects an existing meal ID without `--replace`, rejects replacing an absent meal, and rejects evidence IDs assigned to other meals. Distinct images of the same event still need the host to reuse one meal ID; the engine does not do perceptual deduplication. Local writers cooperate through an exclusive `.lock` file and atomic replacement. If a crash leaves a lock, inspect the writer before removing that specific lock; do not blindly retry or delete logs. This is a single-user local ledger, not a multiuser database. Replacement updates the current record; there is no immutable revision history.

Raw summary fields `known_subtotal`, `known_items`, `total_items`, `missing_items`, `complete` retain measured/estimated-data provenance. Each nutrient additionally has `accounting_total` (known sum plus zero fills), `accounting_complete=true`, `accounting_item_count`, `zero_filled_count` and `zero_fills` (item names with explicit value 0). Reports use the accounting fields, so no intake field is blank and available references produce progress. Raw food JSON is not overwritten. `day_complete` remains about logging, not nutrient adequacy. Corrections replace the original event and recompute fills.

## Optional FDC lookup

Set `FDC_API_KEY` using your host's environment/secret settings. Do not paste actual keys into version-controlled files, a public chat or shell arguments. A restricted `DEMO_KEY` exists in USDA documentation; this skill does not send a request with it automatically.

```bash
python scripts/fdc.py search "lentils cooked boiled without salt"
python scripts/fdc.py food SELECTED_NUMERIC_FDC_ID
python scripts/fdc.py normalize /path/to/saved-full-detail-food.json
```

Replace `SELECTED_NUMERIC_FDC_ID` with an inspected search candidate ID. Search does not log anything. Fetch returns composition, source and a next-step message; fill in consumed grams and verify/set **both** weight bases before using it as a meal item. Do not pass the full helper envelope as a meal. Search is capped at five candidates; refine the query if needed. There are no background requests/retries, persistent caches, photo uploads or analytics.

For saved offline records, verify and preserve the original retrieval date; the normalizer's UTC date is only the date of normalization. The helper does not certify that the record is genuine. Real records/keys/photos belong outside the released package.


### Visible cooking oil and food contributions / 用油与食物贡献

For each new meal, the host sets `cooking_oil_visible` to true/false from visible evidence. True adds a single **15g oil allowance per event**; false adds none. This is a user-selected estimate, not a measurement or proof of oil absence. Base ingredient composition must exclude separately added oil; natural food fat is retained. Multiple dishes/photos of one meal do not multiply the allowance. The helper tags the item `item_role=cooking_oil` and is idempotent on replacement; do not put that oil in condiment exclusions. Sauces remain 0. Older entries without the flag are unchanged until deliberately reviewed.

Every nutrient row includes `food_contributions`: positive contributions grouped by `contribution_group` (optional nonempty string, otherwise food name), with low/high amounts in that row's unit. Repeated foods are merged and sorted by contribution; sums equal the nutrient total. HTML and Markdown show this summary immediately under the row. The host can use short food group names such as rice, fish, shrimp and cooking oil while retaining detailed composition names/proxies in the ledger.

Example meal observation: `{"cooking_oil_visible": true}`. The helper supplies the single tagged oil item; do not add a second untagged oil item. For grouping, an included rice item can set `"contribution_group": "Rice"`.
