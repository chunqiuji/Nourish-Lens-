#!/usr/bin/env python3
"""Dependency-free nutrient interval arithmetic, explicit local logging and reports."""

import argparse
from contextlib import contextmanager
from datetime import date, datetime
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from copy import deepcopy


# Key suffix is the canonical unit. Total and available carbohydrate stay separate.
NUTRIENTS = {
    "energy_kcal": ("Energy", "能量", "kcal"),
    "protein_g": ("Protein", "蛋白质", "g"),
    "carbs_total_g": ("Total carbohydrate", "总碳水化合物", "g"),
    "carbs_available_g": ("Available carbohydrate", "可利用碳水化合物", "g"),
    "fat_g": ("Fat", "脂肪", "g"),
    "fiber_g": ("Fiber", "膳食纤维", "g"),
    "sodium_mg": ("Sodium", "钠", "mg"),
    "potassium_mg": ("Potassium", "钾", "mg"),
    "calcium_mg": ("Calcium", "钙", "mg"),
    "iron_mg": ("Iron", "铁", "mg"),
    "zinc_mg": ("Zinc", "锌", "mg"),
    "vitamin_c_mg": ("Vitamin C", "维生素C", "mg"),
    "vitamin_d_ug": ("Vitamin D", "维生素D", "µg"),
    "vitamin_b12_ug": ("Vitamin B12", "维生素B12", "µg"),
}
BASES = {"raw", "cooked", "as_sold"}


def nonblank(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field}: nonempty string required")
    return value


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Expected a nonnegative finite number")
    if not math.isfinite(value) or value < 0:
        raise ValueError("Expected a nonnegative finite number")
    return float(value)


def interval(value):
    if isinstance(value, dict):
        if set(value) != {"low", "high"}:
            raise ValueError("Intervals require exactly low and high")
        low, high = number(value["low"]), number(value["high"])
    else:
        low = high = number(value)
    if low > high:
        raise ValueError("Interval low exceeds high")
    return low, high


def iso_day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Date must be YYYY-MM-DD")
    return value


def string_list(value, field, nonempty=False):
    if not isinstance(value, list) or (nonempty and not value):
        raise ValueError(f"{field}: list required")
    for element in value:
        nonblank(element, field)
    if len(value) != len(set(value)):
        raise ValueError(f"{field}: duplicate values")


def share_ratio(value):
    ratio = number(value)
    if not 0 < ratio <= 1:
        raise ValueError("share must satisfy 0 < share <= 1.0")
    return ratio


def meal_share(meal):
    if "servings" in meal and "my_share" in meal:
        raise ValueError("Use servings or my_share, not both")
    if "servings" in meal:
        count = meal["servings"]
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError("servings must be a positive whole number")
        return 1.0 / count, "servings"
    if "my_share" in meal:
        return share_ratio(meal["my_share"]), "my_share"
    return 1.0, "default"


def with_meal_share(meal, servings=None, my_share=None):
    result = deepcopy(meal)
    if servings is not None and my_share is not None:
        raise ValueError("Use servings or my_share, not both")
    if servings is not None or my_share is not None:
        result.pop("servings", None)
        result.pop("my_share", None)
        result["servings" if servings is not None else "my_share"] = servings if servings is not None else my_share
    meal_share(result)
    return result


def apply_meal_shares(meal):
    """Convert whole-dish weights once; oil is a personal per-event allowance."""
    result = deepcopy(meal)
    default, origin = meal_share(result)
    for item in result.get("items", []):
        ratio = share_ratio(item["share_ratio"]) if "share_ratio" in item else default
        if item.get("item_role") == "cooking_oil" or item.get("zero_accounting_reason"):
            continue
        existing = item.get("sharing")
        if existing is not None:
            if not isinstance(existing, dict):
                raise ValueError("sharing must be an object")
            recorded = share_ratio(existing.get("share_ratio"))
            interval(existing.get("original_amount_g"))
            nonblank(existing.get("source"), "sharing.source")
            if recorded != ratio:
                raise ValueError("Already apportioned food: supply original whole-dish weights to change the share")
            continue  # Reprocessing, repeats and portion corrections keep consumed weights.
        if origin == "default" and "share_ratio" not in item:
            continue
        low, high = interval(item.get("amount_g"))
        item["sharing"] = {"original_amount_g": deepcopy(item["amount_g"]), "share_ratio": ratio,
                           "source": "item" if "share_ratio" in item else origin}
        item["amount_g"] = low * ratio if low == high else {"low": low * ratio, "high": high * ratio}
        note = f"Whole-dish edible weight {low:g}–{high:g}g × personal share {ratio:g}; estimated, not measured."
        item["estimate_basis"] = (item.get("estimate_basis", "") + " " + note).strip()
    return result


def normalize_custom_food(food):
    """Preserve a user label's basis and unknowns; calculate only supported mass conversions."""
    if not isinstance(food, dict):
        raise ValueError("Custom food must be an object")
    result = deepcopy(food)
    result["name"] = nonblank(food.get("name"), "food.name").strip()
    result["brand"] = food.get("brand", "").strip() if isinstance(food.get("brand", ""), str) else None
    if result["brand"] is None:
        raise ValueError("food.brand must be a string")
    aliases = food.get("aliases", [])
    string_list(aliases, "food.aliases")
    result["aliases"] = [alias.strip() for alias in aliases]
    string_list(result["aliases"], "food.aliases")
    if food.get("source", "user_label") != "user_label":
        raise ValueError("Custom foods require source=user_label")
    result["source"] = "user_label"
    iso_day(food.get("recorded_date"))
    basis = food.get("basis", "per_serving_g" if food.get("per_serving_g") is not None else "per_100g")
    if basis not in {"per_100g", "per_serving_g"}:
        raise ValueError("Label basis must be per_100g or per_serving_g; mL needs a supported density")
    serving = food.get("per_serving_g")
    if serving is not None:
        serving = number(serving)
        if serving <= 0:
            raise ValueError("per_serving_g must be positive")
    if basis == "per_serving_g" and serving is None:
        raise ValueError("per_serving_g requires a positive serving mass in grams")
    # per_100g labels may retain a known pack/serving mass for later count-based logging.
    result.update(basis=basis, per_serving_g=serving)
    values = food.get("nutrients")
    if not isinstance(values, dict) or set(values) - NUTRIENTS.keys():
        raise ValueError("food.nutrients must map canonical nutrient keys to label values or null")
    if not any(value is not None for value in values.values()):
        raise ValueError("At least one supported label nutrient is required")
    keys = ("energy_kcal", "protein_g", "fat_g", "fiber_g", "vitamin_c_mg",
            "carbs_available_g" if "carbs_available_g" in values and "carbs_total_g" not in values else "carbs_total_g")
    result["nutrients"] = {key: deepcopy(values.get(key)) for key in dict.fromkeys((*keys, *values))}
    normalized = {}
    divisor = serving if basis == "per_serving_g" else 100.0
    factor = number(100.0 / divisor)
    for key, value in result["nutrients"].items():
        if value is None:
            normalized[key] = None
        else:
            low, high = interval(value)
            normalized[key] = low * factor if low == high else {"low": low * factor, "high": high * factor}
            interval(normalized[key])
    result["nutrients_per_100g"] = normalized
    return result


def custom_food_names(food):
    return [food["name"], *food.get("aliases", []), (food.get("brand", "") + " " + food["name"]).strip()]


def resolve_food_composition(item, foods):
    """Exact personal-cache matches beat a supplied generic/FDC fallback; never fuzzy-substitute."""
    result = deepcopy(item)
    if item.get("zero_accounting_reason") or item.get("item_role") == "cooking_oil":
        return result
    if item.get("custom_food_snapshot") is True:
        return result  # A saved intake/preset must not drift when the cache changes.
    identifier = item.get("custom_food_id")
    query = nonblank(item.get("food_query", item.get("name", identifier)), "food query").strip().casefold()
    brand = item.get("brand")
    if brand is not None:
        brand = nonblank(brand, "food brand").strip().casefold()
    matches = [food for food in foods if (food["id"] == identifier if identifier is not None else
               query in [name.casefold() for name in custom_food_names(food)]
               and (brand is None or food.get("brand", "").casefold() == brand))]
    if len(matches) > 1:
        raise ValueError("Ambiguous personal food match; choose a custom_food_id or specify brand")
    if not matches:
        if identifier is not None or "food_query" in item:
            raise ValueError("Personal food not found; search the cache or supply a confirmed composition source")
        return result
    food = normalize_custom_food(matches[0])
    if item.get("weight_basis", "as_sold") != "as_sold":
        if identifier is None and "food_query" not in item:
            return result  # A packaged label is not a raw/cooked composition match.
        raise ValueError("Personal packaged-food labels require weight_basis=as_sold")
    if "serving_count" in item:
        count = number(item["serving_count"])
        if count <= 0 or food["per_serving_g"] is None:
            raise ValueError("serving_count requires a positive count and cached per_serving_g")
        if "amount_g" in item:
            raise ValueError("Use amount_g or serving_count, not both")
        result["amount_g"] = count * food["per_serving_g"]
        result["estimate_basis"] = f"{count:g} labelled serving(s) × {food['per_serving_g']:g}g per serving."
    # Keep individually sourced proxy values for fields genuinely omitted on a label.
    fallback = deepcopy(item.get("nutrients_per_100g", {}))
    for preferred, other in (("carbs_total_g", "carbs_available_g"), ("carbs_available_g", "carbs_total_g")):
        if food["nutrients_per_100g"].get(preferred) is not None and food["nutrients_per_100g"].get(other) is None:
            fallback.pop(other, None)  # A generic series must not displace the label's definition.
    result["nutrients_per_100g"] = {**fallback, **{key: value for key, value in food["nutrients_per_100g"].items() if value is not None}}
    for key, value in food["nutrients_per_100g"].items():
        result["nutrients_per_100g"].setdefault(key, value)
    proxies = [key for key, value in fallback.items() if value is not None and food["nutrients_per_100g"].get(key) is None]
    if proxies:
        source = item.get("source")
        if not isinstance(source, dict):
            raise ValueError("Composition proxies for omitted label fields require their own source")
        for key in ("label", "locator"):
            nonblank(source.get(key), "proxy source." + key)
        iso_day(source.get("accessed_date"))
        if source.get("weight_basis") != "as_sold":
            raise ValueError("Label proxy and food weight bases differ")
        result["composition_proxies"] = {"nutrients": proxies, "source": deepcopy(item.get("source"))}
    result.update(name=item.get("name") or food["name"], weight_basis="as_sold", custom_food_id=food["id"],
                  custom_food_snapshot=True, label_recorded_date=food["recorded_date"],
                  source={"label": "个人标签缓存 / Personal label cache: " + (food["brand"] + " " + food["name"]).strip(),
                          "kind": "personal_label_cache", "origin": "user_label", "locator": "custom_food:" + food["id"],
                          "accessed_date": food["recorded_date"], "weight_basis": "as_sold"})
    return result


def apply_cooking_oil_policy(meal):
    """Apply an explicit host observation once per event, never per dish."""
    result = deepcopy(meal)
    if "cooking_oil_visible" not in result:
        return result  # Older records remain readable until deliberately reviewed.
    if not isinstance(result["cooking_oil_visible"], bool):
        raise ValueError("cooking_oil_visible must be boolean")
    if not isinstance(result.get("preserve_cooking_oil", False), bool):
        raise ValueError("preserve_cooking_oil must be boolean")
    if result["cooking_oil_visible"] and result.get("preserve_cooking_oil"):
        oils = [item for item in result.get("items", []) if item.get("item_role") == "cooking_oil"]
        if len(oils) != 1:
            raise ValueError("Preserving recorded cooking oil requires exactly one oil item")
        return result  # Reuse/corrections retain the recorded portion and proxy.
    result["items"] = [item for item in result.get("items", []) if item.get("item_role") != "cooking_oil"]
    if result["cooking_oil_visible"]:
        result["items"].append({
            "name": "烹调油 / Cooking oil (15g convention)",
            "contribution_group": "烹调油 / Cooking oil",
            "item_role": "cooking_oil", "amount_g": 15,
            "quantity_reliable": False,
            "estimate_basis": "可见用油，整餐按15g计一次；用户约定估算，并非测得吸油量。 / Visible oil: 15g for the entire meal, not measured absorption.",
            "weight_basis": "as_sold",
            "source": {"label": "USDA SR28 NDB04044 soybean oil, generic cooking-oil proxy",
                       "locator": "https://www.ars.usda.gov/ARSUserFiles/80400535/Data/SR/SR28/reports/sr28fg04.pdf#page=331",
                       "accessed_date": "2026-11-27", "weight_basis": "as_sold"},
            "nutrients_per_100g": {"energy_kcal": 884, "protein_g": 0,
                                   "carbs_total_g": 0, "carbs_available_g": 0,
                                   "fat_g": 100, "fiber_g": 0, "vitamin_c_mg": 0},
        })
    return result


def exclude_unreliable_items(meal):
    """Zero only explicitly eligible foods; ordinary foods need a portion estimate."""
    result = apply_cooking_oil_policy(apply_meal_shares(meal))
    included = []
    for item in result.get("items", []):
        zero_reason = item.get("zero_accounting_reason")
        if zero_reason is not None:
            if zero_reason not in {"condiment", "unidentified", "negligible"}:
                raise ValueError("Unsupported zero_accounting_reason")
            result.setdefault("excluded_items", []).append({
                "name": item.get("name"),
                "reason": item.get("zero_accounting_note") or {
                    "condiment": "调味类，按用户规则以0记账",
                    "unidentified": "询问后仍无法识别，按用户规则以0记账",
                    "negligible": "少量可忽略的配料，按用户规则以0记账",
                }[zero_reason],
                "clarification": "unresolved_after_question" if zero_reason == "unidentified" else "user_requested_skip",
            })
        else:
            if item.get("amount_g") is None or (item.get("quantity_reliable") is False and not item.get("estimate_basis")):
                raise ValueError("Ordinary food needs a conventional portion estimate with amount_g and estimate_basis; missing weight must not become zero")
            included.append(item)
    result["items"] = included
    return result


def validate_meal(meal):
    if not isinstance(meal, dict):
        raise ValueError("Meal must be an object")
    meal_share(meal)
    nonblank(meal.get("meal_id"), "meal_id")
    iso_day(meal.get("date"))
    if meal.get("time_precision") == "date_only" and meal.get("eaten_at") is None:
        pass  # Historical intake may have a known day but no defensible meal time.
    else:
        when = datetime.fromisoformat(nonblank(meal.get("eaten_at"), "eaten_at"))
        if when.utcoffset() is None or "T" not in meal["eaten_at"]:
            raise ValueError("eaten_at requires local time and explicit UTC offset")
        if when.date().isoformat() != meal["date"]:
            raise ValueError("date must match the local date in eaten_at")
    if meal.get("meal_type", "pending") not in {"breakfast", "lunch", "dinner", "snack", "pending"}:
        raise ValueError("Unsupported meal_type")
    if "cooking_oil_visible" in meal and not isinstance(meal["cooking_oil_visible"], bool):
        raise ValueError("cooking_oil_visible must be boolean")
    if meal.get("is_main_meal") is not None and not isinstance(meal["is_main_meal"], bool):
        raise ValueError("is_main_meal must be true, false or null")
    if meal.get("meal_type") == "snack" and meal.get("is_main_meal") is True:
        raise ValueError("A snack cannot occupy a main-meal slot")
    if meal.get("meal_type") in {"breakfast", "lunch", "dinner"} and meal.get("is_main_meal") is not True:
        raise ValueError("A named main meal requires is_main_meal=true")
    unknown = meal.get("unquantified_items", [])
    if not isinstance(unknown, list):
        raise ValueError("unquantified_items must be a list")
    for component in unknown:
        nonblank(component.get("name"), "unquantified_items.name")
        keys = component.get("nutrients", list(NUTRIENTS))
        string_list(keys, "unquantified_items.nutrients", nonempty=True)
        if set(keys) - NUTRIENTS.keys():
            raise ValueError("Unsupported unquantified nutrient")
    excluded = meal.get("excluded_items", [])
    if not isinstance(excluded, list):
        raise ValueError("excluded_items must be a list")
    for component in excluded:
        nonblank(component.get("name"), "excluded_items.name")
        nonblank(component.get("reason"), "excluded_items.reason")
        if set(component) - {"name", "reason", "clarification"}:
            raise ValueError("Unquantified excluded food may contain only name, reason and clarification; no grams or nutrient values")
        if component.get("clarification") not in {"unresolved_after_question", "user_cannot_identify", "user_requested_skip", "quantity_unreliable"}:
            raise ValueError("Excluded food requires a clarification outcome or explicit user skip")
    string_list(meal.get("evidence_ids"), "evidence_ids", nonempty=True)
    string_list(meal.get("assumptions"), "assumptions")
    if "demo" in meal and not isinstance(meal["demo"], bool):
        raise ValueError("demo must be boolean")
    items = meal.get("items")
    if not isinstance(items, list) or (not items and not excluded):
        raise ValueError("Food items or explicitly excluded items required")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Food item must be an object")
        if "share_ratio" in item:
            share_ratio(item["share_ratio"])
        nonblank(item.get("name"), "name")
        if "contribution_group" in item:
            nonblank(item["contribution_group"], "contribution_group")
        if item.get("quantity_reliable") is False and not item.get("estimate_basis"):
            raise ValueError("Unreliable quantity needs an explicit conventional estimate_basis, not zero accounting")
        if "quantity_reliable" in item and not isinstance(item["quantity_reliable"], bool):
            raise ValueError("quantity_reliable must be boolean")
        if "estimate_basis" in item:
            nonblank(item["estimate_basis"], "estimate_basis")
        interval(item.get("amount_g"))
        if item.get("weight_basis") not in BASES:
            raise ValueError("weight_basis must be raw, cooked or as_sold")
        source = item.get("source")
        if not isinstance(source, dict):
            raise ValueError("Food composition source required")
        for key in ("label", "locator"):
            nonblank(source.get(key), f"source.{key}")
        iso_day(source.get("accessed_date"))
        if source.get("weight_basis") != item["weight_basis"]:
            raise ValueError("Food and source weight bases differ")
        values = item.get("nutrients_per_100g")
        if not isinstance(values, dict):
            raise ValueError("nutrients_per_100g must be an object")
        if set(values) - NUTRIENTS.keys():
            raise ValueError(f"Unsupported nutrient keys: {sorted(set(values) - NUTRIENTS.keys())}")
        for value in values.values():
            if value is not None:
                interval(value)
    return meal


def summarize(meals):
    meals = [apply_meal_shares(meal) for meal in meals]
    for meal in meals:
        validate_meal(meal)
    items = [item for meal in meals for item in meal["items"]]
    unknown = [u for meal in meals for u in meal.get("unquantified_items", [])]
    excluded = [u for meal in meals for u in meal.get("excluded_items", [])]
    result = {"meal_count": len(meals), "item_count": len(items) + len(unknown),
              "demo": any(m.get("demo", False) for m in meals), "nutrients": {},
              "excluded_items": excluded, "measurement_scope": "estimated_foods_only" if excluded else "recorded_foods",
              "accounting_policy": "unknown_as_zero",
              "portion_shares": [{"meal_id": meal["meal_id"], "food": item["name"],
                                  **deepcopy(item["sharing"]), "personal_amount_g": deepcopy(item["amount_g"])}
                                 for meal in meals for item in meal["items"] if "sharing" in item]}
    for nutrient in NUTRIENTS:
        low = high = 0.0
        known = 0
        missing = []
        contributions = {}
        for item in items:
            grams_low, grams_high = interval(item["amount_g"])
            value = item["nutrients_per_100g"].get(nutrient)
            if grams_high == 0:
                known += 1
            elif value is not None:
                value_low, value_high = interval(value)
                low += grams_low * value_low / 100
                high += grams_high * value_high / 100
                if grams_high * value_high > 0:
                    name = item.get("contribution_group", item["name"])
                    group = contributions.setdefault(name, {"name": name, "low": 0.0, "high": 0.0})
                    group["low"] += grams_low * value_low / 100
                    group["high"] += grams_high * value_high / 100
                known += 1
            else:
                missing.append(item["name"])
        total = len(items) + sum(nutrient in u.get("nutrients", NUTRIENTS) for u in unknown)
        missing.extend(u["name"] for u in unknown if nutrient in u.get("nutrients", NUTRIENTS))
        result["nutrients"][nutrient] = {
            "known_subtotal": {"low": low, "high": high},
            "known_items": known, "total_items": total,
            "complete": bool(items) and known == total,
            "missing_items": list(dict.fromkeys(missing)),
            "accounting_total": {"low": low, "high": high},
            "food_contributions": sorted(contributions.values(), key=lambda item: item["high"], reverse=True),
            "accounting_complete": True,
            "accounting_item_count": total + len(excluded),
            "zero_filled_count": total - known + len(excluded),
            "zero_fills": [{"item": name, "value": 0} for name in
                           missing + [component["name"] for component in excluded]],
        }
    return result


def validate_targets(targets):
    if not isinstance(targets, dict) or set(targets) - NUTRIENTS.keys():
        raise ValueError("Targets must map supported nutrient keys to reference objects")
    for key, goal in targets.items():
        if not isinstance(goal, dict):
            raise ValueError("Each reference must be an object")
        if goal.get("kind") not in {"reference", "range", "limit"}:
            raise ValueError("Reference kind must be reference, range or limit")
        if key == "sodium_mg" and goal["kind"] != "limit":
            raise ValueError("Display sodium as a limit, not an achievement goal")
        low, high = interval(goal.get("value"))
        if low <= 0:
            raise ValueError("Reference values must be positive")
        if goal["kind"] != "range" and low != high:
            raise ValueError("Only range references accept different endpoints")
        for field in ("source", "population", "reference_type"):
            nonblank(goal.get(field), field)
        iso_day(goal.get("review_date"))
    return targets


def core_nutrient_keys(summary=None, targets=None):
    """One shared carbohydrate selection for progress views and remaining gaps."""
    nutrients = summary["nutrients"] if summary is not None else {}
    has_total = nutrients.get("carbs_total_g", {}).get("known_items", 0)
    has_available = nutrients.get("carbs_available_g", {}).get("known_items", 0)
    available_reference = "carbs_available_g" in (targets or {}) and "carbs_total_g" not in (targets or {})
    carb = "carbs_available_g" if not has_total and (has_available or available_reference) else "carbs_total_g"
    return ("energy_kcal", "protein_g", carb, "fat_g", "fiber_g", "vitamin_c_mg")


def remaining_gaps(summary, targets=None):
    """Nonnegative interval differences; accounting gaps are not food prescriptions."""
    targets = validate_targets(targets or {})
    result = {key: None for key in core_nutrient_keys(summary, targets)}
    if summary is None:
        return result  # A missing local day is not an empty day with zero intake.
    for key in result:
        goal = targets.get(key)
        if goal is None:
            continue
        entry = summary["nutrients"][key]
        low, high = interval(entry.get("accounting_total", entry["known_subtotal"]))
        lower, upper = interval(goal["value"])
        distance = lambda bound: {"low": max(0.0, bound - high), "high": max(0.0, bound - low)}
        if goal["kind"] == "limit":
            status = "at_or_above_limit" if low >= upper else "below_limit" if high < upper else "may_reach_limit"
        else:
            status = ("below_reference" if high < lower else "above_reference" if low > upper
                      else "within_reference" if low >= lower and high <= upper else "overlaps_reference")
        result[key] = {
            "unit": NUTRIENTS[key][2], "reference_kind": goal["kind"],
            "reference": {"low": lower, "high": upper}, "intake": {"low": low, "high": high},
            "to_lower": None if goal["kind"] == "limit" else distance(lower),
            "to_upper": None if goal["kind"] == "limit" else distance(upper),
            "remaining_allowance": distance(upper) if goal["kind"] == "limit" else None,
            "excess_over_upper": {"low": max(0.0, low - upper), "high": max(0.0, high - upper)},
            "status": status, "basis": "accounting_total",
            "raw_component_complete": entry["complete"],
            "nutrient_data_complete": entry["complete"] and not entry.get("zero_filled_count", 0),
            "zero_filled_count": entry.get("zero_filled_count", 0),
            "missing_items": deepcopy(entry.get("missing_items", [])),
            "zero_fills": deepcopy(entry.get("zero_fills", [])),
            "recorded_meal_count": summary["meal_count"], "day_logging_confirmed": bool(summary.get("day_complete", False)),
            "source": goal["source"], "reference_type": goal["reference_type"],
            "interpretation": "Accounting comparison of recorded intake, not a prescribed amount to eat or a deficiency diagnosis.",
        }
    return result


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def load_store(path):
    if not Path(path).exists():
        return {"schema_version": 1, "meals": []}
    value = read_json(path)
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError("Unsupported ledger schema")
    if not isinstance(value.get("meals"), list):
        raise ValueError("Ledger meals must be a list")
    ids, evidence = set(), set()
    for meal in value["meals"]:
        validate_meal(meal)
        if meal["meal_id"] in ids or evidence.intersection(meal["evidence_ids"]):
            raise ValueError("Ledger has duplicate meal/evidence IDs")
        ids.add(meal["meal_id"])
        evidence.update(meal["evidence_ids"])
    return value


@contextmanager
def ledger_lock(path):
    """Serialize cooperating writers; a stale lock requires manual inspection."""
    lock = Path(str(path) + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = lock.open("x", encoding="utf-8")
    except FileExistsError:
        raise ValueError("Ledger is locked; inspect its writer before retrying") from None
    try:
        handle.write(str(os.getpid()))
        handle.close()
        yield
    finally:
        handle.close()
        lock.unlink()


def atomic_write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def record(path, meal, replace=False):
    meal = exclude_unreliable_items(meal)
    validate_meal(meal)
    with ledger_lock(path):
        ledger = load_store(path)
        existing = next((i for i, m in enumerate(ledger["meals"])
                         if m["meal_id"] == meal["meal_id"]), None)
        if existing is not None and not replace:
            raise ValueError("Meal ID already exists; use --replace for a correction")
        if existing is None and replace:
            raise ValueError("Cannot replace a meal ID that does not exist")
        for previous in ledger["meals"]:
            if previous["meal_id"] != meal["meal_id"] and set(previous["evidence_ids"]) & set(meal["evidence_ids"]):
                raise ValueError("Evidence already belongs to another meal")
        if existing is None:
            ledger["meals"].append(meal)
        else:
            ledger["meals"][existing] = meal
        atomic_write(path, ledger)
    return ledger


def numeric_text(value, key):
    # Preserve small nonzero micronutrient values instead of displaying a false 0.
    if value == 0:
        return "0"
    digits = 0 if key.endswith("_kcal") else 1
    if value < 10 ** -digits:
        return f"{value:.2g}"
    return f"{value:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{value:.0f}"


def range_text(low, high, key):
    a, b = numeric_text(low, key), numeric_text(high, key)
    return a if a == b else f"{a}–{b}"


def markdown(summary, targets=None, lang="zh", title=""):
    from presentation import render_markdown
    return render_markdown(summary, targets, lang, title)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    analyze = sub.add_parser("analyze", help="Calculate one meal without persistence")
    analyze.add_argument("meal")
    save = sub.add_parser("record", help="Save an explicitly requested local meal record")
    save.add_argument("meal")
    save.add_argument("--store", required=True)
    save.add_argument("--replace", action="store_true")
    for command in (analyze, save):
        group = command.add_mutually_exclusive_group()
        group.add_argument("--servings", type=int, help="People sharing whole-dish weights equally")
        group.add_argument("--my-share", type=float, help="Personal share of whole dishes, 0 < share <= 1")
    report = sub.add_parser("report", help="Summarize the selected local meal date")
    report.add_argument("--store", required=True)
    report.add_argument("--date", required=True)
    report.add_argument("--targets")
    report.add_argument("--day-complete", action="store_true", help="Only after user confirms all meals logged")
    for command in (analyze, report):
        command.add_argument("--lang", choices=("zh", "en"), default="zh")
        command.add_argument("--format", choices=("markdown", "html", "json"), default="markdown")
    args = parser.parse_args()
    try:
        if args.command == "record":
            meal = with_meal_share(read_json(args.meal), args.servings, args.my_share)
            record(args.store, meal, args.replace)
            print(json.dumps({"saved": meal["meal_id"], "replaced": args.replace}))
            return
        if args.command == "analyze":
            summary = summarize([exclude_unreliable_items(with_meal_share(read_json(args.meal), args.servings, args.my_share))])
            targets, title = {}, ""
        else:
            iso_day(args.date)
            meals = [m for m in load_store(args.store)["meals"] if m["date"] == args.date]
            summary = summarize(meals)
            summary["date"] = args.date
            summary["day_complete"] = args.day_complete
            targets = validate_targets(read_json(args.targets)) if args.targets else {}
            summary["references"] = targets
            if args.lang == "zh":
                title = args.date + (" · 用户已确认全天记录" if args.day_complete else " · 今日已记录")
            else:
                title = args.date + (" · Full day confirmed by user" if args.day_complete else " · Recorded so far")
        if args.format == "html":
            from presentation import render_html
            print(render_html(summary, targets, args.lang, title))
        else:
            print(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) if args.format == "json"
                  else markdown(summary, targets, args.lang, title))
    except (ValueError, OSError, TypeError, KeyError) as error:
        parser.exit(2, f"Error: {error}\n")


if __name__ == "__main__":
    main()
