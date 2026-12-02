# Progress and practical coaching / 进度与饮食建议

## Read the progress correctly

- **Reference / 参考量**: compare the estimated intake range with the reference, without declaring that the user is nutritionally adequate or deficient. Above 100% is not automatically better or harmful. Check a relevant upper bound separately if needed.
- **Range / 计划范围**: show the planned interval and whether the estimate is below, overlapping or above it. Do not encourage finishing unused energy as a quota. Interpret a partially logged day in context.
- **Limit / 限制参考**: show how much of the limit is estimated to be used. Never reward approaching it. If a positive known subtotal already exceeds it, that is a possible excess even with missing records; otherwise missing data cannot establish being below a limit.
- **Zero-filled accounting / 0 填充记账**: only sauces/seasonings (not cooking oil), still-unidentified foods and negligible accompaniments receive 0 accounting; recognizable foods with incomplete information use a disclosed conventional portion/composition estimate, which shows numeric totals and ratios. Add a small zero-fill label/count and retain raw unknowns. Accounting coverage is not measurement completeness, nutrient adequacy or the fraction of the day logged. Do not diagnose deficiencies or recommend supplements from a zero-filled total alone.
- Prefer weekly patterns and feasible food variety over pressure to make every nutrient exactly 100% every day. Do not diagnose micronutrient status from one meal, a photo, or a few days of logs.

Praise actions the record actually supports: noting leftovers, adding a vegetable, trying a convenient protein source, or making an estimate more accurate. Do not praise restriction, skipped meals, rapid weight loss or compensatory exercise. Avoid “cheat meal”, “bad food”, red failure badges and public ranking. Offer neutral progress displays if tracking feels stressful.

## Next-meal planning / 下一餐反推

When asked “晚饭吃什么 / what should I eat for dinner?” or “怎么补蛋白质或纤维 / how can I add protein or fiber?”, read a fresh `daily.py status` result first. Confirm `remaining_gaps_date` is the intended local day. A historical `log` response describes that meal's day, so it is not necessarily today's basis. If local time cannot be resolved, clarify the timezone; do not use the server date.

Use `remaining_gaps` for the six core nutrients, following [data-contract.md](data-contract.md):

- `to_lower` and `to_upper` are nonnegative interval differences, not mandatory amounts to eat. Prioritize a plausible gap to the lower endpoint. Being within a reference range does not require eating up to the upper endpoint. `excess_over_upper` is only a numerical comparison, not a toxicity threshold or diagnosis.
- A nutrient with no saved applicable reference is `null`. Do not replace it with 2,000 kcal, a universal macro split or zero. Offer qualitative balanced choices, or obtain an applicable authoritative reference and only the genuinely required personal inputs.
- Inspect `nutrient_data_complete`, `missing_items`, `zero_fills`, `recorded_meal_count` and `day_logging_confirmed`. A low recorded subtotal, raw missing data or zero accounting cannot establish deficiency. Never turn incomplete records into a precise mandatory catch-up meal; keep useful suggestions proportionate to hunger and ordinary meal size.
- Reuse preferences, allergies and restrictions already known from the saved profile or chat. Adapt to available ingredients, culture, budget, time and cooking equipment without repeating the onboarding questionnaire.

Give **2–3 distinct, specific combinations** with common foods and workable serving descriptions. Illustrative options to adapt, not universal prescriptions:

- **Convenience store:** one wholegrain chicken sandwich, one pot of plain yogurt and a piece of fruit; choose compatible alternatives if dairy or other ingredients are unsuitable.
- **Ordinary takeout:** one rice portion, a portion of fish or chicken and a vegetable side, with sauce served separately when feasible.
- **Simple home meal:** tofu with broccoli, plus rice or another familiar grain; adapt the protein source when soy is unsuitable.

Explain which observed gap each option may help address. Substitute locally available foods rather than assuming all users eat dairy, soy, meat or wheat. If providing grams of protein, calories or other numeric contributions, retrieve matching labels/composition data and disclose portion assumptions; do not invent precise macros for these illustrative options. A proposed meal is not a consumed intake: do not add it to the ledger or replace the current progress with a projection. Any preview must be clearly separated.

Avoid “必须凑满 100% / you must reach 100%”, compensatory restriction and suggestions to skip the next meal when a gap is zero. Sodium stays **an upper-limit reminder only**, never a supplementation target; it is not included in the core `remaining_gaps`. Sauce zero-accounting does not establish zero sodium. If estimating a later consumed meal, retain the existing visible-oil convention without counting cooking oil twice.

## Practical cooking suggestion

Use the food already shown plus the user's equipment, budget, time, culture, taste and dietary restrictions. Suggest one achievable change, with concrete steps or amounts when grounded. Consider three aims together: nutrient variety/satiety, enjoyment and feasibility.

Examples, not universal prescriptions:

- A stir-fry with uncertain oil: suggest measuring the oil once next time and adding it gradually; do not claim all added oil is eaten or that a measured reduction has a known absorbed-calorie effect.
- A grain-and-vegetable meal with little visible protein: suggest an affordable locally familiar protein option such as beans, tofu, eggs, fish or poultry after checking restrictions; avoid assuming everyone can eat soy, eggs or dairy.
- A high-sauce dish: offer sauce on the side or replacing some sauce with suitable aromatics, preserving taste. Sodium reduction cannot be quantified without the actual label/recipe.
- A user with ten minutes and a microwave: suggest a compatible simple assembly rather than requiring an oven or complicated meal prep.

Do not propose insufficient cooking to preserve nutrients or infer doneness/safety from a photo. For specific temperature/time/storage advice, consult current local food-safety guidance. Do not guarantee allergen safety from images.

## User-selected weight-based protein / 用户选择的体重蛋白质公式

If explicitly selected by the user, protein tracking can use `weight_kg × 1.2 g/kg/day`, yielding grams per day (75kg → 90g/day). Save `protein_reference_rule` with `method=weight_multiplier`, `g_per_kg=1.2`, selection date/source, and a corresponding sourced-description target in the private profile. The target's source is the user's selection, not the regional authority previously used for a population RNI. Preserve that population reference separately if useful; do not mislabel the new formula as the authority's recommendation or everyone's physiological need.

On a later weight change, reuse the saved factor and update `targets.protein_g` before generating progress or next-meal gaps. The current `profile` helper invalidates dependent references when inputs change; the host must recompute this selected formula after that update rather than restoring the old population target or leaving a stale value. Preserve its rule in the profile so invalidation does not erase the choice. Do not automatically impose this rule on other users or supersede a clinician plan; apply the scope guidance below.

## Scope when circumstances change

Ordinary food estimation can proceed without interrogating users about health. Before individual weight-loss targets or therapeutic adjustments, check relevant constraints. For minors, pregnancy/breastfeeding, underweight, a known eating disorder, or signs of harmful restriction, focus on balanced eating and appropriate professional support instead of prescribing a deficit. For kidney disease, diabetes medication or other treatment-sensitive needs, do not independently set protein, carbohydrate, potassium or fluid restrictions. Use an existing clinician plan if the user supplies it and clarify uncertainties.

Food-first suggestions are appropriate when supported. Do not prescribe iron, vitamin D or other supplements solely because a progress bar is low. Ongoing symptoms, suspected deficiency and major dietary restrictions warrant individualized professional assessment.


## Oil convention and sources

Visible added oil is counted at15g per meal under the selected convention; unseen oil is not added, sauces stay at0, and natural food fat remains. Explain this as an estimate rather than measured absorption. Under every nutrient, show the contributing foods and quantities from the calculation, without implying that a zero-excluded food contains no nutrients.
