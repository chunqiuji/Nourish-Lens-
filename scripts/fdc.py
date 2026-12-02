#!/usr/bin/env python3
"""Explicit USDA FDC lookup; sends food terms/IDs, never meal photos or profiles."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

from nutrition import NUTRIENTS, number


BASE_URL = "https://api.nal.usda.gov/fdc/v1"
IDS = {
    "protein_g": 1003, "carbs_total_g": 1005, "fat_g": 1004, "fiber_g": 1079,
    "sodium_mg": 1093, "potassium_mg": 1092, "calcium_mg": 1087,
    "iron_mg": 1089, "zinc_mg": 1095, "vitamin_c_mg": 1162,
    "vitamin_d_ug": 1114, "vitamin_b12_ug": 1178,
}


def convert(value, source_unit, target_unit):
    source_unit = str(source_unit).strip().lower().replace("μ", "u").replace("µ", "u")
    target_unit = target_unit.lower().replace("μ", "u").replace("µ", "u")
    value = number(value)
    if target_unit == "kcal":
        if source_unit == "kj":
            return value / 4.184
        if source_unit == "kcal":
            return value
    else:
        scales = {"g": 1.0, "mg": 0.001, "ug": 0.000001}
        if source_unit in scales and target_unit in scales:
            return value * scales[source_unit] / scales[target_unit]
    raise ValueError(f"Incompatible nutrient units: {source_unit} -> {target_unit}")


def normalize(food):
    if not isinstance(food, dict) or not isinstance(food.get("fdcId"), int):
        raise ValueError("A full FDC food record with numeric fdcId is required")
    raw = food.get("foodNutrients")
    if not isinstance(raw, list):
        raise ValueError("Full-detail foodNutrients required; labels/search results are not accepted")
    by_id = {}
    for item in raw:
        nutrient = item.get("nutrient")
        if not isinstance(nutrient, dict) or "id" not in nutrient:
            raise ValueError("Expected full-detail nutrient objects, not abridged results")
        if item.get("amount") is not None:
            nid = nutrient["id"]
            if nid in by_id:
                raise ValueError(f"Duplicate nutrient ID: {nid}")
            by_id[nid] = (item["amount"], nutrient.get("unitName"))
    values = {key: None for key in NUTRIENTS}
    for key, nid in IDS.items():
        if nid in by_id:
            values[key] = convert(*by_id[nid], NUTRIENTS[key][2])
    energy_id = next((nid for nid in (2048, 1008, 2047) if nid in by_id), None)
    if energy_id is not None:
        values["energy_kcal"] = convert(*by_id[energy_id], "kcal")
    return {
        "name": food.get("description", "Unnamed FDC food"),
        "data_type": food.get("dataType"),
        "source": {
            "label": "USDA FoodData Central",
            "locator": f"https://fdc.nal.usda.gov/food-details/{food['fdcId']}/nutrients",
            "record_id": food["fdcId"],
            "accessed_date": datetime.now(timezone.utc).date().isoformat(),
        },
        "nutrients_per_100g": values,
        "energy_nutrient_id": energy_id,
        "next_step": "Verify the food/preparation match; add amount_g and matching item/source weight_basis. Offline fixture dates indicate normalization time, not network retrieval.",
    }


def request(endpoint, params):
    key = os.environ.get("FDC_API_KEY")
    if not key:
        raise ValueError("Set FDC_API_KEY in the environment; do not put keys in files or command arguments")
    query = urllib.parse.urlencode({**params, "api_key": key})
    req = urllib.request.Request(f"{BASE_URL}/{endpoint}?{query}", headers={"User-Agent": "NourishLens/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise ValueError(f"FDC HTTP {error.code}; check access, record ID or rate limits") from None
    except urllib.error.URLError:
        # The exception URL may contain the API key: never print it.
        raise ValueError("FDC network request failed; check connectivity and try later") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    search = sub.add_parser("search")
    search.add_argument("query")
    fetch = sub.add_parser("food")
    fetch.add_argument("fdc_id", type=int)
    offline = sub.add_parser("normalize", help="Normalize a saved full-detail record without a network request")
    offline.add_argument("input")
    args = parser.parse_args()
    try:
        if args.command == "search":
            raw = request("foods/search", {"query": args.query, "pageSize": 5})
            result = [{k: row.get(k) for k in ("fdcId", "description", "dataType", "brandOwner", "gtinUpc")}
                      for row in raw.get("foods", [])]
        else:
            raw = (json.loads(Path(args.input).read_text(encoding="utf-8-sig")) if args.command == "normalize"
                   else request(f"food/{args.fdc_id}", {"format": "full"}))
            result = normalize(raw)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError, TypeError, KeyError) as error:
        parser.exit(2, f"Error: {error}\n")


if __name__ == "__main__":
    main()
