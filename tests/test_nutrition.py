"""Observable arithmetic, data-quality, persistence and adapter invariants."""

from copy import deepcopy
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import nutrition as n
import fdc
from presentation import nutrient_views


def meal():
    return n.read_json(ROOT / "examples" / "meal.demo.json")


def reference(kind="reference", value=25):
    return {"kind": kind, "value": value, "source": "Synthetic test reference",
            "population": "Test only", "reference_type": "Test", "review_date": "2026-11-27"}


class CalculationTests(unittest.TestCase):
    def test_portion_and_composition_intervals_multiply_and_sum(self):
        result = n.summarize([meal()])["nutrients"]
        self.assertAlmostEqual(result["energy_kcal"]["known_subtotal"]["low"], 194.2)
        self.assertAlmostEqual(result["energy_kcal"]["known_subtotal"]["high"], 299.6)
        self.assertAlmostEqual(result["vitamin_c_mg"]["known_subtotal"]["low"], 21.2)
        self.assertAlmostEqual(result["vitamin_c_mg"]["known_subtotal"]["high"], 61.6)
        self.assertTrue(result["energy_kcal"]["complete"])
        self.assertFalse(result["vitamin_c_mg"]["complete"])

    def test_raw_unknown_is_retained_while_accounting_is_zero_filled(self):
        result = n.summarize([meal()])
        self.assertEqual(result["nutrients"]["vitamin_d_ug"]["known_items"], 0)
        view = next(v for v in nutrient_views(result, {"iron_mg": reference(value=18)}, "en") if v["key"] == "iron_mg")
        self.assertEqual(view["zero_filled_count"],2)
        self.assertAlmostEqual(view["percent_low"],3.6/18*100)
        self.assertAlmostEqual(view["percent_high"],4.8/18*100)
        self.assertFalse(result["nutrients"]["iron_mg"]["complete"])
        self.assertTrue(result["nutrients"]["iron_mg"]["accounting_complete"])

    def test_total_and_available_carbohydrate_remain_separate(self):
        data = meal()
        data["items"][1]["nutrients_per_100g"]["carbs_available_g"] = 5
        del data["items"][1]["nutrients_per_100g"]["carbs_total_g"]
        result = n.summarize([data])["nutrients"]
        self.assertFalse(result["carbs_total_g"]["complete"])
        self.assertFalse(result["carbs_available_g"]["complete"])
        self.assertAlmostEqual(result["carbs_available_g"]["known_subtotal"]["low"], 4)

    def test_raw_cooked_mismatch_rejected(self):
        data = meal()
        data["items"][0]["source"]["weight_basis"] = "raw"
        with self.assertRaisesRegex(ValueError, "bases differ"):
            n.summarize([data])

    def test_reject_invalid_numeric_intervals(self):
        for value in (-1, float("nan"), float("inf"), True, {"low": 10, "high": 2}, "100"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                n.interval(value)

    def test_local_date_is_not_utc_date(self):
        data = meal()
        data["eaten_at"] = "2026-11-27T23:45:00-08:00"
        self.assertEqual(n.validate_meal(data)["date"], "2026-11-27")
        data["date"] = "2026-11-28"
        with self.assertRaisesRegex(ValueError, "local date"):
            n.validate_meal(data)

    def test_naive_timestamp_rejected(self):
        data = meal()
        data["eaten_at"] = "2026-11-27T12:30:00"
        with self.assertRaisesRegex(ValueError, "UTC offset"):
            n.validate_meal(data)

    def test_empty_day_and_zero_weight(self):
        self.assertFalse(n.summarize([])["nutrients"]["energy_kcal"]["complete"])
        data = meal()
        for item in data["items"]:
            item["amount_g"] = 0
        result = n.summarize([data])["nutrients"]["vitamin_d_ug"]
        self.assertTrue(result["complete"])
        self.assertEqual(result["known_subtotal"], {"low": 0, "high": 0})

    def test_limits_not_rewarded_and_percentages_not_clamped(self):
        data = meal()
        target = {"sodium_mg": reference("limit", 10)}
        view = next(v for v in nutrient_views(n.summarize([data]), target, "en") if v["key"] == "sodium_mg")
        self.assertIn("Limit used 264–392%", view["status"])
        self.assertNotIn("achieved", view["status"].lower())

    def test_reference_requires_provenance_and_positive_value(self):
        for target in ({"fiber_g": {"kind": "reference", "value": 25}},
                       {"fiber_g": reference(value=0)},
                       {"sodium_mg": reference(value=2000)}):
            with self.subTest(target=target), self.assertRaises(ValueError):
                n.validate_targets(target)

    def test_small_nonzero_value_not_rounded_to_zero(self):
        self.assertNotEqual(n.numeric_text(0.006, "vitamin_b12_ug"), "0")


class SharedDishTests(unittest.TestCase):
    def shared(self):
        data = meal()
        data["items"] = [deepcopy(data["items"][0]), deepcopy(data["items"][0])]
        for item in data["items"]:
            item.update(amount_g=400, nutrients_per_100g={"energy_kcal":100,"protein_g":10,
                        "carbs_total_g":12,"fat_g":3,"fiber_g":2,"vitamin_c_mg":20})
        return data

    def test_servings_and_personal_share_match_all_core_nutrients(self):
        original = self.shared()
        baseline = n.summarize([original])["nutrients"]
        for options in ({"servings":4}, {"my_share":0.25}):
            data = n.exclude_unreliable_items({**original, **options})
            summary = n.summarize([data])
            for key in n.core_nutrient_keys(summary):
                self.assertAlmostEqual(summary["nutrients"][key]["accounting_total"]["low"],
                                       baseline[key]["accounting_total"]["low"]/4)
            self.assertEqual(data["items"][0]["sharing"]["original_amount_g"],400)
            self.assertEqual(summary["portion_shares"][0]["personal_amount_g"],100)
            self.assertIn("personal share 0.25",data["items"][0]["estimate_basis"])
        self.assertNotIn("sharing",original["items"][0])

    def test_item_override_is_not_multiplied_by_meal_share(self):
        data=self.shared()
        data["servings"]=4
        data["items"][1]["share_ratio"]=0.5
        result=n.exclude_unreliable_items(data)
        self.assertEqual([item["amount_g"] for item in result["items"]],[100,200])
        self.assertEqual(n.summarize([result])["nutrients"]["protein_g"]["accounting_total"],{"low":30,"high":30})
        self.assertEqual(result["items"][1]["sharing"]["source"],"item")

    def test_weight_intervals_and_item_only_shares(self):
        data=self.shared()
        data["items"][0].update(amount_g={"low":300,"high":500},share_ratio=0.5)
        result=n.exclude_unreliable_items(data)
        self.assertEqual(result["items"][0]["amount_g"],{"low":150,"high":250})
        self.assertEqual(result["items"][1]["amount_g"],400)
        self.assertEqual(n.summarize([result])["nutrients"]["energy_kcal"]["accounting_total"],{"low":550,"high":650})

    def test_visible_oil_is_single_unshared_15g_and_normalization_is_idempotent(self):
        data=self.shared()
        data.update(servings=4,cooking_oil_visible=True)
        # Duplicated tagged proxies are normalized to one personal allowance.
        oil=n.apply_cooking_oil_policy(data)["items"][-1]
        data["items"].extend([deepcopy(oil),deepcopy(oil)])
        first=n.exclude_unreliable_items(data)
        again=n.exclude_unreliable_items(first)
        self.assertEqual(first,again)
        oils=[item for item in again["items"] if item.get("item_role")=="cooking_oil"]
        self.assertEqual(len(oils),1)
        self.assertEqual(oils[0]["amount_g"],15)
        self.assertNotIn("sharing",oils[0])
        summary=n.summarize([again])
        self.assertAlmostEqual(summary["nutrients"]["energy_kcal"]["accounting_total"]["low"],200+132.6)
        self.assertEqual(summary["nutrients"]["fat_g"]["accounting_total"],{"low":21,"high":21})

    def test_unseen_oil_and_sauce_zero_rules_are_unchanged(self):
        data=self.shared()
        data.update(my_share=0.25,cooking_oil_visible=False)
        data["items"].append({"name":"Sauce","zero_accounting_reason":"condiment"})
        result=n.exclude_unreliable_items(data)
        self.assertFalse(any(item.get("item_role")=="cooking_oil" for item in result["items"]))
        summary=n.summarize([result])
        self.assertEqual(summary["nutrients"]["fat_g"]["zero_filled_count"],1)
        self.assertEqual(summary["nutrients"]["energy_kcal"]["accounting_total"],{"low":200,"high":200})

    def test_invalid_shares_and_people_are_rejected(self):
        for ratio in (0,-0.1,1.01,float('nan'),float('inf'),True):
            for level in ("meal","item"):
                data=self.shared()
                if level=="meal": data["my_share"]=ratio
                else: data["items"][0]["share_ratio"]=ratio
                with self.subTest(ratio=ratio,level=level),self.assertRaises(ValueError):
                    n.exclude_unreliable_items(data)
        for count in (0,-1,2.5,True,"4"):
            with self.subTest(count=count),self.assertRaises(ValueError):
                n.exclude_unreliable_items({**self.shared(),"servings":count})
        with self.assertRaisesRegex(ValueError,"not both"):
            n.exclude_unreliable_items({**self.shared(),"servings":4,"my_share":0.25})

    def test_change_to_already_apportioned_input_requires_original_weights(self):
        data=n.exclude_unreliable_items({**self.shared(),"servings":4})
        data["servings"]=2
        with self.assertRaisesRegex(ValueError,"Already apportioned"):
            n.exclude_unreliable_items(data)

    def test_calculation_cli_and_compatibility_record_support_share_flags(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"input.json"
            data=self.shared()
            data["cooking_oil_visible"]=True
            n.atomic_write(path,data)
            for flags in (("--servings","4"),("--my-share","0.25")):
                output=io.StringIO()
                with patch.object(sys,"argv",["nutrition.py","analyze",str(path),*flags,"--format","json"]),redirect_stdout(output):
                    n.main()
                result=json.loads(output.getvalue())
                self.assertEqual(result["portion_shares"][0]["personal_amount_g"],100)
                self.assertAlmostEqual(result["nutrients"]["energy_kcal"]["accounting_total"]["low"],332.6)
            store=Path(folder)/"test-ledger.json"
            with patch.object(sys,"argv",["nutrition.py","record",str(path),"--store",str(store),"--servings","4"]),redirect_stdout(io.StringIO()):
                n.main()
            saved=n.load_store(store)["meals"][0]
            self.assertEqual([item["amount_g"] for item in saved["items"]],[100,100,15])
            with patch.object(sys,"argv",["nutrition.py","analyze",str(path),"--my-share","-0.1"]),redirect_stderr(io.StringIO()),self.assertRaises(SystemExit) as raised:
                n.main()
            self.assertEqual(raised.exception.code,2)


class LabelCompositionTests(unittest.TestCase):
    def label(self,**updates):
        return n.normalize_custom_food({"id":"test-label","name":"燕麦奶","brand":"Example",
               "aliases":["Oat Milk","上次那个燕麦奶"],"per_serving_g":250,
               "nutrients":{"energy_kcal":150,"protein_g":5,"carbs_total_g":20,"fat_g":5,
                            "fiber_g":2},"source":"user_label","recorded_date":"2026-12-02",**updates})

    def test_serving_conversion_preserves_unknowns_and_original_label(self):
        food=self.label()
        self.assertEqual(food["nutrients"]["energy_kcal"],150)
        self.assertEqual(food["nutrients_per_100g"]["energy_kcal"],60)
        self.assertEqual(food["nutrients_per_100g"]["protein_g"],2)
        self.assertIsNone(food["nutrients_per_100g"]["vitamin_c_mg"])
        self.assertEqual(n.normalize_custom_food(food),food)
        per100=self.label(basis="per_100g")
        self.assertEqual(per100["nutrients_per_100g"]["energy_kcal"],150)

    def test_personal_cache_beats_generic_and_fdc_candidate(self):
        label=self.label()
        generic={"name":"oat MILK","amount_g":250,"weight_basis":"as_sold",
                 "source":{"label":"Generic/FDC candidate","locator":"test:generic",
                           "accessed_date":"2026-12-02","weight_basis":"as_sold"},
                 "nutrients_per_100g":{"energy_kcal":999,"protein_g":99,"vitamin_c_mg":3}}
        result=n.resolve_food_composition(generic,[label])
        self.assertEqual(result["nutrients_per_100g"]["energy_kcal"],60)
        self.assertEqual(result["source"]["kind"],"personal_label_cache")
        self.assertEqual(result["source"]["origin"],"user_label")
        self.assertEqual(result["composition_proxies"]["nutrients"],["vitamin_c_mg"])
        self.assertEqual(result["nutrients_per_100g"]["vitamin_c_mg"],3)
        self.assertEqual(generic["nutrients_per_100g"]["energy_kcal"],999)
        self.assertEqual(n.resolve_food_composition({**generic,"name":"different"},[label]),{**generic,"name":"different"})

    def test_id_lookup_serving_count_and_cached_snapshot_do_not_drift(self):
        label=self.label()
        result=n.resolve_food_composition({"custom_food_id":"test-label","serving_count":1},[label])
        self.assertEqual(result["amount_g"],250)
        self.assertEqual(result["name"],"燕麦奶")
        updated=self.label(nutrients={"energy_kcal":999})
        self.assertEqual(n.resolve_food_composition(result,[updated]),result)
        self.assertEqual(n.resolve_food_composition(result,[]),result)

    def test_cached_available_carbohydrate_is_not_displaced_by_generic_total(self):
        label=self.label(nutrients={"energy_kcal":150,"carbs_available_g":20})
        result=n.resolve_food_composition({"name":"Oat Milk","amount_g":250,
                 "nutrients_per_100g":{"energy_kcal":999,"carbs_total_g":99}},[label])
        self.assertNotIn("carbs_total_g",result["nutrients_per_100g"])
        self.assertEqual(result["nutrients_per_100g"]["carbs_available_g"],8)

    def test_no_fuzzy_ambiguous_or_wrong_basis_substitution(self):
        labels=[self.label(),self.label(id="other",brand="Other")]
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            n.resolve_food_composition({"name":"Oat Milk","amount_g":100},labels)
        chosen=n.resolve_food_composition({"name":"Oat Milk","brand":"Other","amount_g":100},labels)
        self.assertEqual(chosen["custom_food_id"],"other")
        with self.assertRaisesRegex(ValueError,"not found"):
            n.resolve_food_composition({"food_query":"oat","amount_g":100},labels)
        cooked={"name":"Oat Milk","amount_g":100,"weight_basis":"cooked"}
        self.assertEqual(n.resolve_food_composition(cooked,[labels[0]]),cooked)
        with self.assertRaisesRegex(ValueError,"as_sold"):
            n.resolve_food_composition({**cooked,"custom_food_id":"test-label"},labels)

    def test_invalid_label_basis_or_values_are_rejected(self):
        for updates in ({"basis":"per_100ml"},{"per_serving_g":0},{"per_serving_g":-10},
                        {"nutrients":{"protein_g":-1}},{"nutrients":{}},{"source":"invented"},
                        {"recorded_date":"yesterday"},{"basis":"per_serving_g","per_serving_g":None}):
            with self.subTest(updates=updates),self.assertRaises(ValueError): self.label(**updates)
        label=self.label()
        for item in ({"custom_food_id":"test-label","serving_count":0},
                     {"custom_food_id":"test-label","serving_count":1,"amount_g":250}):
            with self.assertRaises(ValueError): n.resolve_food_composition(item,[label])


class RemainingGapTests(unittest.TestCase):
    def summary(self, protein=40, amount=None):
        data=meal()
        data["items"]=data["items"][:1]
        data["items"][0]["amount_g"]=amount or {"low":100,"high":125}
        data["items"][0]["nutrients_per_100g"]={"energy_kcal":400,"protein_g":protein,
            "carbs_total_g":50,"fat_g":5,"fiber_g":2,"vitamin_c_mg":10}
        return n.summarize([data])

    def test_reference_and_range_gaps_use_opposite_intake_endpoints(self):
        gaps=n.remaining_gaps(self.summary(),{"protein_g":reference("range",{"low":65,"high":80}),
                                               "energy_kcal":reference(value=1000)})
        protein=gaps["protein_g"]
        self.assertEqual(len(gaps),6)
        self.assertEqual(protein["intake"],{"low":40,"high":50})
        self.assertEqual(protein["to_lower"],{"low":15,"high":25})
        self.assertEqual(protein["to_upper"],{"low":30,"high":40})
        self.assertEqual(protein["status"],"below_reference")
        self.assertEqual(protein["unit"],"g")
        self.assertEqual(gaps["energy_kcal"]["to_lower"],{"low":500,"high":600})
        self.assertIsNone(gaps["fiber_g"])

    def test_exceeding_reference_clamps_gaps_without_losing_excess_state(self):
        gap=n.remaining_gaps(self.summary(protein=100),{"protein_g":reference(value=65)})["protein_g"]
        self.assertEqual(gap["to_lower"],{"low":0,"high":0})
        self.assertEqual(gap["to_upper"],{"low":0,"high":0})
        self.assertEqual(gap["excess_over_upper"],{"low":35,"high":60})
        self.assertEqual(gap["status"],"above_reference")

    def test_overlapping_range_keeps_uncertainty_and_within_range_is_not_an_upper_quota(self):
        target={"protein_g":reference("range",{"low":65,"high":75})}
        gap=n.remaining_gaps(self.summary(amount={"low":100,"high":200}),target)["protein_g"]
        self.assertEqual(gap["status"],"overlaps_reference")
        self.assertEqual(gap["to_lower"],{"low":0,"high":25})
        self.assertEqual(gap["to_upper"],{"low":0,"high":35})
        self.assertEqual(gap["excess_over_upper"],{"low":0,"high":5})
        within=n.remaining_gaps(self.summary(protein=70,amount={"low":100,"high":105}),target)["protein_g"]
        self.assertEqual(within["status"],"within_reference")
        self.assertEqual(within["to_lower"],{"low":0,"high":0})
        self.assertGreater(within["to_upper"]["high"],0)

    def test_missing_references_or_unknown_day_stay_null_and_invalid_zero_is_rejected(self):
        for targets in (None,{}):
            gaps=n.remaining_gaps(self.summary(),targets)
            self.assertEqual(len(gaps),6)
            self.assertTrue(all(value is None for value in gaps.values()))
        gaps=n.remaining_gaps(None,{"energy_kcal":reference(value=2150)})
        self.assertTrue(all(value is None for value in gaps.values()))
        with self.assertRaisesRegex(ValueError,"positive"):
            n.remaining_gaps(self.summary(),{"energy_kcal":reference(value=0)})

    def test_limits_expose_allowance_not_a_supplementation_goal_and_sodium_is_not_a_core_gap(self):
        gaps=n.remaining_gaps(self.summary(),{"fat_g":reference("limit",30),"sodium_mg":reference("limit",1500)})
        fat=gaps["fat_g"]
        self.assertIsNone(fat["to_lower"])
        self.assertIsNone(fat["to_upper"])
        self.assertEqual(fat["remaining_allowance"],{"low":23.75,"high":25})
        self.assertEqual(fat["status"],"below_limit")
        self.assertNotIn("sodium_mg",gaps)
        with self.assertRaisesRegex(ValueError,"limit"):
            n.remaining_gaps(self.summary(),{"sodium_mg":reference(value=1500)})

    def test_missing_components_and_zero_fills_are_not_presented_as_measured_deficits(self):
        data=meal();data["items"]=data["items"][:1]
        data["items"][0]["nutrients_per_100g"]["protein_g"]=None
        data["excluded_items"]=[{"name":"Unknown sauce","reason":"Skipped","clarification":"user_requested_skip"}]
        gap=n.remaining_gaps(n.summarize([data]),{"protein_g":reference(value=65)})["protein_g"]
        self.assertEqual(gap["to_lower"],{"low":65,"high":65})
        self.assertFalse(gap["raw_component_complete"])
        self.assertFalse(gap["nutrient_data_complete"])
        self.assertEqual(gap["zero_filled_count"],2)
        self.assertFalse(gap["day_logging_confirmed"])
        self.assertIn(data["items"][0]["name"],gap["missing_items"])

    def test_carbohydrate_gap_matches_display_definition_without_cross_reference_fallback(self):
        data=meal();data["items"]=data["items"][:1]
        values=data["items"][0]["nutrients_per_100g"]
        values["carbs_available_g"]=values.pop("carbs_total_g")
        summary=n.summarize([data])
        gaps=n.remaining_gaps(summary,{"carbs_total_g":reference(value=300)})
        self.assertIn("carbs_available_g",gaps)
        self.assertNotIn("carbs_total_g",gaps)
        self.assertIsNone(gaps["carbs_available_g"])
        from presentation import dashboard_views
        self.assertEqual(list(gaps),[view["key"] for view in dashboard_views(summary)])


class OilAndContributionTests(unittest.TestCase):
    def test_visible_oil_adds_one_meal_allowance_and_is_idempotent(self):
        original = meal()
        original["items"] = original["items"][:2]  # Base ingredients without added oil.
        original["cooking_oil_visible"] = True
        before = n.summarize([original])["nutrients"]
        prepared = n.exclude_unreliable_items(original)
        again = n.exclude_unreliable_items(prepared)
        oil = [i for i in again["items"] if i.get("item_role") == "cooking_oil"]
        self.assertEqual(len(oil), 1)
        self.assertEqual(oil[0]["amount_g"], 15)
        after = n.summarize([again])["nutrients"]
        for bound in ("low", "high"):
            self.assertAlmostEqual(after["energy_kcal"]["accounting_total"][bound] - before["energy_kcal"]["accounting_total"][bound], 132.6)
            self.assertAlmostEqual(after["fat_g"]["accounting_total"][bound] - before["fat_g"]["accounting_total"][bound], 15)
        prepared["cooking_oil_visible"] = False
        removed = n.exclude_unreliable_items(prepared)
        self.assertEqual(n.summarize([removed])["nutrients"]["fat_g"]["accounting_total"], before["fat_g"]["accounting_total"])

    def test_no_visible_oil_preserves_natural_food_fat_and_sauce_zero(self):
        original = meal()
        original["items"] = original["items"][:2]
        expected = n.summarize([original])["nutrients"]["fat_g"]["accounting_total"]
        original["cooking_oil_visible"] = False
        original["items"].append({"name":"Sauce", "zero_accounting_reason":"condiment"})
        prepared = n.exclude_unreliable_items(original)
        self.assertEqual(n.summarize([prepared])["nutrients"]["fat_g"]["accounting_total"], expected)
        self.assertFalse(any(i.get("item_role") == "cooking_oil" for i in prepared["items"]))
        self.assertEqual(prepared["excluded_items"][0]["name"], "Sauce")
        original["cooking_oil_visible"] = "yes"
        with self.assertRaisesRegex(ValueError,"must be boolean"):
            n.exclude_unreliable_items(original)

    def test_food_contributions_merge_repeat_foods_and_conserve_each_total(self):
        first = meal()
        second = deepcopy(first)
        for item in first["items"] + second["items"]:
            item["contribution_group"] = item["name"]
        # Explicitly unify the first item across meals even when its descriptive name differs.
        first["items"][0]["contribution_group"] = "Lentils <unsafe>"
        second["items"][0]["contribution_group"] = "Lentils <unsafe>"
        second["items"][0]["name"] = "Another lentil portion"
        summary = n.summarize([first, second])
        for entry in summary["nutrients"].values():
            for bound in ("low", "high"):
                self.assertAlmostEqual(sum(c[bound] for c in entry["food_contributions"]), entry["accounting_total"][bound])
        protein = summary["nutrients"]["protein_g"]["food_contributions"]
        self.assertEqual(len([c for c in protein if c["name"] == "Lentils <unsafe>"]),1)
        self.assertFalse(any(c["high"] == 0 for c in protein))
        from presentation import render_html, render_markdown
        html = render_html(summary)
        self.assertEqual(html.count('class="food-contributions"'),6)
        self.assertIn("Lentils &lt;unsafe&gt;",html)
        self.assertNotIn("Lentils <unsafe>",html)
        self.assertEqual(render_markdown(summary,lang="en").count("Food contributions:"),6)

    def test_oil_correction_replaces_event_without_doubling_allowance(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"ledger.json"
            food = meal()
            food["items"] = food["items"][:2]
            food["cooking_oil_visible"] = True
            n.record(path,food)
            n.record(path,food,replace=True)
            saved = n.load_store(path)["meals"]
            self.assertEqual(len(saved),1)
            self.assertEqual(len([i for i in saved[0]["items"] if i.get("item_role")=="cooking_oil"]),1)


class LedgerTests(unittest.TestCase):
    def test_duplicate_evidence_correction_and_local_day(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder) / "ledger.json"
            original = meal()
            n.record(store, original)
            with self.assertRaisesRegex(ValueError, "already exists"):
                n.record(store, original)
            duplicate = deepcopy(original)
            duplicate["meal_id"] = "another-id"
            with self.assertRaisesRegex(ValueError, "Evidence already"):
                n.record(store, duplicate)
            correction = deepcopy(original)
            correction["items"][0]["amount_g"] = 100
            n.record(store, correction, replace=True)
            saved = n.load_store(store)["meals"]
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0]["items"][0]["amount_g"], 100)
            tomorrow = deepcopy(original)
            tomorrow.update(meal_id="tomorrow", date="2026-11-28",
                            eaten_at="2026-11-28T12:30:00-05:00", evidence_ids=["tomorrow-serving"])
            n.record(store, tomorrow)
            today = [m for m in n.load_store(store)["meals"] if m["date"] == "2026-11-27"]
            self.assertEqual(n.summarize(today)["meal_count"], 1)

    def test_lock_prevents_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder) / "ledger.json"
            n.record(store, meal())
            previous = store.read_bytes()
            with n.ledger_lock(store):
                with self.assertRaisesRegex(ValueError, "locked"):
                    n.record(store, meal(), replace=True)
            self.assertEqual(store.read_bytes(), previous)

    def test_replace_unknown_meal_does_not_create_record(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder) / "ledger.json"
            with self.assertRaisesRegex(ValueError, "does not exist"):
                n.record(store, meal(), replace=True)
            self.assertFalse(store.exists())


class AdapterTests(unittest.TestCase):
    @staticmethod
    def food():
        # Artificial API-shaped fixture; not a retrieved USDA food.
        return {"fdcId": 12345, "description": "Synthetic fixture", "foodNutrients": [
            {"nutrient": {"id": 1008, "unitName": "kcal"}, "amount": 100},
            {"nutrient": {"id": 2048, "unitName": "kcal"}, "amount": 98},
            {"nutrient": {"id": 1178, "unitName": "MG"}, "amount": 0.002},
            {"nutrient": {"id": 1093, "unitName": "G"}, "amount": 0.5},
            {"nutrient": {"id": 1003, "unitName": "G"}, "amount": 0},
        ]}

    def test_energy_precedence_units_and_missing_values(self):
        output = fdc.normalize(self.food())
        values = output["nutrients_per_100g"]
        self.assertEqual(values["energy_kcal"], 98)
        self.assertAlmostEqual(values["vitamin_b12_ug"], 2)
        self.assertAlmostEqual(values["sodium_mg"], 500)
        self.assertEqual(values["protein_g"], 0)
        self.assertIsNone(values["vitamin_d_ug"])
        self.assertNotIn("weight_basis", output["source"])

    def test_energy_fallback_and_kj_conversion(self):
        data = self.food()
        data["foodNutrients"] = [{"nutrient": {"id": 2047, "unitName": "kJ"}, "amount": 418.4}]
        self.assertAlmostEqual(fdc.normalize(data)["nutrients_per_100g"]["energy_kcal"], 100)

    def test_abridged_records_and_wrong_units_rejected(self):
        data = self.food()
        data["foodNutrients"] = [{"nutrientId": 1003, "value": 10}]
        with self.assertRaisesRegex(ValueError, "full-detail"):
            fdc.normalize(data)
        with self.assertRaisesRegex(ValueError, "Incompatible"):
            fdc.convert(100, "IU", "ug")

    def test_error_does_not_expose_api_key(self):
        secret = "test-secret-do-not-print"
        failure = urllib.error.HTTPError("https://example.invalid/?api_key=" + secret, 429, "limit", {}, None)
        with patch.dict("os.environ", {"FDC_API_KEY": secret}), \
             patch("urllib.request.urlopen", side_effect=failure):
            with self.assertRaises(ValueError) as caught:
                fdc.request("foods/search", {"query": "rice"})
        self.assertIn("429", str(caught.exception))
        self.assertNotIn(secret, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
