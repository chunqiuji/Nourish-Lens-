# Data sources / 数据来源

Maintainer review: 2026-11-27. Verify the owning source again when applying changeable numerical guidance. These are source routes, not a bundled set of individual targets.

## Composition / 食物成分

1. **Personal label cache:** first run `daily.py food search <keyword>` against private `custom_foods.json`. Confirm exact product name/alias, brand and variant; search is case-insensitive and supports Chinese/English aliases. Reuse the cached composition and original serving grams for a confirmed match. Substring search discovers candidates; automatic log resolution requires an exact name/alias or `custom_food_id`, and refuses ambiguous matches. A changed label explicitly supplied now updates the cache before use; a cache hit is not proof a manufacturer has never changed its recipe.
2. Exact product's current label, photographed clearly or retrieved from the manufacturer. After one supported estimate, proactively save the original label via `food save` with `source=user_label`, record date and useful aliases. Check serving mass, drained weight and whether values are per 100 g, per serving or per 100 mL. Do not convert mL to g without supported density. A label can omit micronutrients; absence is not zero. Preserve rounding and “less than” values as uncertainty.
3. A matching authoritative national food composition database with a usable license. Name the database/version/entry and preparation. For Chinese foods, prefer an accessible authorized Chinese composition entry over an invented match. Never redistribute a proprietary food table in an open-source release.
4. [USDA FoodData Central API guide](https://fdc.nal.usda.gov/api-guide/) and [data documentation](https://fdc.nal.usda.gov/data-documentation/). FDC is a fallback across regions, not proof that a regional recipe matches a US entry. FDC data are public domain/CC0; credit USDA. This does not license other databases or user photos.

The cached raw `nutrients` preserve the label's `basis` (`per_100g` or `per_serving_g`) and unknown fields; `nutrients_per_100g` is a calculated mass-based view. Never populate a missing label field with a proxy and call it label data. For a consumed item, separately supplied sourced proxies can fill omitted fields and remain in `composition_proxies`; known cached label values override generic/FDC values. Keep the label's carbohydrate definition. Resolved item sources are explicitly `personal_label_cache` / `origin=user_label`, with cache ID and label date. Logged meals and presets retain snapshots even after the cache changes or an entry is deleted. Scripts do not recognize packaging or contact external databases automatically; the host searches this library before using the standalone FDC helper. See [state-and-meals.md](state-and-meals.md) for CLI and [data-contract.md](data-contract.md) for input forms.

`scripts/fdc.py` searches candidates and fetches one selected record. It requires `FDC_API_KEY` in the environment. A search result is not an accepted match. Inspect description, brand, preparation and serving basis before selecting the ID. The helper normalizes **full-detail `foodNutrients` per 100 g**, not `labelNutrients` per serving. It preserves missing values and prefers energy ID 2048, then 1008, then 2047 without summing alternative energy values. It does not infer weight basis or allergen suitability.

Official nutrient definitions/mapping: [FNDDS documentation](https://www.ars.usda.gov/ARSUserFiles/80400530/pdf/fndds/2019_2020_FNDDS_Doc.pdf) and [Foundation Foods documentation](https://fdc.nal.usda.gov/docs/Foundation_Foods_Documentation_Apr2024.pdf). For missing displayed nutrients, retrieve a composition entry for the recognized food or a suitable matched preparation/category proxy; disclose the substitution. Appearance alone does not verify vitamin content.

## Daily references / 每日参考

- Global context: [WHO healthy diet](https://www.who.int/news-room/fact-sheets/detail/healthy-diet). Read age/population and whether a quantity is an intake goal or a limit.
- US/Canada: [NIH ODS nutrient recommendations](https://ods.od.nih.gov/HealthInformation/nutrientrecommendations/) for DRI/RDA/AI/UL concepts and linked tables. Check current national guidance for the actual population. RDA and AI are references for usual intake; UL is an upper bound with nutrient-specific applicability, not a target.
- EU: [EFSA DRV Finder](https://multimedia.efsa.europa.eu/drvs/index.htm) and [DRV interpretation](https://www.efsa.europa.eu/en/topics/topic/dietary-reference-values). EFSA explicitly distinguishes population DRVs from personal recommendations. Check the user's national recommendations as applicable.
- Other regions: locate the current national health authority's dietary guidance and reference intakes; do not silently use US targets worldwide.
- Energy planning: [NIDDK Body Weight Planner](https://www.niddk.nih.gov/bwp) is for adults and excludes pregnancy/breastfeeding. Its scope is not an authorization to apply it to every user. The skill ships no automatic calorie-deficit prescription or weight-loss promise.

For every comparison save: nutrient, reference type (RDA/AI/population recommendation/individual plan/limit), population/region, quantity and unit, source/locator/version, and review date. If the source is unavailable or the population does not match, leave the comparison unset. Do not label an unverified user-set goal as medically validated.

## Calculation conventions / 计算约定

- Consumed nutrient = edible consumed grams / 100 × nutrient per 100 g; multiply the respective nonnegative low/high endpoints for intervals. Endpoints describe assumptions, not calibrated probabilities. Data-source variability may remain outside the interval.
- Cooked entries use cooked edible weight. Raw ingredients require a recipe with ingredient amounts, final yield and consumed share. Changes in water and discarded cooking liquid matter; generic retention/yield factors need a cited source.
- Total carbohydrate and available carbohydrate are distinct keys. Do not subtract fiber by default or add fiber twice. Use the food database's energy figure; do not overwrite it with 4/4/9 arithmetic without accounting for its definitions.
- 1 kcal = 4.184 kJ; 1 mg = 1,000 µg. Check sodium/salt definitions before conversion. The FDC normalizer converts supported mass/energy units and rejects incompatible units for tracked nutrients.
- Logging completeness and nutrient-data coverage are separate. A complete nutrient field across two logged foods says nothing about unlogged snacks or meals. A zero-mass item contributes zero even if its composition is unknown; remove unconsumed items when practical.
