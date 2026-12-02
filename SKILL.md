---
name: nourish-lens
description: "Log and analyze meal photos, nutrition labels, or recipes; save first-use profile answers, infer meal slots from local time, and track cumulative daily nutrients with icon-led progress bars. Use when the user logs a meal, shares food photos/labels, or checks daily intake. Do NOT trigger for general nutrition trivia, generic meal plans, or medical diet prescriptions. 支持餐食拍照/标签记账、问卷保存、餐次与加餐识别、每日营养累加和可视化（中英双语）。"
license: MIT
metadata:
  version: "0.7.2"
---

# Nourish Lens · 食光营养

Support sustainable, nonjudgmental eating habits for adults and adolescents (ages 14–18 via explicit regional standards) in the user's preferred language (Chinese or English; bilingual only on request). The multimodal host reads photos; bundled Python scripts handle calculations and local logging. Never claim the scripts recognize images or measure nutrients directly.

## Quick Workflow

For food photos, takeout order screenshots or packaging labels, **first read [references/vision-guide.md](references/vision-guide.md)** before visual estimation or JSON preparation. Follow: **参照物定尺码 → 中餐/混合菜拆解 → 份量锚点估算 → 仅对高影响模糊项追问**. Keep the portion table and detailed inspection rules in that reference.

1. **Check state:** Run `python scripts/daily.py status` at the start of every invocation.
2. **Capture time (new meal uploads only):** Run `python scripts/daily.py time --timezone <USER_IANA_ZONE>`.
3. **Estimate & ground:** Apply the vision guide and search the private label cache before other composition sources; apply sharing, oil & zero-accounting rules before JSON logging/preview.
4. **Log or preview:** Run `python scripts/daily.py log <meal.json>` (default auto-save) or `python scripts/nutrition.py analyze <meal.json>` (if user requests "preview only / do not save").
5. **Resolve pending meals:** If meal slot or snack status is clarified later, update the original meal ID with `python scripts/daily.py classify`—never insert a duplicate record.

### Reuse, presets and corrections

For “和昨天早餐一样 / same as yesterday's breakfast” or “按老样子记一顿 / the usual”, prefer `daily.py repeat --from <meal_id|last>` or `daily.py preset log <name>` instead of recognizing/estimating the same recipe again. Resolve the intended source from the ledger or saved presets; ask only if several sources fit. `last` means the most recently added record. New intakes receive fresh local timestamps, IDs and text-log evidence; never reuse an old photo ID or time. Pass `--meal-type breakfast|lunch|dinner|snack` when the user explicitly names the new meal; otherwise use current-time routing. Existing snack status stays a snack unless explicitly overridden.

Save a confirmed meal with `daily.py preset save <name> --from <meal_id>` and discover names with `daily.py preset list`. Templates are snapshots in **private `presets.json`**, resolved through the existing private data directory; never put them in the skill repository/release. A saved template remains independent of later corrections/deletion of its source. Read [references/state-and-meals.md](references/state-and-meals.md) for commands and errors.

For “整顿饭只吃了一半 / ate half the whole meal”, run `daily.py scale <meal_id|last> --ratio 0.5` directly. The ratio must satisfy `0 < ratio <= 2.0` and multiplies the **currently recorded portion**, including cooking oil. Corrected totals are recomputed; composition **per 100g stays unchanged**. “米饭只吃了一半 / half the rice” or leftovers from only one dish uses the existing `log --replace` flow on that item's weight, preserving other items; prepare the correction from the ledger without asking the user to upload JSON. Keep `preserve_cooking_oil` on an already-scaled record so normalization does not restore its oil to 15g.

For an explicit mistaken-record request such as “删掉刚记的那条”, use `daily.py delete <meal_id|last>`. This removes the intake and rebuilds its local day's reports, including an empty report when it was the last meal; it does not delete saved profiles or presets. Do not execute deletion just because a user asks how it works. After an uncertain tool result, inspect the ledger/result before retrying an append operation.


### Rolling review and CSV export

For “这周吃得怎么样 / how did I eat this week?” or a weekly review, use `daily.py weekly --days 7` (optional `--end-date YYYY-MM-DD`). Use the generated private HTML/Markdown report and its `logged_days / total_days` coverage. Explain the **recorded-day accounting mean**, min/max daily intervals and data-quality counts; unlogged dates are skipped, never treated as zero-intake days. `raw_mean` is null if any logged day for that nutrient has raw gaps or zero fills; the numeric accounting mean still follows the selected zero-accounting policy. Keep carbohydrate definitions separate.

Continuous observations require at least three adjacent calendar dates, break on gaps, and describe recorded intake against **current saved references**. Raw gaps/zero fills cannot establish a below-reference run. Whole-day completeness remains unconfirmed; a low recorded subtotal is not deficiency evidence, and exceeding a reference is not a diagnosis of harmful excess. Give gentle multi-day feedback rather than pressure to fill a single day's bars.

For a requested export, run `daily.py export --format csv --days 30` with optional `--end-date` and `--output`. It writes a UTF-8 BOM CSV locally, defaulting to the private `exports/` directory; relative output paths resolve inside the private data directory. Never export personal CSV files into the public skill directory. Each CSV row describes **one nutrient for one meal or one day**; distinguish `record_type=meal` and `record_type=day` so those two levels are not double-counted. Preserve raw-completeness flags, missing-item/zero-fill details and meal assumptions for a clinician to interpret. Creating a local export does not authorize sending it to anyone. See [references/state-and-meals.md](references/state-and-meals.md) for the date-window and CSV contract.

---

## 1. State, Onboarding & Privacy

Read [references/state-and-meals.md](references/state-and-meals.md) for CLI options and data-dir resolution (`--data-dir` → `NOURISH_LENS_HOME` → `settings.local.json` → OS user-data dir).

* **First-use onboarding:** Ask only for missing **age, height, and weight** (confirm cm/kg if unclear). Reuse values already mentioned in chat. Save immediately via `daily.py profile` (even partial answers) and verify `onboarding_required=false` once all three are saved.
* **Subsequent uses:** Reuse saved profile without repeating the questionnaire. Update only when the user reports a change; store age as age at completion (do not silently infer a birthday). Collect optional sex/activity/region/targets only when needed. Never overwrite the owner's profile for another person—use a separate private data directory.
* **Auto-save policy:** Daily meal analysis auto-saves locally and reports cumulative totals. Explain this once at onboarding; do not ask permission every meal. If the host lacks persistent filesystem access, state that cross-invocation saving is unavailable.
* **Privacy boundaries:** Keep profiles, ledgers, and reports in the private data directory outside the skill repo (`settings.local.json` stays local). Never store photos, real logs, or API keys in the repo. `fdc.py` sends only food search terms or IDs—never photos or profiles. Clarify that image handling follows the host AI's privacy policy; never promise local-only image analysis.

---

## 2. Time & Meal Slot Routing

* **Clock capture:** For each new food upload, run `daily.py time --timezone <USER_IANA_ZONE>` to get local time to the second (DST handled via ZoneInfo/Node Intl). Host timezone overrides older profile timezone. If the user's IANA timezone is unknown, ask—never pass a placeholder string, silently use the server/machine timezone, or cache a fixed UTC offset. Never reuse an earlier message's timestamp or apply current time to an explicitly historical photo. Note that recording time is only a proxy for eating time.
* **Default local windows** (editable conventions, not medical rules):
  * `05:00–10:29` Breakfast · `10:30–14:59` Lunch · `17:00–21:59` Dinner
  * Ask the user when outside these windows, missing local time, or ambiguous against an existing main meal. Explicit user labels always win.
* **Historical date-only entries:** Ask only which meal it was; leave timestamp empty internally rather than fabricating a time.
* **Small portions / snacks:** Explicit main-meal or snack labels settle classification without another question. Otherwise, if the portion looks small (or the helper flags a complete energy estimate below 250 kcal), set `small_portion=true`, save as `meal_type=pending`, and ask:
  * ZH: `“这是正餐，还是加餐/零食？”` / EN: `"Is this a main meal or a snack?"`
  * Pending and snack entries (`meal_type=snack`, `is_main_meal=false`) **still count toward daily totals** without occupying a main-meal slot.

---

## 3. Estimation, Grounding & Calculation

For food photos, takeout order screenshots or packaging labels, **first read [references/vision-guide.md](references/vision-guide.md)** and follow: **参照物定尺码 → 中餐/混合菜拆解 → 份量锚点估算 → 仅对高影响模糊项追问**. Ask at most 1–2 consequential food questions and reuse existing answers; record scale/portion uncertainty in `estimate_basis`.

With an order/receipt screenshot plus a meal photo, **text establishes dish names and specifications; the photo helps assess actual consumed share and visible cooking oil**. User corrections win; a before-meal photo alone cannot prove consumption. Read [references/data-sources.md](references/data-sources.md) for composition lookup and [references/data-contract.md](references/data-contract.md) for JSON/CLI details.

* **Portion estimation priority:** (1) User-supplied edible weight → (2) Supported visual estimate → (3) Conventional serving from an authoritative source. Incomplete weight/variety does **not** make an identifiable food zero. Record `amount_g` and `estimate_basis`; disclose all assumptions/proxies and never call an assumed weight "measured." Ask only if identity or consumed share materially changes the estimate.
* **Cooking oil (15g rule):** Set `cooking_oil_visible=true` only when added oil is visually supported (oily sheen/pool); otherwise set false and add no cooking oil. The helper logs **one 15g generic oil proxy per eating event** (`item_role=cooking_oil`, replaced on reprocess)—never double-count across multiple dishes or extra photos of the same meal. Use oil-free base food entries; preserve natural fat in meat/fish/eggs; keep sauces at 0. Disclose this as an accounting convention, not measured absorption.
* **Strict zero-accounting (3 categories only):** Log in `excluded_items` or set `zero_accounting_reason=condiment|unidentified|negligible` **only** for:
  1. Sauces & seasonings (excluding cooking oil)
  2. Foods still unidentified after asking the user (never guess nutrients for unidentified items)
  3. Genuinely negligible accompaniments (e.g., a few garnish leaves)
  * Never zero whole fruits, eggs, meats, grains, or snacks.
* **Composition grounding:** Prefer a confirmed exact match in private `custom_foods.json` → exact product label → local authoritative DB → matched USDA FDC entry. Check name/brand/variant and weight basis; clarify ambiguous cache matches rather than substituting another brand. A newly supplied changed label updates the cache before reuse. Record source, locator, and access date. Use a close proxy for missing fields among the 6 displayed nutrients (disclose proxy; missing label fields ≠ 0; never invent numbers). Keep unsupported micronutrients unknown—photos alone cannot establish iron, vitamins, sodium, deficiencies, or body-fat change.
* **Calculation & logging:** Allocate shared recipes by consumed fraction of final edible yield (do not assume raw/cooked conversion or vitamin retention). Report plausible intervals, not statistical CIs. If no DB is accessible, provide qualitative feedback plus clearly provisional macro ranges. Use `daily.py log` with stable IDs and `--replace` for corrections; start each local day separately; never insert synthetic examples into a real ledger.

### Personal labels and shared dishes

After estimating a clearly photographed packaging label once, proactively save the product with `daily.py food save` in **private `custom_foods.json`**, including brand, useful Chinese/English aliases, original label basis/serving grams, supported nutrients, `source=user_label` and record date. Do not save assumed proxies as if printed on the label, or put this file in the public skill/release. For “喝了一盒上次那个燕麦奶”, run `food search` and reuse the confirmed product/serving mass; do not recognize or query external databases again. `food list/delete` manage this library. Packaging volume alone does not establish grams. Details and commands: [references/state-and-meals.md](references/state-and-meals.md).

For gatherings, hotpot or shared dishes (e.g. four people and a quarter share), estimate **whole-dish edible weights** from supported visual/conventional portions and use `daily.py log <meal.json> --servings 4` or `--my-share 0.25`. Do not require the user to supply grams for every dish. Item `share_ratio` overrides, rather than multiplies, the meal share. Preserve whole weights and personal ratios in the generated provenance; never divide already-personal portions again. **Visible cooking oil stays one personal 15g proxy per event**, independent of dishes/people; sharing does not divide it. Later whole-meal leftover corrections still scale consumed oil with the rest of the intake under the existing `scale` rule. See [references/data-contract.md](references/data-contract.md).

---

## 4. Daily References & Coaching

Read [references/coaching.md](references/coaching.md) for guidance style and reference modes.

* **Keep distinct:** Estimated intake ≠ population reference ≠ individual prescription. Never silently assign a 2,000 kcal target or auto-apply a calorie deficit.
* **User-selected protein formula:** When the user chooses `weight_kg × 1.2 g/kg/day`, use that explicit rule for their protein progress (75kg → 90g/day). Save it in private profile `protein_reference_rule={"method":"weight_multiplier","g_per_kg":1.2}` alongside a fully described `targets.protein_g`. Label it as a user-selected tracking goal, not a universal physiological requirement or the regional population RNI. Preserve the selected rule across invocations; after a reported weight change, recompute the protein target from the new weight before logging/reporting. If weight is missing, ask only for that input. Keep other users' saved reference choices; this formula applies when selected, not as a silent replacement of their plans. See [references/coaching.md](references/coaching.md).
* **Proactive references:** Load and preserve the saved user-selected region/reference set; the US/Canada helper below is optional and never overrides another saved regional choice. If no region is saved, ask which regional standard to use and retrieve official references for all 6 displayed nutrients. Ask only genuinely required inputs (e.g., sex/activity for equations, smoking status for vitamin C).
  * For ages 14–18 in US/Canada, read [references/us-ca-references.md](references/us-ca-references.md) and use `daily.py profile --standard us-ca-14-18` (requires explicit activity category; never apply adult 19+ tables to an 18-year-old).
* **Unit & series integrity:** Label population, units, source/version, reference type, and review date. Never mix US total carb with EU/UK available carb. Salt ≠ sodium; kJ ≠ kcal; mg ≠ µg; %DV is not a personal target.
* **Nonjudgmental framing:** Interpret sodium as a limit (only when asked separately), never an achievement goal. Label days "recorded-so-far" until confirmed; a single low day is not a deficiency; never prescribe supplements.

### Next-meal planning / 下一餐反推

For “晚饭吃什么 / what should I eat for dinner?” or “怎么补蛋白质或纤维 / how can I add protein or fiber?”, first run `daily.py status` and read `remaining_gaps` with `remaining_gaps_date`. Use today's fresh result rather than gaps from a historical `log` response. The six entries preserve intake uncertainty and separate distance to the reference's lower and upper endpoints; missing references return `null`, never a default 2,000 kcal target. Check the raw-missing/zero-fill flags and recorded-meal count before interpreting an accounting gap; it is not evidence of deficiency or a prescribed catch-up amount.

Offer **2–3 concrete, common, accessible food combinations**, such as convenience-store foods, ordinary takeout or simple home cooking, with practical portions. Adapt to saved/chat-known preferences, allergies, restrictions, budget and equipment. Use lower-end gaps to choose priorities, not upper-end gaps as a quota; a range already reached does not need filling to its upper endpoint. Ground any numeric estimates for proposed foods in labels/composition data. Suggestions are not consumed intake: keep planned previews separate from the ledger. See [references/coaching.md](references/coaching.md) for examples.

Never say the user “must reach 100%”, recommend skipping meals because a gap is zero, or treat an above-reference intake as automatically harmful. **Sodium is always an upper-limit reminder, never something to replenish**; it is outside the six core gaps. With absent references or incomplete logs, offer balanced qualitative choices and explain only the uncertainty relevant to the decision.

---

## 5. Output Format & Localization

Link the refreshed HTML dashboard from `daily.py log` and render **one unified icon-led list** in chat (**no nutrient tables**, no overall health score). Show **exactly 6 rows** (other nutrients only on separate questions), using `accounting_total`, `zero_fills`, and `food_contributions` from script output:

```text
⚡ Energy (kcal): <today's estimated intake> / <saved daily reference> <comparison %> [progress bar]
   Food contributions: <food name: kcal>; <food name: kcal>; …
💪 Protein (g): …
   Food contributions: <food name: g>; …
🌾 Carbohydrate (g): …
   Food contributions: <food name: g>; …
🥑 Fat (g): …
   Food contributions: <food name: g>; …
🥬 Fiber (g): …
   Food contributions: <food name: g>; …
🍊 Vitamin C (mg): …
   Food contributions: <food name: mg>; …
```

* **Contribution summaries:** Beneath every nutrient, show each food's positive contribution in that nutrient's unit, sorted largest first. Merge repeated foods with `contribution_group` (otherwise food name). Keep all nonzero sources so unrounded contributions reconcile to the total; exclude zero-valued foods from the source list. Cooking oil appears in energy/fat sources. Use calculated `food_contributions`, never guesses based on food reputation.
* **Bar interpretation:** Solid fill represents the lower intake estimate and lighter fill extends to the upper estimate. Preserve percentages over 100% in text while capping the visual track. For a reference range, the current helper uses its upper endpoint as 100% and displays the full range; do not encourage eating to fill the upper endpoint. Reference, range and limit modes have different meanings.
* **Zero-fill provenance:** Use a small “含 0 填充 / incl. zero-fills” label/count on affected rows and expandable details in HTML. Legacy raw missing values remain traceable (`complete` versus `accounting_complete`); they do not authorize zeroing recognizable ordinary foods. Population reference values require authoritative sources; explicit user-selected goals retain their user-source/formula label. Neither reference type is ever zero-filled. Omit the former generic snack/completeness/excess-reference callout.
* **Useful response:** State the portion assumptions and main uncertainty, then per-meal estimates and cumulative daily progress. Use the user's preferred language, sensible rounding and consistent units. Offer brief supportive feedback and a feasible cooking/next-meal adjustment when useful.
* **Report refresh:** Logging regenerates local HTML/Markdown snapshots; an already-open dashboard needs a reload. Do not claim it is a live service. Honor preview-only requests without changing the ledger.
