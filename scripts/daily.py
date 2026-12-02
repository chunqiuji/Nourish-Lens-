#!/usr/bin/env python3
"""Persistent onboarding, local-time meal routing and cumulative daily reports."""

import argparse
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
from uuid import uuid4

import nutrition as n
from presentation import (render_html, render_markdown, dashboard_views,
                          render_weekly_markdown, render_weekly_html, render_csv)
from time_context import current_local_time, read_time

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = ("age_years", "height_cm", "weight_kg")
MAIN_TYPES = ("breakfast", "lunch", "dinner")
# Routing preferences, not medical definitions of a main meal.
WINDOWS = {"breakfast": (5 * 60, 10 * 60 + 30),
           "lunch": (10 * 60 + 30, 15 * 60), "dinner": (17 * 60, 22 * 60)}


def data_directory(explicit=None):
    if explicit:
        return Path(explicit).expanduser().resolve()
    configured = os.environ.get("NOURISH_LENS_HOME")
    settings = ROOT / "settings.local.json"
    if not configured and settings.exists():
        configured = n.read_json(settings).get("data_dir")
    if configured:
        return Path(configured).expanduser().resolve()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "NourishLens"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "nourish-lens"


def validate_profile(profile):
    if not isinstance(profile, dict) or profile.get("schema_version") != 1:
        raise ValueError("Unsupported profile schema")
    for key in REQUIRED:
        if key in profile:
            value = n.number(profile[key])
            if value <= 0:
                raise ValueError(f"{key} must be positive")
    if "age_years" in profile and (profile["age_years"] % 1 or profile["age_years"] > 130):
        raise ValueError("age_years must be a whole number up to 130")
    if "targets" in profile:
        n.validate_targets(profile["targets"])
    if "timezone" in profile:
        n.nonblank(profile["timezone"], "timezone")
    if profile.get("language", "zh") not in {"zh", "en"}:
        raise ValueError("language must be zh or en")
    return profile


def load_profile(folder):
    path = Path(folder) / "profile.json"
    return validate_profile(n.read_json(path)) if path.exists() else {"schema_version": 1}


def onboarding(profile):
    missing = [key for key in REQUIRED if key not in profile]
    return {"onboarding_required": bool(missing), "missing_fields": missing}


def save_profile(folder, updates):
    """Merge explicit updates; omitted values never erase a previous answer."""
    folder = Path(folder)
    with n.ledger_lock(folder / "profile.json"):
        profile = load_profile(folder)
        changed_inputs = any(key in updates and updates[key] is not None and key in profile
                             and updates[key] != profile[key]
                             for key in (*REQUIRED, "sex", "activity", "activity_category", "reference_region", "smoking_status"))
        if changed_inputs and "targets" not in updates:
            dependent = [key for key, goal in profile.get("targets", {}).items()
                         if goal.get("profile_dependent") is True]
            for key in dependent:
                del profile["targets"][key]
            if dependent:
                profile["targets_need_review"] = dependent
        for key, value in updates.items():
            if value is not None:
                profile[key] = value
        profile["updated_at"] = datetime.now(timezone.utc).isoformat()
        if not onboarding(profile)["onboarding_required"]:
            profile.setdefault("onboarding_completed_at", profile["updated_at"])
        if "targets" in updates:
            profile.pop("targets_need_review", None)
        validate_profile(profile)
        n.atomic_write(folder / "profile.json", profile)
    return profile


def aware_time(value):
    if isinstance(value, datetime):
        result = value
    else:
        result = datetime.fromisoformat(n.nonblank(value, "local timestamp"))
    if result.utcoffset() is None:
        raise ValueError("Local timestamp must include a UTC offset")
    return result


def local_now(now=None, zone=None):
    if now is not None:
        given = aware_time(now)
        return current_local_time(zone, given) if zone else given
    if not zone:
        raise ValueError("User-local time unavailable: provide --now with offset or --timezone")
    return current_local_time(zone)


def slot_at(when):
    minutes = when.hour * 60 + when.minute
    return next((key for key, (start, end) in WINDOWS.items() if start <= minutes < end), None)


def add_assumption(meal, note):
    notes = meal.setdefault("assumptions", [])
    if note not in notes:
        notes.append(note)


def classify(meal, previous, now=None, zone=None):
    """Return a saved event plus a clarification, without advancing meal counters."""
    result = n.exclude_unreliable_items(meal)
    if not result.get("eaten_at") and result.get("time_precision") != "date_only":
        if zone:
            clock = read_time(zone, aware_time(now) if now is not None else None)
            when = aware_time(clock["local"])
            result["clock_observation"] = clock
        else:
            when = local_now(now, zone)
        if result.get("date") and result["date"] != when.date().isoformat():
            raise ValueError("Historical date needs an explicit eaten_at or time_precision=date_only")
        result["eaten_at"] = when.isoformat(timespec="seconds")
        result["date"] = when.date().isoformat()
        result["time_source"] = "clock_read_assumed_eating_time"
        result["time_precision"] = "second"
        add_assumption(result, "Fresh clock reading used for recording time; eating time assumed current unless user corrects it.")
    when = aware_time(result["eaten_at"]) if result.get("eaten_at") else None
    # Explicit eating time carries its own local offset. Do not shift historical
    # meals into today's travel timezone.
    candidate = slot_at(when) if when else None
    specified = result.get("meal_type")
    main = result.get("is_main_meal")
    question = None
    if specified == "snack" or main is False:
        if specified in MAIN_TYPES:
            raise ValueError("Conflicting main-meal label and is_main_meal=false")
        result.update(meal_type="snack", is_main_meal=False, classification_source="user")
    elif specified in MAIN_TYPES:
        result.update(is_main_meal=True, classification_source="user")
    else:
        estimate = n.summarize([result])["nutrients"]["energy_kcal"]
        small = result.get("small_portion") is True or (
            estimate["complete"] and estimate["known_subtotal"]["high"] < 250)
        if main is None and small:
            question = "份量看起来较少：这是你的正餐，还是加餐/零食？ / Is this a main meal or a snack?"
            source = "small_portion_pending"
        elif candidate is None:
            question = "这次属于早餐、午餐、晚餐还是加餐？ / Is this breakfast, lunch, dinner or a snack?"
            source = "time_ambiguous"
        else:
            occupied = any(m["meal_id"] != result["meal_id"] and m["date"] == result["date"]
                           and m.get("meal_type") == candidate and m.get("is_main_meal") is True
                           for m in previous)
            if occupied:
                question = "这个时段已有正餐记录：这是同一餐的补充、另一份正餐，还是加餐？ / This meal window already has a main meal; is this a continuation or a snack?"
                source = "occupied_slot_pending"
            else:
                source = "local_time"
        if question:
            result.update(meal_type="pending", is_main_meal=main, classification_source=source)
        else:
            result.update(meal_type=candidate, is_main_meal=True, classification_source=source)
    result["classification_question"] = question
    n.validate_meal(result)
    return result


def day_summary(meals, day):
    n.iso_day(day)
    selected = [m for m in meals if m["date"] == day]
    result = n.summarize(selected)
    result.update(date=day, day_complete=False,
                  main_meals={key: [m["meal_id"] for m in selected
                                   if m.get("is_main_meal") is True and m.get("meal_type") == key]
                              for key in MAIN_TYPES},
                  snack_count=sum(m.get("meal_type") == "snack" for m in selected),
                  pending_count=sum(m.get("meal_type", "pending") == "pending" for m in selected),
                  events=sorted(selected, key=lambda m: m.get("eaten_at") or m["date"]))
    return result


def write_text(path, content, newline=None):
    # Serialize at the daily-command boundary; report files are derived from ledger.
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8", newline=newline)
    os.replace(temporary, path)


def reports(folder, ledger, day, profile, lang=None, zone=None):
    lang = lang or profile.get("language", "zh")
    summary = day_summary(ledger["meals"], day)
    if zone or profile.get("timezone"):
        summary["report_clock"] = read_time(zone or profile["timezone"])
    targets = profile.get("targets", {})
    summary["remaining_gaps"] = n.remaining_gaps(summary, targets)
    title = day + (" · 今日营养进度" if lang == "zh" else " · Daily nourishment")
    stem = Path(folder) / "reports" / day
    write_text(stem.with_suffix(".md"), render_markdown(summary, targets, lang, title))
    write_text(stem.with_suffix(".html"), render_html(summary, targets, lang, title))
    return summary, str(stem.with_suffix(".html"))


def log_event(folder, meal, now=None, zone=None, replace=False, lang=None):
    folder = Path(folder)
    with n.ledger_lock(folder / "daily"):
        profile = load_profile(folder)
        ledger = n.load_store(folder / "ledger.json")
        return _log_event_locked(folder, meal, profile, ledger, now, zone, replace, lang)


def _log_event_locked(folder, meal, profile, ledger, now=None, zone=None, replace=False, lang=None):
    """Caller owns the daily lock for the complete read/modify/report transaction."""
    old = next((m for m in ledger["meals"] if m["meal_id"] == meal["meal_id"]), None)
    incoming = deepcopy(meal)
    frozen = bool((replace and old) or incoming.get("reuse_source"))
    items = incoming.get("items", [])
    # Existing portions/recipes never drift because a new label was cached later.
    resolve = [not frozen or (("food_query" in item or "custom_food_id" in item)
               and item.get("custom_food_snapshot") is not True) for item in items]
    foods = load_custom_foods(folder)["foods"] if any(resolve) else []
    incoming["items"] = [n.resolve_food_composition(item, foods) if lookup else deepcopy(item)
                         for item, lookup in zip(items, resolve)]
    if replace and old:
        for key in ("meal_type", "is_main_meal", "eaten_at", "date", "time_precision"):
            if key not in incoming and key in old:
                incoming[key] = old[key]
    classified = classify(incoming, ledger["meals"], now, zone or profile.get("timezone"))
    updated = n.record(folder / "ledger.json", classified, replace=replace)
    summary, report_path = reports(folder, updated, classified["date"], profile, lang, zone)
    if old and old["date"] != classified["date"]:
        reports(folder, updated, old["date"], profile, lang, zone)
    return {**onboarding(profile), "saved_meal_id": classified["meal_id"],
            "meal_type": classified["meal_type"], "classification_source": classified["classification_source"],
            "question": classified["classification_question"], "daily_summary": summary, "report_html": report_path,
            "remaining_gaps": summary["remaining_gaps"], "remaining_gaps_date": classified["date"]}


def resolve_meal(ledger, identifier):
    """last means the most recently appended intake, not a correction to an old one."""
    if identifier == "last":
        if not ledger["meals"]:
            raise ValueError("No meals recorded; last is unavailable")
        return ledger["meals"][-1]
    found = next((meal for meal in ledger["meals"] if meal["meal_id"] == identifier), None)
    if found is None:
        raise ValueError("Meal ID not found: " + identifier)
    return found


SNAPSHOT_FIELDS = ("items", "excluded_items", "unquantified_items", "assumptions", "demo",
                   "meal_type", "is_main_meal", "small_portion", "cooking_oil_visible",
                   "cooking_oil_observation", "preserve_cooking_oil", "portion_scale", "servings", "my_share")


def custom_foods_path(folder):
    path = (Path(folder).resolve() / "custom_foods.json").resolve()
    if path.is_relative_to(ROOT.resolve()):
        raise ValueError("Personal food cache must be outside the skill repository")
    return path


def load_custom_foods(folder):
    path = custom_foods_path(folder)
    store = n.read_json(path) if path.exists() else {"schema_version": 1, "foods": []}
    if not isinstance(store, dict) or store.get("schema_version") != 1 or not isinstance(store.get("foods"), list):
        raise ValueError("Unsupported custom foods schema")
    ids, names = set(), set()
    for food in store["foods"]:
        normalized = n.normalize_custom_food(food)
        identifier = n.nonblank(normalized.get("id"), "food.id")
        identity = (normalized["name"].casefold(), normalized["brand"].casefold())
        if identifier in ids or identity in names:
            raise ValueError("Duplicate personal food ID or name/brand")
        ids.add(identifier)
        names.add(identity)
    return store


def save_custom_food(folder, food, replace=False):
    path = custom_foods_path(folder)
    entry = n.normalize_custom_food(food)
    with n.ledger_lock(path):
        store = load_custom_foods(folder)
        found = [item for item in store["foods"] if item["id"] == entry.get("id") or
                 (item["name"].casefold(), item["brand"].casefold()) == (entry["name"].casefold(), entry["brand"].casefold())]
        if len(found) > 1:
            raise ValueError("Food ID and name/brand refer to different entries")
        if found and not replace:
            raise ValueError("Personal food already exists; use --replace to update it")
        if replace and not found:
            raise ValueError("Cannot replace a personal food that does not exist")
        entry["id"] = found[0]["id"] if found else "food-" + uuid4().hex
        store["foods"] = [item for item in store["foods"] if item["id"] != entry["id"]] + [entry]
        n.atomic_write(path, store)
    return {"saved_food": entry, "custom_foods_file": str(path)}


def find_custom_foods(folder, keyword=None):
    foods = load_custom_foods(folder)["foods"]
    if keyword is not None:
        query = n.nonblank(keyword, "food keyword").strip().casefold()
        foods = [food for food in foods if any(query in name.casefold() for name in
                 [food.get("brand", ""), *n.custom_food_names(food)])]
        foods.sort(key=lambda food: not any(query == name.casefold() for name in n.custom_food_names(food)))
    return {"foods": foods, "count": len(foods), "data_source": "personal_label_cache"}


def delete_custom_food(folder, identifier):
    path = custom_foods_path(folder)
    query = n.nonblank(identifier, "food ID or name").strip().casefold()
    with n.ledger_lock(path):
        store = load_custom_foods(folder)
        found = [food for food in store["foods"] if query == food["id"].casefold()]
        if not found:
            found = [food for food in store["foods"] if query in [name.casefold() for name in n.custom_food_names(food)]]
        if not found:
            raise ValueError("Personal food not found: " + identifier)
        if len(found) > 1:
            raise ValueError("Ambiguous personal food name; use its ID")
        store["foods"] = [food for food in store["foods"] if food["id"] != found[0]["id"]]
        n.atomic_write(path, store)
    return {"deleted_food_id": found[0]["id"], "remaining_foods": len(store["foods"])}


def food_input(args, folder):
    if args.input and args.json_input:
        raise ValueError("Use one input JSON path")
    value = n.read_json(args.input or args.json_input) if args.input or args.json_input else {}
    if not isinstance(value, dict):
        raise ValueError("Custom food JSON must be an object")
    for key in ("name", "brand", "aliases", "recorded_date", "source"):
        supplied = getattr(args, key)
        if supplied is not None:
            value[key] = supplied
    if args.per_100g:
        value["basis"] = "per_100g"
    elif args.per_serving_g is not None:
        value.update(basis="per_serving_g", per_serving_g=args.per_serving_g)
    if args.serving_g is not None:
        if args.per_serving_g is not None:
            raise ValueError("Use --serving-g or --per-serving-g, not both")
        value["per_serving_g"] = args.serving_g
        value.setdefault("basis", "per_100g")
    nutrients = value.setdefault("nutrients", {})
    if not isinstance(nutrients, dict):
        raise ValueError("food.nutrients must be an object")
    for key in ("energy_kcal", "protein_g", "carbs_total_g", "carbs_available_g", "fat_g", "fiber_g", "vitamin_c_mg"):
        if getattr(args, key) is not None:
            nutrients[key] = getattr(args, key)
    if not value.get("recorded_date"):
        value["recorded_date"] = local_now(args.now, args.timezone or load_profile(folder).get("timezone")).date().isoformat()
    return value


def meal_snapshot(meal):
    snapshot = {key: deepcopy(meal[key]) for key in SNAPSHOT_FIELDS if key in meal}
    if snapshot.get("cooking_oil_visible"):
        snapshot["preserve_cooking_oil"] = True
    return snapshot


def fresh_event(snapshot, source, meal_type=None):
    meal = deepcopy(snapshot)
    identifier = uuid4().hex
    meal.update(meal_id="meal-" + identifier, evidence_ids=["text-log:" + identifier],
                reuse_source=source)
    # Main-meal names are inferred afresh; an explicitly requested name overrides.
    if meal_type:
        meal.update(meal_type=meal_type, is_main_meal=meal_type != "snack")
    elif meal.get("meal_type") != "snack":
        meal.pop("meal_type", None)
    add_assumption(meal, "New intake reuses recorded foods, portions and composition proxies: " + source)
    # No old date, photo evidence, clock observation or classification question is copied.
    return meal


def repeat_event(folder, identifier, now=None, zone=None, meal_type=None):
    folder = Path(folder)
    with n.ledger_lock(folder / "daily"):
        profile = load_profile(folder)
        ledger = n.load_store(folder / "ledger.json")
        original = resolve_meal(ledger, identifier)
        meal = fresh_event(meal_snapshot(original), "meal:" + original["meal_id"], meal_type)
        meal["repeated_from"] = original["meal_id"]
        return _log_event_locked(folder, meal, profile, ledger, now, zone)


def preset_name(name):
    return n.nonblank(name, "preset name").strip()


def validate_snapshot(snapshot):
    if not isinstance(snapshot, dict) or set(snapshot) - set(SNAPSHOT_FIELDS):
        raise ValueError("Invalid preset meal snapshot")
    n.validate_meal({**snapshot, "meal_id": "preset-validation", "date": "2000-01-01",
                     "eaten_at": None, "time_precision": "date_only", "evidence_ids": ["preset-validation"]})
    n.apply_cooking_oil_policy(snapshot)


def load_presets(folder):
    path = presets_path(folder)
    store = n.read_json(path) if path.exists() else {"schema_version": 1, "presets": {}}
    if not isinstance(store, dict) or store.get("schema_version") != 1 or not isinstance(store.get("presets"), dict):
        raise ValueError("Unsupported presets schema")
    for name, entry in store["presets"].items():
        if preset_name(name) != name or not isinstance(entry, dict):
            raise ValueError("Invalid preset entry")
        n.nonblank(entry.get("saved_from"), "preset saved_from")
        n.nonblank(entry.get("saved_at"), "preset saved_at")
        validate_snapshot(entry.get("meal"))
    return store


def presets_path(folder):
    path = Path(folder).resolve() / "presets.json"
    if path.is_relative_to(ROOT.resolve()):
        raise ValueError("Preset data directory must be outside the skill repository")
    return path


def save_preset(folder, name, identifier, replace=False):
    folder, name = Path(folder), preset_name(name)
    path = presets_path(folder)
    with n.ledger_lock(folder / "daily"), n.ledger_lock(folder / "presets.json"):
        original = resolve_meal(n.load_store(folder / "ledger.json"), identifier)
        if original.get("meal_type") not in (*MAIN_TYPES, "snack") or original.get("classification_question"):
            raise ValueError("A preset requires a confirmed meal type; classify the meal first")
        store = load_presets(folder)
        if name in store["presets"] and not replace:
            raise ValueError("Preset already exists; use --replace to update it")
        snapshot = meal_snapshot(original)
        validate_snapshot(snapshot)
        store["presets"][name] = {"saved_from": original["meal_id"],
                                  "saved_at": datetime.now(timezone.utc).isoformat(), "meal": snapshot}
        n.atomic_write(path, store)
    return {"saved_preset": name, "saved_from": original["meal_id"], "presets_file": str(path)}


def list_presets(folder):
    with n.ledger_lock(Path(folder) / "daily"):
        store = load_presets(folder)
        entries = []
        for name, entry in store["presets"].items():
            sample = {**entry["meal"], "meal_id": "preset-summary", "date": "2000-01-01",
                      "eaten_at": None, "time_precision": "date_only", "evidence_ids": ["preset-summary"]}
            summary = n.summarize([sample])
            core = ("energy_kcal", "protein_g", "carbs_total_g", "carbs_available_g", "fat_g")
            entries.append({"name": name, "saved_from": entry["saved_from"],
                            "meal_type": sample.get("meal_type"),
                            "nutrients": {key: summary["nutrients"][key]["accounting_total"] for key in core}})
    return {"presets": entries}


def log_preset(folder, name, now=None, zone=None, meal_type=None):
    folder, name = Path(folder), preset_name(name)
    with n.ledger_lock(folder / "daily"):
        store = load_presets(folder)
        if name not in store["presets"]:
            raise ValueError("Preset not found: " + name)
        meal = fresh_event(store["presets"][name]["meal"], "preset:" + name, meal_type)
        meal["preset_name"] = name
        return _log_event_locked(folder, meal, load_profile(folder),
                                 n.load_store(folder / "ledger.json"), now, zone)


def scale_event(folder, identifier, ratio, zone=None):
    ratio = n.number(ratio)
    if not 0 < ratio <= 2:
        raise ValueError("ratio must satisfy 0 < ratio <= 2.0")
    folder = Path(folder)
    with n.ledger_lock(folder / "daily"):
        profile = load_profile(folder)
        ledger = n.load_store(folder / "ledger.json")
        original = resolve_meal(ledger, identifier)
        meal = deepcopy(original)
        for item in meal["items"]:
            low, high = n.interval(item["amount_g"])
            item["amount_g"] = ({"low": low * ratio, "high": high * ratio}
                                if isinstance(item["amount_g"], dict) else low * ratio)
            basis = item.setdefault("original_estimate_basis", item.get("estimate_basis", "Recorded portion"))
            amount = f"{low * ratio:g}–{high * ratio:g}" if low != high else f"{low * ratio:g}"
            item["estimate_basis"] = f"Whole meal scaled by {ratio:g}; current portion {amount}g. Original estimate: {basis}"
        if meal.get("cooking_oil_visible"):
            meal["preserve_cooking_oil"] = True
        meal["scaled_by"] = ratio
        meal["portion_scale"] = n.number(meal.get("portion_scale", 1)) * ratio
        meal.setdefault("scale_history", []).append({"ratio": ratio, "scaled_from": original["meal_id"],
                                                     "recorded_at": datetime.now(timezone.utc).isoformat()})
        add_assumption(meal, f"Whole recorded intake scaled by {ratio:g}; oil scaled with food. Composition per 100g unchanged.")
        return _log_event_locked(folder, meal, profile, ledger, zone=zone, replace=True)


def delete_event(folder, identifier, zone=None):
    folder = Path(folder)
    with n.ledger_lock(folder / "daily"):
        profile = load_profile(folder)
        with n.ledger_lock(folder / "ledger.json"):
            ledger = n.load_store(folder / "ledger.json")
            original = resolve_meal(ledger, identifier)
            ledger["meals"] = [meal for meal in ledger["meals"] if meal["meal_id"] != original["meal_id"]]
            n.atomic_write(folder / "ledger.json", ledger)
        summary, path = reports(folder, ledger, original["date"], profile, zone=zone)
    return {"deleted_meal_id": original["meal_id"], "daily_summary": summary, "report_html": path}


def status(folder, now=None, zone=None):
    profile = load_profile(folder)
    result = {**onboarding(profile), "profile": profile, "data_directory": str(folder), "today": None,
              "remaining_gaps": n.remaining_gaps(None, profile.get("targets")), "remaining_gaps_date": None}
    zone = zone or profile.get("timezone")
    if zone or now is not None:
        with n.ledger_lock(Path(folder) / "daily"):
            day = local_now(now, zone).date().isoformat()
            summary = day_summary(n.load_store(Path(folder) / "ledger.json")["meals"], day)
            result["today"] = {key: summary[key] for key in ("date", "meal_count", "main_meals", "snack_count", "pending_count")}
            result["remaining_gaps"] = n.remaining_gaps(summary, profile.get("targets"))
            result["remaining_gaps_date"] = day
    return result


def date_window(days, end_date):
    if isinstance(days, bool) or not isinstance(days, int) or days <= 0:
        raise ValueError("days must be a positive integer")
    end = date.fromisoformat(n.iso_day(end_date))
    try:
        start = end - timedelta(days=days - 1)
    except OverflowError as error:
        raise ValueError("Date window exceeds the supported calendar") from error
    return [(start + timedelta(days=i)).isoformat() for i in range(days)]


def reference_streaks(daily, key, goal):
    """Three consecutive calendar days; observations describe recorded intake only."""
    if not goal:
        return []
    gl, gh = n.interval(goal["value"])
    runs, run, direction = [], [], None
    for day in [*daily, {"logged": False}]:  # Empty days also terminate a run.
        state = None
        if day["logged"]:
            entry = day["nutrients"][key]
            low, high = n.interval(entry["known_subtotal"])
            complete = entry["complete"] and entry["zero_filled_count"] == 0
            if goal["kind"] == "limit" and low >= gh:
                state = "at_or_above_limit"
            elif low > gh:
                state = "recorded_above_reference"
            elif complete and goal["kind"] != "limit" and high < gl:
                state = "recorded_below_reference"
        if state != direction or state is None:
            if len(run) >= 3:
                runs.append({"comparison": direction, "start_date": run[0], "end_date": run[-1],
                             "consecutive_days": len(run), "logging_confirmed": False,
                             "interpretation": "Recorded intake only; daily logging completeness is unconfirmed. Not a deficiency or excess diagnosis."})
            run = []
        if state:
            run.append(day["date"])
        direction = state
    return runs


def rolling_summary(meals, days, end_date, targets=None):
    dates = date_window(days, end_date)
    targets = n.validate_targets(targets or {})
    selected = [meal for meal in meals if dates[0] <= meal["date"] <= dates[-1]]
    keys = [view["key"] for view in dashboard_views(n.summarize(selected), targets)]
    daily = []
    for day in dates:
        summary = day_summary(selected, day)
        daily.append({"date": day, "logged": bool(summary["meal_count"]),
                      "meal_count": summary["meal_count"], "day_logging_confirmed": False,
                      "nutrients": {key: summary["nutrients"][key] for key in keys}})
    logged = [day for day in daily if day["logged"]]
    result = {"start_date": dates[0], "end_date": dates[-1], "total_days": days,
              "logged_days": len(logged), "fully_logged_days": 0,
              "unlogged_dates": [day["date"] for day in daily if not day["logged"]],
              "reference_basis": "current_saved_targets", "statistic_basis": "recorded_day_accounting_totals",
              "demo": any(m.get("demo", False) for m in selected),
              "days": daily, "nutrients": {}}
    for key in keys:
        entries = [day["nutrients"][key] for day in logged]
        values = [entry["accounting_total"] for entry in entries]
        mean = {bound: sum(value[bound] for value in values) / len(values) for bound in ("low", "high")} if values else None
        minimum = {bound: min(value[bound] for value in values) for bound in ("low", "high")} if values else None
        maximum = {bound: max(value[bound] for value in values) for bound in ("low", "high")} if values else None
        extrema_dates = lambda value: ({bound: [day["date"] for day in logged if day["nutrients"][key]["accounting_total"][bound] == value[bound]]
                                       for bound in ("low", "high")} if value else {"low": [], "high": []})
        result["nutrients"][key] = {
            "mean": mean, "minimum": minimum, "maximum": maximum,
            "raw_mean": mean if entries and all(entry["complete"] and not entry["zero_filled_count"] for entry in entries) else None,
            "minimum_dates": extrema_dates(minimum), "maximum_dates": extrema_dates(maximum),
            "raw_component_complete_days": sum(entry["complete"] for entry in entries),
            "raw_missing_days": sum(not entry["complete"] for entry in entries),
            "zero_filled_days": sum(entry["zero_filled_count"] > 0 for entry in entries),
            "zero_filled_count": sum(entry["zero_filled_count"] for entry in entries),
            "unfilled_data_days": sum(entry["complete"] and not entry["zero_filled_count"] for entry in entries),
            "observations": reference_streaks(daily, key, targets.get(key)),
        }
    return result


def private_output(path):
    path = Path(path).expanduser().resolve()
    if path.is_relative_to(ROOT.resolve()):
        raise ValueError("Personal reports and exports must be outside the skill repository")
    return path


def weekly_report(folder, days=7, end_date=None, now=None, zone=None, lang=None):
    folder = Path(folder)
    private_output(folder)
    with n.ledger_lock(folder / "daily"):
        profile = load_profile(folder)
        end_date = end_date or local_now(now, zone or profile.get("timezone")).date().isoformat()
        summary = rolling_summary(n.load_store(folder / "ledger.json")["meals"], days, end_date, profile.get("targets"))
        stem = folder / "reports" / f"weekly-{summary['start_date']}-{summary['end_date']}"
        language = lang or profile.get("language", "zh")
        write_text(stem.with_suffix(".md"), render_weekly_markdown(summary, profile.get("targets"), language))
        write_text(stem.with_suffix(".html"), render_weekly_html(summary, profile.get("targets"), language))
    return {"weekly_summary": summary, "report_markdown": str(stem.with_suffix(".md")),
            "report_html": str(stem.with_suffix(".html"))}


def export_csv(folder, days=30, end_date=None, output=None, now=None, zone=None):
    folder = Path(folder)
    with n.ledger_lock(folder / "daily"):
        profile = load_profile(folder)
        end_date = end_date or local_now(now, zone or profile.get("timezone")).date().isoformat()
        dates = date_window(days, end_date)
        destination = Path(output).expanduser() if output else Path("exports") / f"nutrition-{dates[0]}-{dates[-1]}.csv"
        if not destination.is_absolute():
            destination = folder / destination
        destination = private_output(destination)
        if destination.suffix.lower() != ".csv" or destination.is_dir():
            raise ValueError("CSV output must be a .csv file outside the skill repository")
        ledger = n.load_store(folder / "ledger.json")
        records, logged_days = [], 0
        for day in dates:
            summary = day_summary(ledger["meals"], day)
            if not summary["meal_count"]:
                continue
            logged_days += 1
            for meal in summary["events"]:
                records.append({"record_type": "meal", "date": day, "meal_id": meal["meal_id"],
                                "meal_type": meal.get("meal_type", "pending"), "eaten_at": meal.get("eaten_at") or "",
                                "meal_count": 1, "food_names": [i["name"] for i in meal["items"]],
                                "assumptions": meal["assumptions"], "summary": n.summarize([meal])})
            records.append({"record_type": "day", "date": day, "meal_id": "", "meal_type": "", "eaten_at": "",
                            "meal_count": summary["meal_count"],
                            "food_names": [i["name"] for meal in summary["events"] for i in meal["items"]],
                            "assumptions": [], "summary": summary})
        # Explicit BOM and newline="" avoid Excel mojibake and Windows CRCRLF.
        with n.ledger_lock(destination):
            write_text(destination, "\ufeff" + render_csv(records), newline="")
    return {"output": str(destination), "format": "csv", "encoding": "utf-8-sig",
            "start_date": dates[0], "end_date": dates[-1], "total_days": days, "logged_days": logged_days,
            "meal_records": sum(row["record_type"] == "meal" for row in records),
            "day_records": logged_days, "row_count": len(records) * 6}


def relabel_event(folder, meal_id, kind, main=None, now=None, zone=None):
    folder = Path(folder)
    # log_event owns the transaction; use its lock once to avoid nested locking.
    with n.ledger_lock(folder / "daily"):
        profile = load_profile(folder)
        ledger = n.load_store(folder / "ledger.json")
        meal = next((deepcopy(m) for m in ledger["meals"] if m["meal_id"] == meal_id), None)
        if meal is None:
            raise ValueError("Meal ID not found")
        meal.pop("classification_question", None)
        meal["meal_type"] = kind
        meal["is_main_meal"] = False if kind == "snack" else True if kind in MAIN_TYPES else main
        classified = classify(meal, ledger["meals"], now, zone or profile.get("timezone"))
        updated = n.record(folder / "ledger.json", classified, replace=True)
        summary, path = reports(folder, updated, classified["date"], profile, zone=zone)
    return {"meal_type": classified["meal_type"], "question": classified["classification_question"],
            "daily_summary": summary, "report_html": path}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", help="Private data directory; reused via local settings or environment")
    sub = parser.add_subparsers(dest="command", required=True)
    status_command = sub.add_parser("status", help="Read saved profile and today's meal counts")
    clock = sub.add_parser("time", help="Read the current clock to seconds in the user's IANA timezone")
    clock.add_argument("--timezone")
    profile = sub.add_parser("profile", help="Read or merge explicitly supplied questionnaire answers")
    for arg, kind in (("age", int), ("height", float), ("weight", float)):
        profile.add_argument("--" + arg, type=kind)
    profile.add_argument("--sex", choices=("male", "female", "other", "unspecified"))
    profile.add_argument("--activity")
    profile.add_argument("--activity-category", choices=("inactive", "low_active", "active", "very_active"))
    profile.add_argument("--smoking", choices=("yes", "no", "unknown"))
    profile.add_argument("--standard", choices=("us-ca-14-18",), help="Apply the reviewed US/Canada DRI set for ages 14–18")
    profile.add_argument("--timezone")
    profile.add_argument("--language", choices=("zh", "en"))
    profile.add_argument("--targets", help="Applicable sourced reference JSON; saved in the private profile")
    save = sub.add_parser("log", help="Classify, save intake and regenerate cumulative visual reports")
    save.add_argument("meal")
    save.add_argument("--replace", action="store_true")
    sharing = save.add_mutually_exclusive_group()
    sharing.add_argument("--servings", type=int, help="People sharing whole-dish weights equally")
    sharing.add_argument("--my-share", type=float, help="Personal whole-dish share, 0 < share <= 1")
    food = sub.add_parser("food", help="Manage the private personal nutrition-label cache")
    food_commands = food.add_subparsers(dest="food_command", required=True)
    food_save = food_commands.add_parser("save")
    food_save.add_argument("input", nargs="?", help="User-label food JSON")
    food_save.add_argument("--json", dest="json_input", help="Alternative input JSON path")
    food_save.add_argument("--name")
    food_save.add_argument("--brand")
    food_save.add_argument("--alias", dest="aliases", action="append", help="Repeat for Chinese/English aliases")
    food_save.add_argument("--source", choices=("user_label",))
    food_save.add_argument("--recorded-date")
    food_basis = food_save.add_mutually_exclusive_group()
    food_basis.add_argument("--per-100g", action="store_true")
    food_basis.add_argument("--per-serving-g", type=float)
    food_save.add_argument("--serving-g", type=float, help="Optional serving/pack mass for a per-100g label")
    for key in ("energy_kcal", "protein_g", "carbs_total_g", "carbs_available_g", "fat_g", "fiber_g", "vitamin_c_mg"):
        food_save.add_argument("--" + key.replace("_", "-"), type=float)
    food_save.add_argument("--replace", action="store_true")
    food_commands.add_parser("list")
    food_search = food_commands.add_parser("search")
    food_search.add_argument("keyword")
    food_delete = food_commands.add_parser("delete")
    food_delete.add_argument("id_or_name")
    report = sub.add_parser("report")
    report.add_argument("--date")
    report.add_argument("--lang", choices=("zh", "en"))
    label = sub.add_parser("classify", help="Answer a pending meal question without adding intake twice")
    label.add_argument("meal_id")
    label.add_argument("--meal-type", choices=(*MAIN_TYPES, "snack", "pending"), required=True)
    label.add_argument("--main", choices=("yes", "no"))
    repeat = sub.add_parser("repeat", help="Reuse recorded portions as a new intake at the current local time")
    repeat.add_argument("--from", dest="source", required=True, help="Source meal ID or last")
    preset = sub.add_parser("preset", help="Manage templates inside the private data directory")
    preset_commands = preset.add_subparsers(dest="preset_command", required=True)
    preset_save = preset_commands.add_parser("save", help="Save a confirmed intake as a private template")
    preset_save.add_argument("name")
    preset_save.add_argument("--from", dest="source", required=True)
    preset_save.add_argument("--replace", action="store_true")
    preset_commands.add_parser("list", help="List templates with energy and macro summaries")
    preset_log = preset_commands.add_parser("log", help="Log a private template as a new current intake")
    preset_log.add_argument("name")
    scale = sub.add_parser("scale", help="Scale a whole recorded intake, including oil, in place")
    scale.add_argument("meal_id", help="Meal ID or last")
    scale.add_argument("--ratio", type=float, required=True)
    delete = sub.add_parser("delete", help="Remove a mistaken intake and rebuild its day")
    delete.add_argument("meal_id", help="Meal ID or last")
    weekly = sub.add_parser("weekly", help="Rolling daily averages over logged days, with coverage and data quality")
    weekly.add_argument("--days", type=int, default=7)
    weekly.add_argument("--end-date", help="Inclusive user-local end date; defaults to today")
    weekly.add_argument("--lang", choices=("zh", "en"))
    export = sub.add_parser("export", help="Export meal records and daily summaries as a private UTF-8 BOM CSV")
    export.add_argument("--format", choices=("csv",), default="csv")
    export.add_argument("--days", type=int, default=30)
    export.add_argument("--end-date", help="Inclusive user-local end date; defaults to today")
    export.add_argument("--output", help="CSV path; relative paths resolve inside the private data directory")
    for command in (save, report, label, repeat, preset_log, status_command, weekly, export, food_save):
        command.add_argument("--now", help="Current user-local ISO timestamp with UTC offset")
    for command in (save, report, label, repeat, preset_log, scale, delete, status_command, weekly, export, food_save):
        command.add_argument("--timezone", help="Current host-provided IANA timezone; takes precedence over profile")
    for command in (repeat, preset_log):
        command.add_argument("--meal-type", choices=(*MAIN_TYPES, "snack"), help="Explicit meal label; otherwise infer from the fresh clock")
    args = parser.parse_args()
    try:
        folder = data_directory(args.data_dir)
        if args.command == "time":
            current = load_profile(folder)
            result = read_time(args.timezone or current.get("timezone"))
            candidate = slot_at(aware_time(result["local"]))
            result["candidate_meal_type"] = candidate
        elif args.command == "status":
            result = status(folder, args.now, args.timezone)
        elif args.command == "profile":
            current = load_profile(folder)
            if args.command == "profile":
                updates = {"age_years": args.age, "height_cm": args.height, "weight_kg": args.weight,
                           "sex": args.sex, "activity": args.activity, "timezone": args.timezone,
                           "language": args.language, "activity_category":args.activity_category,
                           "smoking_status":args.smoking}
                if args.standard:
                    from reference_intakes import us_ca_teen_targets
                    candidate = {**current, **{key:value for key,value in updates.items() if value is not None}}
                    updates["reference_region"] = "US-CA"
                    updates["targets"] = us_ca_teen_targets(candidate)
                if args.targets:
                    if args.standard:
                        raise ValueError("Use --standard or --targets, not both")
                    updates["targets"] = n.validate_targets(n.read_json(args.targets))
                if any(v is not None for v in updates.values()):
                    current = save_profile(folder, updates)
            result = {**onboarding(current), "profile": current, "data_directory": str(folder)}
        elif args.command == "log":
            meal = n.with_meal_share(n.read_json(args.meal), args.servings, args.my_share)
            result = log_event(folder, meal, args.now, args.timezone, args.replace)
        elif args.command == "food":
            if args.food_command == "save":
                result = save_custom_food(folder, food_input(args, folder), args.replace)
            elif args.food_command == "search":
                result = find_custom_foods(folder, args.keyword)
            elif args.food_command == "list":
                result = find_custom_foods(folder)
            else:
                result = delete_custom_food(folder, args.id_or_name)
        elif args.command == "classify":
            result = relabel_event(folder, args.meal_id, args.meal_type,
                                   {"yes": True, "no": False}.get(args.main), args.now, args.timezone)
        elif args.command == "repeat":
            result = repeat_event(folder, args.source, args.now, args.timezone, args.meal_type)
        elif args.command == "preset":
            if args.preset_command == "save":
                result = save_preset(folder, args.name, args.source, args.replace)
            elif args.preset_command == "list":
                result = list_presets(folder)
            else:
                result = log_preset(folder, args.name, args.now, args.timezone, args.meal_type)
        elif args.command == "scale":
            result = scale_event(folder, args.meal_id, args.ratio, args.timezone)
        elif args.command == "delete":
            result = delete_event(folder, args.meal_id, args.timezone)
        elif args.command == "weekly":
            result = weekly_report(folder, args.days, args.end_date, args.now, args.timezone, args.lang)
        elif args.command == "export":
            result = export_csv(folder, args.days, args.end_date, args.output, args.now, args.timezone)
        else:
            current = load_profile(folder)
            day = args.date or local_now(args.now, args.timezone or current.get("timezone")).date().isoformat()
            with n.ledger_lock(folder / "daily"):
                summary, path = reports(folder, n.load_store(folder / "ledger.json"), day, current, args.lang, args.timezone)
            result = {"daily_summary": summary, "report_html": path}
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError, TypeError, KeyError) as error:
        parser.exit(2, f"Error: {error}\n")


if __name__ == "__main__":
    main()
