# Persistent daily workflow / 持久化与餐次

The host AI runs the entrypoint on each invocation; this is not a background service. No scheduler is needed for daily reset: reports filter saved records by their **user-local date**. Historical days remain on disk. Files persist across conversations only when the host exposes the same filesystem/data directory.

## Storage

`scripts/daily.py` resolves data location in this order:

1. `--data-dir PATH` (global argument, before the subcommand).
2. `NOURISH_LENS_HOME` environment variable.
3. `settings.local.json` in the skill root, containing `{"data_dir": "/absolute/private/path"}`.
4. Windows `%LOCALAPPDATA%/NourishLens`; Linux/macOS `$XDG_DATA_HOME/nourish-lens` or `~/.local/share/nourish-lens`.

Private files: `profile.json`, `ledger.json`, `presets.json`, `custom_foods.json`, and `reports/YYYY-MM-DD.html` / `.md`. Logs, questionnaires and reports are plaintext local files, not encrypted or cloud-synced. Access follows local filesystem permissions. The skill repository/release contains only code and synthetic examples. Do not bundle `settings.local.json`, private directories or real reports. Choose a separate data directory when analyzing another person.

## Personal label cache / 个人本地食物库

After a packaging label has been read and estimated once, proactively save its original supported values and useful brand/variant aliases. Before estimating the same product again (e.g. “喝了一盒上次那个燕麦奶”), run `food search` and select the confirmed cache entry, rather than recognizing the label or looking up generic/FDC data again. A changed current label can update the entry with `--replace`. Only save label-supported data here; independently sourced missing-field proxies belong to the consumed meal, not the raw label.

```bash
# Input is a food object, not a meal; see data-contract.md for its schema.
python scripts/daily.py food save /private/label.json
python scripts/daily.py food save --json /private/label.json --replace
# Alternative: actual label values via arguments; repeat --alias as needed.
python scripts/daily.py food save --name "PRODUCT" --brand "BRAND" --alias "别名" --alias "English alias" --per-serving-g 250 --energy-kcal 150 --protein-g 5 --carbs-total-g 20 --fat-g 5 --fiber-g 2 --vitamin-c-mg 0 --source user_label --recorded-date 2026-12-02
python scripts/daily.py food search "燕麦奶"
python scripts/daily.py food search "oat milk"
python scripts/daily.py food list
python scripts/daily.py food delete FOOD_ID
python scripts/daily.py food delete "UNIQUE_NAME_OR_ALIAS"
```

Argument values above illustrate syntax only; use values actually supported by the user's label. `--per-100g` uses values per 100g (also the default); `--per-serving-g MASS` uses values per that many grams. Optional `--serving-g MASS` stores a known pack/serving mass alongside a per-100g label. Never treat a package's mL value as grams without a supported density. Label omissions stay `null`, not an assumed zero. If record date is omitted, the save command reads current local date using `--timezone`/saved zone or a trusted offset-bearing `--now`; supply `--recorded-date` for a known historical label date.

Storage schema is `{"schema_version":1,"foods":[...]}`. Each saved entry has a generated stable `id`, normalized name/brand/aliases, original label nutrients/basis, calculated `nutrients_per_100g`, `source=user_label` and `recorded_date`. All commands resolve **private `custom_foods.json`** through the existing data-directory mechanism and reject paths inside the public skill repository. Atomic writes and a cache-specific lock protect updates. Never bundle this file in an open-source skill; `.gitignore` is an additional guard, not permission to keep it there.

Search matches name, brand or Chinese/English aliases by case-insensitive substring and lists exact name/alias hits first. Auto-resolution during `daily.py log` is stricter: use an exact name/alias (optionally `brand`) or `custom_food_id`; a bare substring is not a confirmed product. Matching labels override generic/FDC candidates of the same `as_sold` food. Raw/cooked generic entries are not silently replaced with packaging data. Ambiguous names require a brand/ID. Explicit cache requests that miss produce an error; ordinary unmatched foods keep their supplied composition so the host can follow the general-source/FDC fallback.

Saving/listing/deleting food entries never adds or removes intake. Duplicate name+brand entries require `--replace`, which preserves their ID; unknown deletion IDs/names, ambiguous names, invalid serving masses/values and corrupt schemas fail without resetting the file. Deleting or updating a cache entry does not change prior logged meals or presets: resolved meal items retain composition/source snapshots. Intentional historical changes use the established meal replacement flow with reviewed composition data.

Shared dishes are logged with `log --servings N` or `log --my-share RATIO` (also supported by `nutrition.py analyze/record`). See [data-contract.md](data-contract.md) for whole-dish versus personal portions, item overrides and the protected 15g oil allowance.

## Onboarding

```bash
python scripts/daily.py status
python scripts/daily.py profile --age 18 --height 180 --weight 75
# Optional fields only when supplied or needed:
python scripts/daily.py profile --sex male --activity low --timezone America/New_York --language zh
python scripts/daily.py profile --targets /private/applicable-references.json
```

`status` returns `onboarding_required`, `missing_fields`, and `today` (local date and meal counts when timezone/current time is available; otherwise null); only `age_years`, `height_cm`, `weight_kg` are required. Persist partial answers and ask only what is still missing. Profile commands merge supplied fields and preserve omitted answers/targets. Reopening the skill never deletes the saved profile or restarts the form. A corrupt file is an error requiring inspection, not permission to silently reset and re-question the user.

Three questionnaire fields alone do not establish a personalized calorie target. Reuse an existing plan or ask a specific additional question when needed; keep unsupported targets unset. Reference metadata retain source, population and review date. Persisting questionnaire answers is separate from Codex's general chat-memory system.

Set `profile_dependent=true` on references calculated from age/height/weight/sex/activity. If those saved inputs change without a new reference set, only those dependent references are removed and listed under `targets_need_review`; questionnaire completion remains intact. Independent population references and explicitly nondependent plans are retained. Recalculate/review affected references before drawing their bars again.

## Record and report

```bash
python scripts/daily.py log /private/meal.json --now 2026-11-27T12:30:00-05:00 --timezone America/New_York
python scripts/daily.py report --now 2026-11-27T13:00:00-05:00
python scripts/daily.py report --date 2026-11-27 --lang en
python scripts/daily.py log /private/corrected-meal.json --replace
```

For each new photo, read `python scripts/daily.py time --timezone CURRENT_IANA_ZONE` immediately. It reads the clock afresh, returning UTC, second-precision local ISO time, timezone and provider. Python ZoneInfo is preferred; Node.js Intl provides real IANA/DST conversion when Python timezone data are absent (common on Windows). At least one provider is needed; no fixed-offset fallback silently treats server time as local time. `--now` is reserved for an immediately captured trusted host-clock instant or deterministic testing, never an old message timestamp.

For a current upload, input can omit date/time and `log` performs the fresh read itself, saving `clock_observation`, `time_source=clock_read_assumed_eating_time` and `time_precision=second`. Exact recording time is not proof of exact eating time. User-specified eating time still takes precedence. Historical date-only entries retain `eaten_at=null`; once the user names the meal, display its category without a “time unknown” prefix. The current timezone from host context takes precedence over the profile's older timezone.

Same meal/evidence IDs prevent duplicate intake across dates. Corrections replace the original record; moving a correction to a different local day rebuilds both days. A pending meal's nutrients count immediately. A failed report write is recoverable using `report`; never insert the meal again just to rebuild a view. The ledger is the source of truth. Exclusive local locks serialize cooperating writers.

## Main meals and snacks

Optional input fields:

```json
{
  "meal_type": "snack",
  "is_main_meal": false,
  "small_portion": true
}
```

- Explicit `breakfast` / `lunch` / `dinner` labels imply `is_main_meal=true` and take precedence over clock/portion heuristics.
- `snack` or `is_main_meal=false` always stays outside main-meal slots while all its nutrients are included in daily totals.
- Without a label, a small visible portion or a **complete** energy interval with upper endpoint below 250 kcal triggers a question. Unknown energy never establishes a small portion by itself. The threshold is a UX clarification convention, not a nutritional definition of a meal or a goal for users.
- Otherwise infer from local clock: breakfast `[05:00,10:30)`, lunch `[10:30,15:00)`, dinner `[17:00,22:00)`. Gap/night times and an already occupied candidate slot prompt clarification. Never fill a missed breakfast just because it is the first logged food of the day. The windows can be changed in `daily.WINDOWS` for a product with different defaults; explicit user labels always work for unusual schedules.
- Pending labels do not occupy any main-meal slot. Confirmations update the same saved event:

```bash
python scripts/daily.py classify EXISTING_MEAL_ID --meal-type snack
python scripts/daily.py classify EXISTING_MEAL_ID --meal-type lunch
# User confirms a main meal but leaves breakfast/lunch/dinner unspecified:
python scripts/daily.py classify EXISTING_MEAL_ID --meal-type pending --main yes
```

The third form uses time if clear and asks if it is still ambiguous. A late-night snack does not shift the next morning's breakfast or the following day's totals. Several explicitly confirmed portions may share one main-meal slot; corrections/additional images still reuse one intake ID when they describe the same consumed food.

## Display contract

Chat and saved reports show exactly six nutrient groups: energy, protein, carbohydrate, fat, fiber and vitamin C. Other nutrient data remain stored for separate questions. One carbohydrate row chooses total carbohydrate when present, otherwise available carbohydrate, without summing definitions. HTML uses yellow energy, warm protein, grain carbohydrate, olive fat, green fiber and orange vitamin C. Track fill spans lower/upper estimates. Percent text is not capped at 100 even when visual width is capped. The former generic snack/completeness/excess-reference callout is omitted.

The accounting calculation keeps `unknown_as_zero` for compatibility, but current host decisions use **ordinary-food estimation with selective zero accounting**. Only sauces/seasonings (not cooking oil), food unidentified after a clarification, and negligible accompaniments are excluded. A recognizable food with an unknown weight, variety or some missing composition fields uses a conventional portion and matched composition/proxy instead. Whole fruits and snacks are not negligible by default. Keep `amount_g` and `estimate_basis` with estimates and disclose them in the response/report. Obtain supported values for the six displayed nutrients before logging; missing first-source fields are not nutritional zeros.

`zero_accounting_reason=condiment|unidentified|negligible` on an input item opts it into a qualitative exclusion; optionally supply `zero_accounting_note`. Without that explicit eligibility, missing amount or an unreliable amount without `estimate_basis` raises an error, prompting the host to provide a conventional estimate rather than skipping the food. Direct `excluded_items` retain only name/reason/clarification and no invented grams. Older raw nulls/exclusions remain readable with zero-fill details; correct them using the same ID when a conventional estimate becomes available.

HTML is responsive, uses local system fonts and no external scripts/assets, escapes user data, and exposes the bar as an accessible labelled interval graphic rather than inventing a single progress value. It is a generated snapshot refreshed after each log or report command; an already-open tab must reload to show the newest file. It is not a live multiuser app.


## Oil and source summaries

For new photos, set `cooking_oil_visible` from visible evidence: true adds 15g once per event; false adds none. Sauces remain 0. This convention does not remove natural food fat. Corrections preserve the original ID and rebuild each nutrient's grouped food contribution summary. See [data-contract.md](data-contract.md) for fields and duplicate-oil avoidance.


## Reuse and private presets / 高频餐食复用与快捷模板

```bash
python scripts/daily.py repeat --from last --timezone America/New_York
python scripts/daily.py repeat --from SOURCE_MEAL_ID --meal-type breakfast --timezone America/New_York
python scripts/daily.py preset save "常用早餐" --from SOURCE_MEAL_ID
python scripts/daily.py preset list
python scripts/daily.py preset log "常用早餐" --meal-type breakfast --timezone America/New_York
# Updating an existing template name requires an explicit replacement:
python scripts/daily.py preset save "常用早餐" --from UPDATED_MEAL_ID --replace
```

“和昨天早餐一样” resolves yesterday's breakfast ID before `repeat`; “按老样子” can select a named preset. Reuse confirmed foods, edible weights, nutrient profiles/proxies, sources and exclusion assumptions rather than recognizing the image or estimating the recipe again. Clarify only ambiguous source selection. `last` selects the most recently **appended** ledger entry across days; correcting an older entry does not make it last.

Every repeat/preset log creates a UUID meal ID and a unique text-log evidence ID, records reuse provenance, and reads `time_context.py` for a fresh current local timestamp/date. It never carries over the source's date, time precision or photo evidence. Original records stay untouched. Current host `--timezone` overrides the saved zone; `--now` is only a fresh trusted clock snapshot or deterministic test input. A new main meal is routed by its current time unless `--meal-type` explicitly labels it; source snacks remain snacks by default. Out-of-window/occupied slots return the usual clarification without dropping the nutrients.

`presets.json` lives only in the resolved **private data directory**, alongside the profile and ledger. Existing resolution order is unchanged. Reads/writes reject a template directory inside the public skill folder (including resolved symlinks). Templates are JSON dictionary entries, not filenames derived from their names. Never bundle templates in source releases. Schema version1 stores a `presets` mapping of names to `saved_from`, `saved_at` and a `meal` snapshot. It contains no copied photo evidence IDs or eating timestamps; recipe amounts, sources and oil portions are frozen. Saving/listing does not add intake. A template remains usable if its source is corrected or deleted. Pending meal types must be confirmed with `classify` before saving a preset.

`preset list` returns names, source IDs, original meal categories and interval summaries for energy/protein/carbohydrate/fat without inventing or merging carbohydrate definitions. Empty stores list no templates. Missing names/meal IDs, duplicate names without `--replace`, corrupt schemas, and missing `last` produce actionable errors; existing files are not silently reset.

## Portion corrections and deletion / 吃剩缩放与删除误记

```bash
# Whole meal consumed only halfway; same ID, date and evidence:
python scripts/daily.py scale last --ratio 0.5
python scripts/daily.py scale MEAL_ID --ratio 0.6 --timezone America/New_York
# Remove a mistaken intake; rebuild its local day, even when now empty:
python scripts/daily.py delete MEAL_ID
python scripts/daily.py delete last
python scripts/daily.py status --timezone America/New_York
```

The finite ratio must satisfy `0 < ratio <= 2.0`; zero, negative, NaN/infinity and larger values fail before ledger mutation. Scale multiplies each scalar/interval `amount_g`, including the tagged cooking-oil item. **Do not also multiply `nutrients_per_100g`**: it remains the same food composition, and recalculating amount × composition already scales all intake nutrients. Record `scaled_by` (latest ratio), `portion_scale` (cumulative multiplier) and `scale_history`; refresh item estimate notes with the new grams. Repeated scaling is relative to the currently saved amount: 0.5 then 0.5 leaves one quarter.

`preserve_cooking_oil=true` is set on scaled snapshots and on reuse of a visible-oil meal. It requires exactly one recorded tagged oil item and preserves its weight/proxy through normalization, `classify`, `--replace`, repeats and preset logs. Thus 15g ×0.5 stays7.5g instead of reverting to15g. Unscaled newly estimated oily meals still use the existing15g convention. Foods' natural fat is retained. Qualitative zero exclusions remain qualitative; no missing amount is invented.

“整顿饭只吃一半” maps directly to `scale`. “米饭只吃一半” or a single remaining dish instead edits only that item's amount through the existing `log --replace` workflow; other foods/oil stay at their recorded amounts unless the user explicitly corrects them. The host prepares this correction from the ledger and never asks the user to re-upload JSON.

`delete` removes only the selected event, preserves other days, saved profiles and templates, and regenerates both report formats for the affected day. Deleting its last intake yields six zero accounting totals, empty main-meal/snack counts and a valid empty journal. Status still reuses the saved questionnaire. Daily transaction locks and atomic ledger/template writes follow the existing mechanism. Reports are derived: if report generation fails after a successful mutation, rebuild with `report` rather than re-appending/re-deleting the intake.


## Rolling trends / 滚动趋势

```bash
python scripts/daily.py weekly --days 7 --timezone America/New_York
python scripts/daily.py weekly --days 14 --end-date 2026-12-02 --lang zh
```

The window includes its end date and the preceding N−1 calendar dates; N is a positive integer. Omitted end dates use the current user-local day from the current/saved IANA zone, not the server date. Explicit end dates also work when timezone is unavailable. The default is7 days. Weekly reports are local snapshots under private `reports/weekly-START-END.html` and `.md`; they do not modify meals, profiles or daily reports.

For exactly six core groups, `mean` is the sum of daily accounting totals divided by **logged calendar days**, not meal count or the total window length. Empty dates are excluded and listed; a fully empty window returns null means/min/max (not fabricated zeros). `logged_days / total_days` always accompanies the figures. Daily low/high estimates are averaged separately; `minimum` and `maximum` take the corresponding extrema of daily low/high endpoints separately, without midpoint ranking. Low/high extrema can come from different dates; `minimum_dates` and `maximum_dates` preserve their dates.

`statistic_basis=recorded_day_accounting_totals` makes the denominator/data basis explicit. Each nutrient carries raw-component-complete days, raw-missing days, zero-filled days/counts and unfilled-data days; `raw_mean` is null if any logged date for that nutrient has gaps/fills. Its numeric `mean` remains the selected accounting mean. Daily entries retain raw `complete`, known subtotals, missing-item names and zero-fill provenance. Raw component completeness alone does not certify excluded foods, measured portions or complete full-day logging. Full-day completeness is currently unconfirmed (`fully_logged_days=0`), even if three main meals are present.

One carbohydrate definition is selected consistently for the window (total when present, otherwise available). Incompatible series are not summed or silently converted. A date missing the chosen series retains that missing/zero-fill provenance; consult the per-day data before interpreting the mean.

Observations require at least3 **consecutive calendar dates**; unlogged dates and uncertain comparisons break runs. A below-reference run requires all raw components for that nutrient plus no zero fills; a high run may use a known subtotal already above the reference even when other components are unknown. Limit mode never rewards approaching a limit or flags low use as a problem. All runs describe **recorded portions only**, using current saved references, with full-day logging unconfirmed. They do not establish nutrient deficiency, nutritional adequacy or harmful excess. Prioritize gentle multi-day patterns and food variety over single-day attainment pressure; do not prescribe supplements from the report.

## CSV export / CSV数据导出

```bash
# Defaults: last30 calendar dates through the local current day; private exports folder.
python scripts/daily.py export --format csv --timezone America/New_York
python scripts/daily.py export --format csv --days 30 --end-date 2026-12-02 --output exports/nutrition.csv
```

The same inclusive N-day window applies. Absolute output paths are honored outside the public skill repository; relative paths resolve against the private data directory. Output must be a `.csv` file. Without `--output`, the path is private `exports/nutrition-START-END.csv`. Atomic replacement refreshes the local snapshot. No email/upload or other external sharing occurs.

Encoding is UTF-8 with BOM (`utf-8-sig`) and standard CSV quoting/CRLF, compatible with Excel Chinese text. This is **long format**: each row is one nutrient in one meal or one daily aggregate, yielding six rows per meal/day. Empty days produce no rows; a fully empty window produces a BOM/header-only CSV. Use `record_type=meal` for meal-level analysis or `record_type=day` for daily analysis; **do not sum both levels together**. The nutrient key/unit identify the carbohydrate definition and other units explicitly.

Columns include date/meal ID/meal label/eating time, meal count, food names, nutrient/unit, known-subtotal low/high, accounting-total low/high, raw-component completeness, nutrient-data completeness, known/total item counts, zero-fill count, missing-item and zero-fill JSON, full-day-logging confirmation, logging scope and assumption JSON. `raw_component_complete` preserves the calculation's original raw flag; `nutrient_data_complete` additionally requires no zero fills and does not mean that amounts were measured. `day_logging_confirmed=false` and `logging_scope=recorded_so_far` preserve the existing unconfirmed full-day scope. JSON fields retain unknown/zero provenance for clinical review; source data in the ledger are not overwritten. Standard quoting preserves English/Chinese commas, quotes and newlines. Spreadsheet-formula-like text receives a leading apostrophe in the export only.
