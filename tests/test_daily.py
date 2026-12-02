from copy import deepcopy
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import csv
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import daily as d
import nutrition as n
import time_context as tc
from presentation import dashboard_views, nutrient_views, render_html, render_markdown


def event(identifier="one", time="2026-11-27T12:00:00-05:00", small=False):
    meal = n.read_json(ROOT / "examples" / "meal.demo.json")
    meal.update(meal_id=identifier, evidence_ids=[identifier + "-photo"])
    meal.pop("meal_type", None)
    meal.pop("is_main_meal", None)
    if time is None:
        meal.pop("date", None)
        meal.pop("eaten_at", None)
    else:
        meal.update(date=time[:10], eaten_at=time)
    # A full ordinary meal rather than the small synthetic lunch fixture.
    for item in meal["items"]:
        item["amount_g"] = 5 if small else 200
    return meal


class PersonalFoodAndSharingTests(unittest.TestCase):
    def cli(self,folder,*args):
        output=io.StringIO()
        with patch.object(sys,"argv",["daily.py","--data-dir",str(folder),*args]),redirect_stdout(output):
            d.main()
        return json.loads(output.getvalue())

    def label(self,**updates):
        return {"name":"燕麦奶","brand":"Example","aliases":["Oat Milk","上次那个燕麦奶"],
                "basis":"per_serving_g","per_serving_g":250,"source":"user_label",
                "recorded_date":"2026-12-02","nutrients":{"energy_kcal":150,"protein_g":5,
                "carbs_total_g":20,"fat_g":5,"fiber_g":2,"vitamin_c_mg":0},**updates}

    def shared(self):
        data=event()
        data["items"]=[deepcopy(data["items"][0]) for _ in range(3)]
        data.update(meal_type="lunch",is_main_meal=True,cooking_oil_visible=True)
        for index,item in enumerate(data["items"]):
            item.update(name=f"Dish {index}",amount_g=400,
                        nutrients_per_100g={"energy_kcal":100,"protein_g":10,"carbs_total_g":10,
                                           "fat_g":0,"fiber_g":2,"vitamin_c_mg":10})
        return data

    def test_food_cli_parameters_search_aliases_list_and_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            saved=self.cli(folder,"food","save","--name","燕麦奶","--brand","Example",
                           "--alias","Oat Milk","--alias","上次那个燕麦奶","--per-serving-g","250",
                           "--energy-kcal","150","--protein-g","5","--carbs-total-g","20",
                           "--fat-g","5","--fiber-g","2","--vitamin-c-mg","0",
                           "--source","user_label","--now","2026-12-02T23:59:00-05:00")
            entry=saved["saved_food"]
            self.assertEqual(entry["recorded_date"],"2026-12-02")
            self.assertEqual(entry["nutrients_per_100g"]["energy_kcal"],60)
            self.assertEqual(Path(saved["custom_foods_file"]),Path(folder)/"custom_foods.json")
            for keyword in ("燕麦","上次","oat MILK","example"):
                self.assertEqual(self.cli(folder,"food","search",keyword)["foods"][0]["id"],entry["id"])
            self.assertEqual(self.cli(folder,"food","list")["count"],1)
            self.assertEqual(self.cli(folder,"food","delete",entry["id"])["remaining_foods"],0)
            self.assertEqual(self.cli(folder,"food","list")["foods"],[])
            self.assertFalse((Path(folder)/"ledger.json").exists())

    def test_json_save_replace_and_delete_by_name(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"label-input.json"
            n.atomic_write(path,self.label())
            first=self.cli(folder,"food","save","--json",str(path))["saved_food"]
            with self.assertRaisesRegex(ValueError,"already exists"):
                d.save_custom_food(folder,self.label())
            updated=self.label()
            updated["nutrients"]["protein_g"]=8
            n.atomic_write(path,updated)
            second=self.cli(folder,"food","save",str(path),"--replace")["saved_food"]
            self.assertEqual(first["id"],second["id"])
            self.assertEqual(second["nutrients_per_100g"]["protein_g"],3.2)
            self.assertEqual(self.cli(folder,"food","delete","燕麦奶")["deleted_food_id"],first["id"])
            with self.assertRaisesRegex(ValueError,"not found"): d.delete_custom_food(folder,"no such food")

    def test_per100_cli_serving_mass_is_not_mistaken_for_label_basis(self):
        with tempfile.TemporaryDirectory() as folder:
            saved=self.cli(folder,"food","save","--name","Pack","--energy-kcal","60",
                           "--serving-g","250","--recorded-date","2026-12-02")["saved_food"]
            self.assertEqual(saved["basis"],"per_100g")
            self.assertEqual(saved["per_serving_g"],250)
            self.assertEqual(saved["nutrients_per_100g"]["energy_kcal"],60)
            self.assertIsNone(saved["nutrients_per_100g"]["vitamin_c_mg"])

    def test_local_cache_priority_in_actual_log_and_snapshot_survives_edit_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            saved=d.save_custom_food(folder,self.label())["saved_food"]
            data=event()
            data["items"]=[{"name":"Oat Milk","weight_basis":"as_sold","amount_g":250,
                            "nutrients_per_100g":{"energy_kcal":999,"protein_g":99}}]
            logged=d.log_event(folder,data)
            self.assertEqual(logged["daily_summary"]["nutrients"]["energy_kcal"]["accounting_total"],{"low":150,"high":150})
            stored=n.load_store(Path(folder)/"ledger.json")["meals"][0]
            self.assertEqual(stored["items"][0]["source"]["kind"],"personal_label_cache")
            changed=self.label()
            changed["nutrients"]["energy_kcal"]=900
            d.save_custom_food(folder,changed,replace=True)
            d.delete_custom_food(folder,saved["id"])
            d.repeat_event(folder,"last",now="2026-12-02T12:00:00-05:00",meal_type="lunch")
            meals=n.load_store(Path(folder)/"ledger.json")["meals"]
            self.assertEqual(meals[0],stored)
            self.assertEqual(meals[1]["items"],stored["items"])

    def test_serving_count_and_individual_share_use_cached_label(self):
        with tempfile.TemporaryDirectory() as folder:
            saved=d.save_custom_food(folder,self.label())["saved_food"]
            data=event()
            data["items"]=[{"custom_food_id":saved["id"],"serving_count":2,"share_ratio":0.5}]
            result=d.log_event(folder,data)
            item=result["daily_summary"]["events"][0]["items"][0]
            self.assertEqual(item["sharing"]["original_amount_g"],500)
            self.assertEqual(item["amount_g"],250)
            self.assertEqual(result["daily_summary"]["nutrients"]["energy_kcal"]["accounting_total"],{"low":150,"high":150})

    def test_later_cache_does_not_change_generic_repeat_preset_or_correction(self):
        with tempfile.TemporaryDirectory() as folder:
            data=event()
            data.update(meal_type="lunch",is_main_meal=True)
            data["items"]=[{"name":"Oat Milk","amount_g":250,"weight_basis":"as_sold",
                            "source":{"label":"Existing generic source","locator":"test:generic",
                                      "accessed_date":"2026-12-02","weight_basis":"as_sold"},
                            "nutrients_per_100g":{"energy_kcal":80}}]
            d.log_event(folder,data)
            d.save_preset(folder,"generic",data["meal_id"])
            d.save_custom_food(folder,self.label())
            d.repeat_event(folder,"last",now="2026-12-02T12:00:00-05:00",meal_type="lunch")
            d.log_preset(folder,"generic",now="2026-12-02T18:00:00-05:00",meal_type="dinner")
            d.scale_event(folder,data["meal_id"],0.5)
            meals=n.load_store(Path(folder)/"ledger.json")["meals"]
            for row in meals:
                self.assertEqual(row["items"][0]["nutrients_per_100g"]["energy_kcal"],80)
                self.assertNotIn("custom_food_snapshot",row["items"][0])
            self.assertEqual(meals[0]["items"][0]["amount_g"],125)

    def test_ambiguous_foods_require_brand_or_id_for_log_and_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            d.save_custom_food(folder,self.label())
            other=d.save_custom_food(folder,self.label(brand="Other"))["saved_food"]
            self.assertEqual(d.find_custom_foods(folder,"OAT")["count"],2)
            with self.assertRaisesRegex(ValueError,"Ambiguous"): d.delete_custom_food(folder,"燕麦奶")
            data=event()
            data["items"]=[{"name":"燕麦奶","amount_g":250}]
            with self.assertRaisesRegex(ValueError,"Ambiguous"): d.log_event(folder,data)
            self.assertFalse((Path(folder)/"ledger.json").exists())
            data["items"][0]["brand"]="Other"
            self.assertEqual(d.log_event(folder,data)["daily_summary"]["events"][0]["items"][0]["custom_food_id"],other["id"])

    def test_cache_is_private_corruption_and_invalid_save_do_not_erase_it(self):
        with self.assertRaisesRegex(ValueError,"outside the skill"):
            d.save_custom_food(ROOT,self.label())
        with self.assertRaisesRegex(ValueError,"outside the skill"):
            d.find_custom_foods(ROOT)
        self.assertFalse((ROOT/"custom_foods.json").exists())
        with tempfile.TemporaryDirectory() as folder:
            d.save_custom_food(folder,self.label())
            path=Path(folder)/"custom_foods.json"
            original=path.read_bytes()
            with self.assertRaises(ValueError): d.save_custom_food(folder,self.label(per_serving_g=0),replace=True)
            self.assertEqual(path.read_bytes(),original)
            path.write_text('{"schema_version":99}',encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"schema"): d.find_custom_foods(folder)
            self.assertEqual(path.read_text(encoding="utf-8"),'{"schema_version":99}')

    def test_log_cli_shared_table_and_mixed_item_share_keep_one_oil(self):
        for flags in (("--servings","4"),("--my-share","0.25")):
            with self.subTest(flags=flags),tempfile.TemporaryDirectory() as folder:
                data=self.shared()
                data["items"][1]["share_ratio"]=0.5
                path=Path(folder)/"input.json"
                n.atomic_write(path,data)
                result=self.cli(folder,"log",str(path),*flags)
                saved=result["daily_summary"]["events"][0]
                self.assertEqual([item["amount_g"] for item in saved["items"]],[100,200,100,15])
                self.assertEqual(len([item for item in saved["items"] if item.get("item_role")=="cooking_oil"]),1)
                self.assertAlmostEqual(result["daily_summary"]["nutrients"]["energy_kcal"]["accounting_total"]["low"],532.6)
                self.assertEqual(len(result["daily_summary"]["portion_shares"]),3)
                # Reclassification/replacement never divides consumed portions again.
                d.relabel_event(folder,saved["meal_id"],"dinner")
                d.log_event(folder,n.load_store(Path(folder)/"ledger.json")["meals"][0],replace=True)
                self.assertEqual([item["amount_g"] for item in n.load_store(Path(folder)/"ledger.json")["meals"][0]["items"]],[100,200,100,15])

    def test_shared_repeat_preset_and_scale_preserve_apportionment(self):
        with tempfile.TemporaryDirectory() as folder:
            data=n.with_meal_share(self.shared(),servings=4)
            result=d.log_event(folder,data)
            d.save_preset(folder,"table",result["saved_meal_id"])
            d.repeat_event(folder,"last",now="2026-12-02T12:00:00-05:00",meal_type="lunch")
            d.log_preset(folder,"table",now="2026-12-02T18:00:00-05:00",meal_type="dinner")
            before=n.load_store(Path(folder)/"ledger.json")["meals"]
            for row in before:
                self.assertEqual([item["amount_g"] for item in row["items"]],[100,100,100,15])
            d.scale_event(folder,"last",0.5)
            after=n.load_store(Path(folder)/"ledger.json")["meals"]
            self.assertEqual([item["amount_g"] for item in after[-1]["items"]],[50,50,50,7.5])
            self.assertEqual(after[0],before[0])
            self.assertEqual(after[-1]["items"][0]["sharing"]["original_amount_g"],400)

    def test_invalid_cli_shares_are_safe_and_do_not_write_ledger(self):
        for flags in (("--my-share","0"),("--my-share","1.1"),("--servings","0"),
                      ("--my-share","0.25","--servings","4")):
            with self.subTest(flags=flags),tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/"input.json"
                n.atomic_write(path,self.shared())
                with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit) as raised:
                    self.cli(folder,"log",str(path),*flags)
                self.assertEqual(raised.exception.code,2)
                self.assertFalse((Path(folder)/"ledger.json").exists())


class OnboardingTests(unittest.TestCase):
    def test_first_use_partial_answers_then_reopen_no_repeated_questionnaire(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(d.onboarding(d.load_profile(folder))["missing_fields"], list(d.REQUIRED))
            d.save_profile(folder, {"age_years": 18, "height_cm": 180})
            self.assertEqual(d.onboarding(d.load_profile(folder))["missing_fields"], ["weight_kg"])
            d.save_profile(folder, {"weight_kg": 75})
            reopened = d.load_profile(folder)
            self.assertFalse(d.onboarding(reopened)["onboarding_required"])
            self.assertEqual(reopened["age_years"], 18)
            self.assertIn("onboarding_completed_at", reopened)

    def test_weight_update_preserves_other_answers(self):
        with tempfile.TemporaryDirectory() as folder:
            d.save_profile(folder, {"age_years": 18, "height_cm": 180, "weight_kg": 75})
            updated = d.save_profile(folder, {"weight_kg": 74, "age_years": None})
            self.assertEqual(updated["height_cm"], 180)
            self.assertEqual(updated["weight_kg"], 74)
            self.assertFalse(d.onboarding(updated)["onboarding_required"])

    def test_corrupt_profile_not_silently_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "profile.json").write_text('{"schema_version":99}', encoding="utf-8")
            with self.assertRaises(ValueError):
                d.load_profile(folder)

    def test_changed_weight_invalidates_only_declared_profile_dependent_reference(self):
        with tempfile.TemporaryDirectory() as folder:
            goal = {"kind":"reference", "value":62, "source":"Synthetic", "population":"Test",
                    "reference_type":"Test", "review_date":"2026-11-27", "profile_dependent":True}
            independent = deepcopy(goal)
            independent.update(value=25, profile_dependent=False)
            d.save_profile(folder, {"age_years":18, "height_cm":180, "weight_kg":75,
                                   "targets":{"protein_g":goal, "fiber_g":independent}})
            profile = d.save_profile(folder, {"weight_kg":70})
            self.assertNotIn("protein_g", profile["targets"])
            self.assertIn("fiber_g", profile["targets"])
            self.assertEqual(profile["targets_need_review"], ["protein_g"])
            self.assertFalse(d.onboarding(profile)["onboarding_required"])


class MealRoutingTests(unittest.TestCase):
    def test_first_food_at_noon_is_lunch_even_without_breakfast(self):
        result = d.classify(event(), [])
        self.assertEqual(result["meal_type"], "lunch")
        self.assertEqual(result["classification_source"], "local_time")

    def test_boundaries_gaps_and_late_night(self):
        for clock, expected in (("05:00", "breakfast"), ("10:29", "breakfast"),
                                ("10:30", "lunch"), ("14:59", "lunch"),
                                ("15:00", "pending"), ("17:00", "dinner"),
                                ("22:00", "pending"), ("02:00", "pending")):
            with self.subTest(clock=clock):
                result = d.classify(event(time=f"2026-11-27T{clock}:00-05:00"), [])
                self.assertEqual(result["meal_type"], expected)

    def test_explicit_label_overrides_clock_and_small_portion(self):
        meal = event(time="2026-11-27T23:00:00-05:00", small=True)
        meal["meal_type"] = "dinner"
        result = d.classify(meal, [])
        self.assertEqual(result["meal_type"], "dinner")
        self.assertIsNone(result["classification_question"])

    def test_small_food_prompts_before_main_slot_assignment(self):
        result = d.classify(event(small=True), [])
        self.assertEqual(result["meal_type"], "pending")
        self.assertIsNone(result["is_main_meal"])
        self.assertIn("正餐", result["classification_question"])

    def test_unknown_energy_not_classified_small_unless_host_flags_it(self):
        meal = event()
        for item in meal["items"]:
            item["nutrients_per_100g"]["energy_kcal"] = None
        self.assertEqual(d.classify(meal, [])["meal_type"], "lunch")
        meal["small_portion"] = True
        self.assertEqual(d.classify(meal, [])["meal_type"], "pending")

    def test_snack_does_not_consume_lunch_or_shift_following_meal(self):
        snack = event("snack", time="2026-11-27T11:00:00-05:00", small=True)
        snack["is_main_meal"] = False
        first = d.classify(snack, [])
        self.assertEqual(first["meal_type"], "snack")
        lunch = d.classify(event("lunch"), [first])
        self.assertEqual(lunch["meal_type"], "lunch")
        summary = d.day_summary([first, lunch], "2026-11-27")
        self.assertEqual(summary["main_meals"]["lunch"], ["lunch"])
        self.assertEqual(summary["snack_count"], 1)

    def test_already_occupied_slot_asks_instead_of_reclassifying_next_meal(self):
        first = d.classify(event(), [])
        second = d.classify(event("two"), [first])
        self.assertEqual(second["meal_type"], "pending")
        self.assertEqual(second["classification_source"], "occupied_slot_pending")

    def test_upload_uses_user_local_date_not_machine_or_utc_day(self):
        meal = d.classify(event(time=None), [], now="2026-11-27T23:30:00-08:00")
        self.assertEqual(meal["date"], "2026-11-27")
        self.assertEqual(meal["time_source"], "clock_read_assumed_eating_time")
        self.assertEqual(meal["meal_type"], "pending")

    def test_unknown_local_timezone_does_not_fall_back_to_machine_timezone(self):
        with self.assertRaisesRegex(ValueError, "User-local"):
            d.local_now()

    def test_current_host_timezone_converts_clock_before_routing(self):
        local = d.local_now("2026-11-27T11:00:00+00:00", "Asia/Shanghai")
        self.assertEqual(d.slot_at(local), "dinner")
        self.assertEqual(local.hour, 19)

    def test_each_new_event_reads_a_new_clock_and_respects_second_boundary(self):
        clocks = [
            {"local":"2026-11-27T10:29:59-05:00", "utc":"2026-11-27T15:29:59+00:00", "timezone":"America/New_York"},
            {"local":"2026-11-27T10:30:00-05:00", "utc":"2026-11-27T15:30:00+00:00", "timezone":"America/New_York"}]
        with patch("daily.read_time", side_effect=clocks) as clock:
            first = d.classify(event("first",time=None), [], zone="America/New_York")
            second = d.classify(event("second",time=None), [], zone="America/New_York")
        self.assertEqual(clock.call_count, 2)
        self.assertEqual(first["meal_type"], "breakfast")
        self.assertEqual(second["meal_type"], "lunch")
        self.assertTrue(second["eaten_at"].endswith("10:30:00-05:00"))

    def test_timezone_rules_change_offset_for_summer_and_winter(self):
        winter = tc.read_time("America/New_York", datetime(2026,11,27,15,0,tzinfo=timezone.utc))
        summer = tc.read_time("America/New_York", datetime(2026,7,1,15,0,tzinfo=timezone.utc))
        self.assertEqual(winter["local"], "2026-11-27T10:00:00-05:00")
        self.assertEqual(summer["local"], "2026-07-01T11:00:00-04:00")

    def test_invalid_timezone_never_falls_back_to_host_time(self):
        with self.assertRaises(ValueError):
            tc.read_time("Not/A_Timezone")

    def test_date_only_history_never_receives_current_clock_time(self):
        meal = event()
        meal.update(time_precision="date_only", eaten_at=None)
        result = d.classify(meal, [], now="2026-11-28T12:30:00-05:00")
        self.assertIsNone(result["eaten_at"])
        self.assertEqual(result["date"], "2026-11-27")
        self.assertEqual(result["meal_type"], "pending")

    def test_confirmed_date_only_lunch_needs_no_fabricated_exact_time(self):
        meal = event()
        meal.update(time_precision="date_only", eaten_at=None,meal_type="lunch",is_main_meal=True)
        result = d.classify(meal, [])
        self.assertIsNone(result["eaten_at"])
        self.assertEqual(result["meal_type"], "lunch")
        html = render_html(d.day_summary([result],meal["date"]))
        self.assertNotIn("时间未确认", html)
        self.assertNotIn("餐次待确认", html)


class DailyPersistenceTests(unittest.TestCase):
    def test_explicit_condiment_zero_is_not_added_to_daily_totals(self):
        with tempfile.TemporaryDirectory() as folder:
            meal = event()
            expected = deepcopy(meal)
            removed = expected["items"].pop()
            meal["items"][-1]["quantity_reliable"] = False
            meal["items"][-1]["zero_accounting_reason"] = "condiment"
            result = d.log_event(folder, meal)
            saved = n.load_store(Path(folder)/"ledger.json")["meals"][0]
            self.assertEqual(len(saved["items"]),len(expected["items"]))
            exclusion = saved["excluded_items"][0]
            self.assertEqual(exclusion["name"],removed["name"])
            self.assertEqual(set(exclusion),{"name","reason","clarification"})
            self.assertEqual(exclusion["clarification"],"user_requested_skip")
            self.assertEqual(result["daily_summary"]["nutrients"]["energy_kcal"]["known_subtotal"],
                             n.summarize([expected])["nutrients"]["energy_kcal"]["known_subtotal"])

    def test_multiple_intakes_accumulate_and_reclassification_does_not_duplicate(self):
        with tempfile.TemporaryDirectory() as folder:
            first = d.log_event(folder, event("small", small=True))
            amount = first["daily_summary"]["nutrients"]["energy_kcal"]["known_subtotal"]["high"]
            confirmed = d.relabel_event(folder, "small", "snack")
            self.assertEqual(confirmed["daily_summary"]["meal_count"], 1)
            self.assertEqual(confirmed["daily_summary"]["snack_count"], 1)
            later = d.log_event(folder, event("lunch"))
            expected = n.summarize([event("lunch")])["nutrients"]["energy_kcal"]["known_subtotal"]["high"] + amount
            self.assertAlmostEqual(later["daily_summary"]["nutrients"]["energy_kcal"]["known_subtotal"]["high"], expected)
            self.assertEqual(later["meal_type"], "lunch")
            self.assertTrue(Path(later["report_html"]).exists())

    def test_new_day_totals_reset_without_deleting_previous_day(self):
        with tempfile.TemporaryDirectory() as folder:
            d.log_event(folder, event())
            day_two = d.log_event(folder, event("tomorrow", "2026-11-28T08:00:00-05:00"))
            self.assertEqual(day_two["daily_summary"]["meal_count"], 1)
            self.assertEqual(day_two["meal_type"], "breakfast")
            self.assertEqual(len(n.load_store(Path(folder) / "ledger.json")["meals"]), 2)
            self.assertTrue((Path(folder) / "reports" / "2026-11-27.html").exists())

    def test_correction_moves_day_and_rebuilds_both_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            d.log_event(folder, event())
            moved = event(time="2026-11-28T12:00:00-05:00")
            d.log_event(folder, moved, replace=True)
            ledger = n.load_store(Path(folder) / "ledger.json")
            self.assertEqual(len(ledger["meals"]), 1)
            self.assertEqual(d.day_summary(ledger["meals"], "2026-11-27")["meal_count"], 0)
            old_report = (Path(folder) / "reports" / "2026-11-27.html").read_text(encoding="utf-8")
            self.assertIn("还没有食物记录", old_report)

    def test_duplicate_photo_is_rejected_even_with_another_date(self):
        with tempfile.TemporaryDirectory() as folder:
            d.log_event(folder, event())
            second = event("different", "2026-11-28T12:00:00-05:00")
            second["evidence_ids"] = ["one-photo"]
            with self.assertRaisesRegex(ValueError, "Evidence already"):
                d.log_event(folder, second)


class ReuseAndCorrectionTests(unittest.TestCase):
    def saved(self, folder, identifier="original", time="2026-11-26T12:00:00-05:00"):
        meal = event(identifier, time)
        meal["items"] = meal["items"][:2]
        meal["items"][0]["amount_g"] = {"low": 120, "high": 180}
        meal["cooking_oil_visible"] = True
        meal.update(meal_type="lunch", is_main_meal=True)
        d.log_event(folder, meal)
        return deepcopy(n.load_store(Path(folder)/"ledger.json")["meals"][-1])

    def cli(self, folder, *args):
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["daily.py", "--data-dir", str(folder), *args]), redirect_stdout(output), redirect_stderr(errors):
            d.main()
        return json.loads(output.getvalue())

    def test_repeat_gets_new_id_evidence_local_day_time_and_keeps_source_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            original = self.saved(folder)
            result = d.repeat_event(folder, original["meal_id"], now="2026-11-28T01:30:09+00:00", zone="America/New_York")
            meals = n.load_store(Path(folder)/"ledger.json")["meals"]
            self.assertEqual(meals[0], original)
            repeated = meals[1]
            self.assertNotEqual(repeated["meal_id"], original["meal_id"])
            self.assertNotEqual(repeated["eaten_at"], original["eaten_at"])
            self.assertEqual(repeated["eaten_at"], "2026-11-27T20:30:09-05:00")
            self.assertEqual(repeated["date"], "2026-11-27")
            self.assertEqual(repeated["clock_observation"]["timezone"], "America/New_York")
            self.assertFalse(set(repeated["evidence_ids"]) & set(original["evidence_ids"]))
            self.assertEqual(repeated["items"], original["items"])
            self.assertEqual(repeated["meal_type"], "dinner")
            self.assertEqual(result["daily_summary"]["meal_count"], 1)
            second = d.repeat_event(folder, "last", now="2026-11-27T20:30:09-05:00", zone="America/New_York", meal_type="dinner")
            self.assertNotEqual(second["saved_meal_id"], repeated["meal_id"])
            self.assertEqual(second["daily_summary"]["meal_count"],2)

    def test_repeat_reads_current_clock_without_now_instead_of_reusing_historical_time(self):
        with tempfile.TemporaryDirectory() as folder:
            original = self.saved(folder)
            clock = {"local":"2026-12-02T08:12:34-05:00", "utc":"2026-12-02T13:12:34+00:00",
                     "timezone":"America/New_York", "provider":"test", "clock_source":"system_utc_clock"}
            with patch.object(d,"read_time",return_value=clock) as read:
                result=d.repeat_event(folder,"last",zone="America/New_York")
            self.assertIn((("America/New_York",None),{}),read.call_args_list)
            repeated=n.load_store(Path(folder)/"ledger.json")["meals"][-1]
            self.assertEqual(repeated["eaten_at"],clock["local"])
            self.assertEqual(repeated["meal_type"],"breakfast")
            self.assertEqual(result["daily_summary"]["date"],"2026-12-02")
            self.assertEqual(repeated["items"],original["items"])

    def test_preset_save_list_log_is_private_independent_and_keeps_composition(self):
        with tempfile.TemporaryDirectory() as folder:
            original=self.saved(folder)
            before=(Path(folder)/"ledger.json").read_bytes()
            saved=d.save_preset(folder,"常用早餐",original["meal_id"])
            self.assertEqual(Path(saved["presets_file"]),Path(folder)/"presets.json")
            stored=d.load_presets(folder)["presets"]["常用早餐"]["meal"]
            self.assertNotIn("eaten_at",stored)
            self.assertNotIn("evidence_ids",stored)
            listed=d.list_presets(folder)["presets"]
            self.assertEqual([p["name"] for p in listed],["常用早餐"])
            self.assertEqual(listed[0]["nutrients"]["energy_kcal"],n.summarize([original])["nutrients"]["energy_kcal"]["accounting_total"])
            self.assertEqual((Path(folder)/"ledger.json").read_bytes(),before)
            d.delete_event(folder,original["meal_id"])
            template_before=(Path(folder)/"presets.json").read_bytes()
            result=d.log_preset(folder,"常用早餐",now="2026-12-02T08:00:00-05:00",zone="America/New_York")
            logged=n.load_store(Path(folder)/"ledger.json")["meals"][0]
            self.assertEqual(logged["items"],original["items"])
            self.assertEqual(logged["date"],"2026-12-02")
            self.assertEqual(logged["preset_name"],"常用早餐")
            self.assertNotEqual(logged["meal_id"],original["meal_id"])
            self.assertEqual((Path(folder)/"presets.json").read_bytes(),template_before)
            self.assertTrue(Path(result["report_html"]).exists())
            self.assertTrue(Path(result["report_html"]).with_suffix(".md").exists())

    def test_unknown_preset_missing_source_and_duplicate_name_report_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(d.list_presets(folder),{"presets":[]})
            with self.assertRaisesRegex(ValueError,"Preset not found"):
                d.log_preset(folder,"missing")
            self.assertFalse((Path(folder)/"ledger.json").exists())
            with self.assertRaisesRegex(ValueError,"Meal ID not found"):
                d.save_preset(folder,"breakfast","missing")
            original=self.saved(folder)
            d.save_preset(folder,"breakfast",original["meal_id"])
            before=(Path(folder)/"presets.json").read_bytes()
            with self.assertRaisesRegex(ValueError,"already exists"):
                d.save_preset(folder,"breakfast",original["meal_id"])
            self.assertEqual((Path(folder)/"presets.json").read_bytes(),before)
            d.save_preset(folder,"breakfast",original["meal_id"],replace=True)

    def test_unconfirmed_source_cannot_be_saved_as_preset_and_corrupt_store_not_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            meal=event("small",small=True)
            d.log_event(folder,meal)
            with self.assertRaisesRegex(ValueError,"confirmed meal type"):
                d.save_preset(folder,"unclear","small")
            path=Path(folder)/"presets.json"
            path.write_text('{"schema_version":99}',encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"Unsupported presets schema"):
                d.list_presets(folder)
            self.assertEqual(path.read_text(encoding="utf-8"),'{"schema_version":99}')

    def test_preset_directory_inside_public_skill_is_rejected_before_writing(self):
        with tempfile.TemporaryDirectory() as folder:
            public=Path(folder)/"public-skill"
            with patch.object(d,"ROOT",public):
                with self.assertRaisesRegex(ValueError,"outside the skill repository"):
                    d.save_preset(public/"data","test","last")
            self.assertFalse(public.exists())

    def test_scale_half_scales_all_nutrients_and_oil_without_scaling_composition(self):
        with tempfile.TemporaryDirectory() as folder:
            original=self.saved(folder)
            before=n.summarize([original])["nutrients"]
            result=d.scale_event(folder,"last",0.5)
            changed=n.load_store(Path(folder)/"ledger.json")["meals"][0]
            self.assertEqual(changed["meal_id"],original["meal_id"])
            self.assertEqual(changed["eaten_at"],original["eaten_at"])
            self.assertEqual(changed["evidence_ids"],original["evidence_ids"])
            self.assertEqual(changed["scaled_by"],0.5)
            self.assertEqual(changed["portion_scale"],0.5)
            self.assertEqual(changed["scale_history"][0]["scaled_from"],original["meal_id"])
            self.assertEqual(next(i["amount_g"] for i in changed["items"] if i.get("item_role")=="cooking_oil"),7.5)
            for source,target in zip(original["items"],changed["items"]):
                self.assertEqual(source["nutrients_per_100g"],target["nutrients_per_100g"])
                self.assertEqual(source["source"],target["source"])
                low,high=n.interval(source["amount_g"])
                self.assertEqual(n.interval(target["amount_g"]),(low/2,high/2))
            for key,entry in result["daily_summary"]["nutrients"].items():
                for bound in ("low","high"):
                    self.assertAlmostEqual(entry["accounting_total"][bound],before[key]["accounting_total"][bound]/2)
            # Reclassification passes through normalization again: oil must stay 7.5g.
            d.relabel_event(folder,original["meal_id"],"lunch")
            again=n.load_store(Path(folder)/"ledger.json")["meals"][0]
            self.assertEqual(next(i["amount_g"] for i in again["items"] if i.get("item_role")=="cooking_oil"),7.5)

    def test_scaled_portions_survive_repeat_and_preset_and_repeated_scale(self):
        with tempfile.TemporaryDirectory() as folder:
            original=self.saved(folder)
            d.scale_event(folder,original["meal_id"],0.5)
            scaled=deepcopy(n.load_store(Path(folder)/"ledger.json")["meals"][0])
            d.repeat_event(folder,"last",now="2026-12-02T08:00:00-05:00",zone="America/New_York")
            d.save_preset(folder,"half",original["meal_id"])
            d.log_preset(folder,"half",now="2026-12-02T18:00:00-05:00",zone="America/New_York")
            self.assertTrue(all(m["items"]==scaled["items"] for m in n.load_store(Path(folder)/"ledger.json")["meals"]))
            d.scale_event(folder,original["meal_id"],0.5)
            changed=n.load_store(Path(folder)/"ledger.json")["meals"][0]
            self.assertEqual(changed["portion_scale"],0.25)
            self.assertEqual(next(i["amount_g"] for i in changed["items"] if i.get("item_role")=="cooking_oil"),3.75)
            d.scale_event(folder,original["meal_id"],2.0)
            changed=n.load_store(Path(folder)/"ledger.json")["meals"][0]
            self.assertEqual(changed["portion_scale"],0.5)

    def test_invalid_scale_ratios_and_missing_ids_do_not_mutate_ledger(self):
        with tempfile.TemporaryDirectory() as folder:
            self.saved(folder)
            before=(Path(folder)/"ledger.json").read_bytes()
            for ratio in (0,-0.5,2.01,float("nan"),float("inf"),True):
                with self.subTest(ratio=ratio),self.assertRaises(ValueError):
                    d.scale_event(folder,"last",ratio)
            with self.assertRaisesRegex(ValueError,"Meal ID not found"):
                d.scale_event(folder,"missing",0.5)
            with self.assertRaisesRegex(ValueError,"Meal ID not found"):
                d.delete_event(folder,"missing")
            self.assertEqual((Path(folder)/"ledger.json").read_bytes(),before)

    def test_delete_last_meal_leaves_empty_report_status_and_saved_profile_valid(self):
        with tempfile.TemporaryDirectory() as folder:
            d.save_profile(folder,{"age_years":22,"height_cm":175,"weight_kg":70})
            original=self.saved(folder,time="2026-11-27T12:00:00-05:00")
            result=d.delete_event(folder,original["meal_id"])
            summary=result["daily_summary"]
            self.assertEqual(summary["meal_count"],0)
            self.assertTrue(all(e["accounting_total"]=={"low":0,"high":0} for e in summary["nutrients"].values()))
            html=Path(result["report_html"]).read_text(encoding="utf-8")
            self.assertEqual(html.count('<article class="nutrient"'),6)
            self.assertIn("还没有食物记录",html)
            state=self.cli(folder,"status","--now","2026-11-27T18:00:00-05:00")
            self.assertFalse(state["onboarding_required"])
            self.assertEqual(state["today"]["meal_count"],0)
            self.assertEqual(state["today"]["main_meals"]["lunch"],[])
            with self.assertRaisesRegex(ValueError,"No meals recorded"):
                d.repeat_event(folder,"last")

    def test_delete_updates_only_affected_day_and_preserves_other_event(self):
        with tempfile.TemporaryDirectory() as folder:
            first=self.saved(folder,"first")
            second=self.saved(folder,"second",time="2026-11-27T12:00:00-05:00")
            d.delete_event(folder,first["meal_id"])
            self.assertEqual(n.load_store(Path(folder)/"ledger.json")["meals"],[second])
            self.assertIn("还没有食物记录",(Path(folder)/"reports"/"2026-11-26.html").read_text(encoding="utf-8"))

    def test_cli_repeat_preset_scale_delete_dispatch(self):
        with tempfile.TemporaryDirectory() as folder:
            self.saved(folder)
            self.cli(folder,"preset","save","breakfast","--from","original")
            self.assertEqual(self.cli(folder,"preset","list")["presets"][0]["name"],"breakfast")
            repeated=self.cli(folder,"repeat","--from","last","--now","2026-12-02T08:00:00-05:00","--timezone","America/New_York")
            self.cli(folder,"scale","last","--ratio","0.5")
            logged=self.cli(folder,"preset","log","breakfast","--now","2026-12-02T18:00:00-05:00","--timezone","America/New_York","--meal-type","dinner")
            self.assertNotEqual(repeated["saved_meal_id"],logged["saved_meal_id"])
            deleted=self.cli(folder,"delete","last")
            self.assertEqual(deleted["deleted_meal_id"],logged["saved_meal_id"])
            output,errors=io.StringIO(),io.StringIO()
            with patch.object(sys,"argv",["daily.py","--data-dir",folder,"preset","log","missing"]),redirect_stdout(output),redirect_stderr(errors):
                with self.assertRaises(SystemExit) as failure:
                    d.main()
            self.assertEqual(failure.exception.code,2)
            self.assertIn("Preset not found",errors.getvalue())


class RemainingGapOutputTests(unittest.TestCase):
    def targets(self):
        values={"energy_kcal":2000,"protein_g":65,"carbs_total_g":300,"fat_g":60,"fiber_g":25,"vitamin_c_mg":100}
        return {key:{"kind":"reference","value":value,"source":"Explicit synthetic test target",
                     "population":"Test only","reference_type":"Test","review_date":"2026-12-02"} for key,value in values.items()}

    def food(self):
        data=event("gap-meal","2026-12-02T12:00:00-05:00")
        data.update(meal_type="lunch",is_main_meal=True)
        data["items"]=data["items"][:1]
        data["items"][0]["amount_g"]=100
        data["items"][0]["nutrients_per_100g"]={"energy_kcal":100,"protein_g":10,"carbs_total_g":20,
                                               "fat_g":5,"fiber_g":2,"vitamin_c_mg":10}
        return data

    def test_log_and_status_expose_same_daily_gaps_and_cli_serializes_them(self):
        with tempfile.TemporaryDirectory() as folder:
            d.save_profile(folder,{"targets":self.targets()})
            logged=d.log_event(folder,self.food())
            state=d.status(folder,now="2026-12-02T18:00:00-05:00")
            self.assertEqual(logged["remaining_gaps"],state["remaining_gaps"])
            self.assertEqual(logged["daily_summary"]["remaining_gaps"],logged["remaining_gaps"])
            self.assertEqual(state["remaining_gaps_date"],"2026-12-02")
            self.assertEqual(logged["remaining_gaps_date"],"2026-12-02")
            self.assertEqual(state["remaining_gaps"]["energy_kcal"]["to_lower"],{"low":1900,"high":1900})
            self.assertEqual(state["remaining_gaps"]["protein_g"]["to_lower"],{"low":55,"high":55})
            output=io.StringIO()
            with patch.object(sys,"argv",["daily.py","--data-dir",folder,"status","--now","2026-12-02T18:00:00-05:00"]),redirect_stdout(output):
                d.main()
            self.assertEqual(json.loads(output.getvalue())["remaining_gaps"],state["remaining_gaps"])

    def test_unset_targets_are_null_in_both_status_and_log(self):
        with tempfile.TemporaryDirectory() as folder:
            logged=d.log_event(folder,self.food())
            state=d.status(folder,now="2026-12-02T18:00:00-05:00")
            self.assertEqual(len(state["remaining_gaps"]),6)
            self.assertTrue(all(gap is None for gap in logged["remaining_gaps"].values()))
            self.assertTrue(all(gap is None for gap in state["remaining_gaps"].values()))

    def test_unknown_local_day_is_not_assumed_to_have_zero_intake(self):
        with tempfile.TemporaryDirectory() as folder:
            d.save_profile(folder,{"targets":self.targets()})
            state=d.status(folder)
            self.assertIsNone(state["today"])
            self.assertIsNone(state["remaining_gaps_date"])
            self.assertTrue(all(gap is None for gap in state["remaining_gaps"].values()))

    def test_status_uses_current_day_instead_of_yesterdays_intake(self):
        with tempfile.TemporaryDirectory() as folder:
            d.save_profile(folder,{"targets":self.targets()})
            d.log_event(folder,self.food())
            state=d.status(folder,now="2026-12-03T08:00:00-05:00")
            self.assertEqual(state["today"]["meal_count"],0)
            self.assertEqual(state["remaining_gaps_date"],"2026-12-03")
            protein=state["remaining_gaps"]["protein_g"]
            self.assertEqual(protein["to_lower"],{"low":65,"high":65})
            self.assertEqual(protein["recorded_meal_count"],0)
            self.assertFalse(protein["day_logging_confirmed"])

    def test_corrections_recompute_gaps_without_stale_cached_values(self):
        with tempfile.TemporaryDirectory() as folder:
            d.save_profile(folder,{"targets":self.targets()})
            d.log_event(folder,self.food())
            d.scale_event(folder,"last",0.5)
            state=d.status(folder,now="2026-12-02T18:00:00-05:00")
            self.assertEqual(state["remaining_gaps"]["protein_g"]["to_lower"],{"low":60,"high":60})
            d.delete_event(folder,"last")
            state=d.status(folder,now="2026-12-02T18:00:00-05:00")
            self.assertEqual(state["remaining_gaps"]["protein_g"]["to_lower"],{"low":65,"high":65})


class WeeklyExportTests(unittest.TestCase):
    def food(self, identifier, day, grams=100):
        meal=event(identifier,f"{day}T12:00:00-05:00")
        meal.update(meal_type="lunch",is_main_meal=True)
        meal["items"]=meal["items"][:1]
        meal["items"][0]["amount_g"]=grams
        meal["items"][0]["nutrients_per_100g"]={"energy_kcal":100,"protein_g":10,
            "carbs_total_g":20,"fat_g":5,"fiber_g":2,"vitamin_c_mg":10}
        return meal

    def goal(self, value=200, kind="reference"):
        return {"kind":kind,"value":value,"source":"Synthetic test reference","population":"Synthetic test only",
                "reference_type":"Test","review_date":"2026-12-02"}

    def cli(self, folder, *args):
        output=io.StringIO()
        with patch.object(sys,"argv",["daily.py","--data-dir",str(folder),*args]),redirect_stdout(output):
            d.main()
        return json.loads(output.getvalue())

    def test_cross_month_window_skips_empty_days_and_averages_days_not_meals(self):
        meals=[self.food("a","2026-11-30",{"low":100,"high":200}),
               self.food("b","2026-12-02",{"low":200,"high":300}),
               self.food("c","2026-12-02",100),self.food("outside","2026-11-28",9999)]
        summary=d.rolling_summary(meals,7,"2026-12-05")
        self.assertEqual(summary["start_date"],"2026-11-29")
        self.assertEqual((summary["logged_days"],summary["total_days"]),(2,7))
        self.assertEqual(len(summary["unlogged_dates"]),5)
        energy=summary["nutrients"]["energy_kcal"]
        self.assertEqual(energy["mean"],{"low":200,"high":300})
        self.assertEqual(energy["minimum"],{"low":100,"high":200})
        self.assertEqual(energy["maximum"],{"low":300,"high":400})
        self.assertEqual(energy["minimum_dates"]["low"],["2026-11-30"])
        self.assertEqual(len(summary["nutrients"]),6)
        self.assertEqual(summary["fully_logged_days"],0)

    def test_interval_extrema_do_not_invent_a_midpoint_or_a_single_ranking_day(self):
        meals=[self.food("a","2026-12-01",{"low":100,"high":500}),
               self.food("b","2026-12-02",{"low":200,"high":300})]
        energy=d.rolling_summary(meals,2,"2026-12-02")["nutrients"]["energy_kcal"]
        self.assertEqual(energy["minimum"],{"low":100,"high":300})
        self.assertEqual(energy["maximum"],{"low":200,"high":500})
        self.assertEqual(energy["minimum_dates"],{"low":["2026-12-01"],"high":["2026-12-02"]})

    def test_empty_window_has_no_mean_not_seven_zero_intake_days(self):
        with tempfile.TemporaryDirectory() as folder:
            result=d.weekly_report(folder,7,"2026-12-02")
            summary=result["weekly_summary"]
            self.assertEqual(summary["logged_days"],0)
            self.assertEqual(len(summary["unlogged_dates"]),7)
            self.assertTrue(all(e["mean"] is None and e["minimum"] is None and e["maximum"] is None for e in summary["nutrients"].values()))
            html=Path(result["report_html"]).read_text(encoding="utf-8")
            self.assertEqual(html.count('<article class="nutrient"'),6)
            self.assertIn("0 / 7",html)
            self.assertIn("暂无记录",html)
            self.assertTrue(Path(result["report_markdown"]).exists())

    def test_raw_missing_and_zero_fills_remain_distinct_and_block_below_run(self):
        meals=[self.food(str(i),f"2026-12-0{i}") for i in (1,2,3)]
        meals[1]["items"][0]["nutrients_per_100g"]["energy_kcal"]=None
        meals[2]["excluded_items"]=[{"name":"Unknown sauce","reason":"Skip sauce","clarification":"user_requested_skip"}]
        summary=d.rolling_summary(meals,3,"2026-12-03",{"energy_kcal":self.goal()})
        energy=summary["nutrients"]["energy_kcal"]
        self.assertEqual(energy["raw_component_complete_days"],2)
        self.assertEqual(energy["raw_missing_days"],1)
        self.assertEqual(energy["zero_filled_days"],2)
        self.assertEqual(energy["unfilled_data_days"],1)
        self.assertIsNone(energy["raw_mean"])
        self.assertAlmostEqual(energy["mean"]["low"],200/3)
        self.assertEqual(energy["observations"],[])
        day=summary["days"][1]["nutrients"]["energy_kcal"]
        self.assertFalse(day["complete"])
        self.assertTrue(day["accounting_complete"])
        self.assertEqual(day["accounting_total"]["low"],0)

    def test_consecutive_observations_describe_recorded_intake_and_gaps_break_runs(self):
        meals=[self.food(str(i),f"2026-12-0{i}") for i in (1,2,3)]
        energy=d.rolling_summary(meals,3,"2026-12-03",{"energy_kcal":self.goal()})["nutrients"]["energy_kcal"]
        self.assertEqual(energy["observations"][0]["consecutive_days"],3)
        self.assertEqual(energy["observations"][0]["comparison"],"recorded_below_reference")
        self.assertFalse(energy["observations"][0]["logging_confirmed"])
        meals[1]["date"]="2026-12-04";meals[1]["eaten_at"]="2026-12-04T12:00:00-05:00"
        energy=d.rolling_summary(meals,4,"2026-12-04",{"energy_kcal":self.goal()})["nutrients"]["energy_kcal"]
        self.assertEqual(energy["observations"],[])

    def test_known_high_subtotals_still_observed_with_unknowns_and_limits_have_no_low_goal(self):
        meals=[self.food(str(i),f"2026-12-0{i}",300) for i in (1,2,3)]
        for meal in meals:
            meal["excluded_items"]=[{"name":"Sauce","reason":"Skipped","clarification":"user_requested_skip"}]
        energy=d.rolling_summary(meals,3,"2026-12-03",{"energy_kcal":self.goal()})["nutrients"]["energy_kcal"]
        self.assertEqual(energy["observations"][0]["comparison"],"recorded_above_reference")
        energy=d.rolling_summary(meals,3,"2026-12-03",{"energy_kcal":self.goal(1000,"limit")})["nutrients"]["energy_kcal"]
        self.assertEqual(energy["observations"],[])

    def test_date_validation_and_default_end_use_user_local_day(self):
        for days in (0,-1,True,1.5):
            with self.subTest(days=days),self.assertRaises(ValueError):d.date_window(days,"2026-12-02")
        with self.assertRaises(ValueError):d.date_window(7,"2026-02-30")
        with self.assertRaises(ValueError):d.date_window(7,"0001-01-01")
        with tempfile.TemporaryDirectory() as folder:
            result=d.weekly_report(folder,now="2026-12-02T01:00:00+00:00",zone="America/New_York")
            self.assertEqual(result["weekly_summary"]["end_date"],"2026-12-01")

    def test_csv_bom_quotes_commas_newlines_and_raw_gap_provenance_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            meal=self.food("csv","2026-12-02")
            name='米饭，Beef, "招牌"\n第二行'
            meal["items"][0]["name"]=name
            meal["items"][0]["nutrients_per_100g"]["vitamin_c_mg"]=None
            meal["assumptions"]=['中文，English, "quote"\nline2']
            meal["excluded_items"]=[{"name":"酱汁，sauce","reason":"Skipped","clarification":"user_requested_skip"}]
            d.log_event(folder,meal)
            ledger_before=(Path(folder)/"ledger.json").read_bytes()
            result=d.export_csv(folder,3,"2026-12-02")
            payload=Path(result["output"]).read_bytes()
            self.assertTrue(payload.startswith(b'\xef\xbb\xbf'))
            self.assertNotIn(b'\r\r\n',payload)
            rows=list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"),newline="")))
            self.assertEqual(len(rows),12)
            self.assertEqual({row["record_type"] for row in rows},{"meal","day"})
            self.assertTrue(all(row["food_names"]==name for row in rows))
            self.assertEqual(json.loads(rows[0]["assumptions"]),meal["assumptions"])
            vitamin=next(row for row in rows if row["record_type"]=="meal" and row["nutrient"]=="vitamin_c_mg")
            self.assertEqual(vitamin["raw_component_complete"],"false")
            self.assertEqual(vitamin["zero_filled_count"],"2")
            self.assertIn(name,json.loads(vitamin["missing_items"]))
            self.assertEqual(vitamin["accounting_total_low"],"0.0")
            self.assertEqual(vitamin["day_logging_confirmed"],"false")
            self.assertEqual((Path(folder)/"ledger.json").read_bytes(),ledger_before)
            self.assertEqual(result["logged_days"],1)

    def test_csv_empty_window_is_header_only_and_relative_path_stays_private(self):
        with tempfile.TemporaryDirectory() as folder:
            result=self.cli(folder,"export","--format","csv","--days","7","--end-date","2026-12-02","--output","exports/empty.csv")
            self.assertEqual(Path(result["output"]),Path(folder)/"exports"/"empty.csv")
            self.assertEqual(result["row_count"],0)
            with open(result["output"],encoding="utf-8-sig",newline="") as stream:
                self.assertEqual(list(csv.DictReader(stream)),[])

    def test_csv_range_and_meal_day_totals_are_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            for meal in (self.food("old","2026-11-30",999),self.food("a","2026-12-01",100),self.food("b","2026-12-01",200)):
                d.log_event(folder,meal)
            result=d.export_csv(folder,2,"2026-12-02")
            with open(result["output"],encoding="utf-8-sig",newline="") as stream:
                rows=[row for row in csv.DictReader(stream) if row["nutrient"]=="energy_kcal"]
            self.assertEqual(result["meal_records"],2)
            self.assertEqual(result["day_records"],1)
            self.assertEqual({row["date"] for row in rows},{"2026-12-01"})
            self.assertEqual(sum(float(row["accounting_total_low"]) for row in rows if row["record_type"]=="meal"),300)
            self.assertEqual(next(float(row["accounting_total_low"]) for row in rows if row["record_type"]=="day"),300)

    def test_weekly_cli_and_export_path_guard(self):
        with tempfile.TemporaryDirectory() as folder:
            d.log_event(folder,self.food("one","2026-12-02"))
            result=self.cli(folder,"weekly","--days","7","--end-date","2026-12-02","--lang","en")
            self.assertEqual(result["weekly_summary"]["logged_days"],1)
            self.assertIn("Logged days: 1 / 7",Path(result["report_markdown"]).read_text(encoding="utf-8"))
            public=Path(folder)/"public"
            with patch.object(d,"ROOT",public):
                with self.assertRaisesRegex(ValueError,"outside the skill"):
                    d.export_csv(folder,7,"2026-12-02",public/"leak.csv")
            self.assertFalse(public.exists())
            with self.assertRaisesRegex(ValueError,".csv file"):
                d.export_csv(folder,7,"2026-12-02","ledger.json")

    def test_csv_formula_text_is_not_executed_as_a_spreadsheet_formula(self):
        with tempfile.TemporaryDirectory() as folder:
            meal=self.food("safe","2026-12-02")
            meal["items"][0]["name"]="=1+1"
            d.log_event(folder,meal)
            result=d.export_csv(folder,1,"2026-12-02")
            with open(result["output"],encoding="utf-8-sig",newline="") as stream:
                self.assertEqual(next(csv.DictReader(stream))["food_names"],"'=1+1")

    def test_carbohydrate_series_are_never_added_across_days(self):
        first=self.food("total","2026-12-01")
        second=self.food("available","2026-12-02")
        values=second["items"][0]["nutrients_per_100g"]
        values["carbs_available_g"]=values.pop("carbs_total_g")
        summary=d.rolling_summary([first,second],2,"2026-12-02")
        self.assertEqual(len(summary["nutrients"]),6)
        carb=summary["nutrients"]["carbs_total_g"]
        self.assertEqual(carb["mean"],{"low":10,"high":10})
        self.assertIsNone(carb["raw_mean"])
        self.assertEqual(carb["raw_missing_days"],1)
        self.assertNotIn("carbs_available_g",summary["nutrients"])
        available=d.rolling_summary([second],1,"2026-12-02")
        self.assertEqual(available["nutrients"]["carbs_available_g"]["mean"],{"low":20,"high":20})


class VisualTests(unittest.TestCase):
    @staticmethod
    def goal(kind="reference", value=200):
        return {"kind": kind, "value": value, "source": "Test <script>alert(1)</script>",
                "population": "Synthetic example", "reference_type": "Test", "review_date": "2026-11-27"}

    def test_html_escapes_data_and_has_no_nutrient_table(self):
        meal = event()
        meal["items"][0]["name"] = '<img src=x onerror="alert(1)">'
        summary = d.day_summary([meal], meal["date"])
        html = render_html(summary, {"energy_kcal": self.goal()}, "zh")
        self.assertIn("&lt;img", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<img src=x", html)
        self.assertNotIn("<table", html)
        self.assertNotIn("<script", html)
        self.assertIn('name="viewport"', html)
        self.assertIn("⚡", html)
        self.assertIn("💪", html)

    def test_unknown_nutrient_has_an_explicit_zero_filled_accounting_value(self):
        summary = n.summarize([event()])
        views = nutrient_views(summary, {"vitamin_d_ug": self.goal(value=15)})
        view = next(v for v in views if v["key"] == "vitamin_d_ug")
        self.assertEqual(view["percent_low"],0)
        self.assertEqual(view["value"], "0 µg")
        self.assertEqual(view["zero_filled_count"],3)
        self.assertFalse(summary["nutrients"]["vitamin_d_ug"]["complete"])

    def test_unquantified_sauce_is_zero_filled_without_erasing_missing_provenance(self):
        meal = event()
        meal["unquantified_items"] = [{"name": "Unknown sauce", "nutrients": ["energy_kcal", "sodium_mg"]}]
        summary = n.summarize([meal])
        self.assertFalse(summary["nutrients"]["energy_kcal"]["complete"])
        self.assertTrue(summary["nutrients"]["protein_g"]["complete"])
        view = next(v for v in nutrient_views(summary, {"energy_kcal": self.goal()}) if v["key"] == "energy_kcal")
        self.assertIsNotNone(view["percent_high"])
        self.assertEqual(view["zero_filled_count"],1)
        self.assertIn("Unknown sauce",view["zero_filled_items"])

    def test_limit_is_usage_and_overflow_not_hidden(self):
        summary = n.summarize([event()])
        targets = {"sodium_mg": self.goal("limit", 10)}
        view = next(v for v in nutrient_views(summary, targets, "en") if v["key"] == "sodium_mg")
        self.assertGreater(view["percent_low"], 100)
        self.assertIn("Limit used", view["status"])
        html = render_html(summary, {"energy_kcal": self.goal(value=100)}, "en")
        self.assertNotIn('width:640.000%', html)
        self.assertIn('width:100.000%', html)

    def test_dashboard_displays_exactly_six_groups_and_hides_other_reference_details(self):
        summary = n.summarize([event()])
        targets = {"sodium_mg": self.goal("limit", 2000)}
        views = dashboard_views(summary, targets)
        self.assertEqual([v["key"] for v in views],
                         ["energy_kcal", "protein_g", "carbs_total_g", "fat_g", "fiber_g", "vitamin_c_mg"])
        html = render_html(summary, targets)
        self.assertEqual(html.count('<article class="nutrient"'), 6)
        self.assertNotIn("sodium_mg:", html)
        self.assertNotIn('class="note"', html)

    def test_single_carbohydrate_row_uses_available_when_total_is_absent(self):
        meal = event()
        for item in meal["items"]:
            item["nutrients_per_100g"]["carbs_available_g"] = item["nutrients_per_100g"].pop("carbs_total_g")
        summary = n.summarize([meal])
        views = dashboard_views(summary)
        self.assertEqual(len(views), 6)
        carbs = [v for v in views if v["key"].startswith("carbs_")]
        self.assertEqual(len(carbs), 1)
        self.assertEqual(carbs[0]["key"], "carbs_available_g")
        self.assertEqual(summary["nutrients"]["carbs_total_g"]["known_items"], 0)

    def test_missing_reference_and_missing_food_are_explained_separately(self):
        meal = event()
        meal["unquantified_items"] = [{"name":"Sauce amount unknown", "nutrients":["energy_kcal"]}]
        summary = n.summarize([meal])
        views = dashboard_views(summary, {"energy_kcal":self.goal()}, "en")
        energy = next(v for v in views if v["key"] == "energy_kcal")
        protein = next(v for v in views if v["key"] == "protein_g")
        self.assertEqual(energy["missing_items"], [])
        self.assertEqual(energy["zero_filled_items"], ["Sauce amount unknown"])
        self.assertIn("zero-filled", energy["status"])
        self.assertIsNotNone(energy["percent_low"])
        self.assertIn("Daily reference not set", protein["reference"])
        self.assertIn("Sauce amount unknown", render_html(summary, {"energy_kcal":self.goal()}, "en"))

    def test_text_output_icons_and_intervals_without_table(self):
        meal = event()
        meal["items"][0]["amount_g"] = {"low": 50, "high": 250}
        summary = n.summarize([meal])
        report = render_markdown(summary, {"protein_g": self.goal(value=100)})
        self.assertIn("💪", report)
        self.assertIn("🌾", report)
        self.assertNotIn("| ---", report)
        self.assertIn("▒", report)

    def test_excluded_foods_do_not_block_estimated_food_comparisons(self):
        meal = event()
        meal["excluded_items"] = [{"name":"Unidentified garnish", "reason":"User does not know", "clarification":"user_requested_skip"}]
        summary = n.summarize([meal])
        view = next(v for v in dashboard_views(summary,{"protein_g":self.goal(value=100)},"en") if v["key"]=="protein_g")
        self.assertEqual(summary["item_count"],len(meal["items"]))
        self.assertIsNotNone(view["percent_low"])
        self.assertEqual(view["zero_filled_count"],1)
        self.assertIn("Unidentified garnish",render_html(summary))

    def test_all_unidentified_food_is_accounted_as_zero_with_provenance(self):
        meal = event()
        meal["items"] = []
        meal["excluded_items"] = [{"name":"Unknown food", "reason":"Still unknown after question", "clarification":"unresolved_after_question"}]
        summary = n.summarize([meal])
        view = next(v for v in dashboard_views(summary,{"protein_g":self.goal(value=100)}) if v["key"]=="protein_g")
        self.assertEqual(view["value"],"0 g")
        self.assertEqual(view["percent_low"],0)
        self.assertEqual(view["zero_filled_count"],1)
        self.assertFalse(summary["nutrients"]["protein_g"]["complete"])

    def test_accounting_zeros_leave_original_food_values_and_totals_intact(self):
        meal=event()
        meal["items"][0]["nutrients_per_100g"]["protein_g"]=None
        original=deepcopy(meal)
        result=n.summarize([meal])
        self.assertEqual(meal,original)
        entry=result["nutrients"]["protein_g"]
        self.assertEqual(entry["accounting_total"],entry["known_subtotal"])
        self.assertEqual(entry["zero_fills"],[{"item":meal["items"][0]["name"],"value":0}])
        self.assertTrue(entry["accounting_complete"])

    def test_six_targeted_rows_have_numeric_progress_even_with_missing_values(self):
        meal=event()
        for item in meal["items"]:
            item["nutrients_per_100g"]={}
        keys=("energy_kcal","protein_g","carbs_total_g","fat_g","fiber_g","vitamin_c_mg")
        targets={key:self.goal(value=100) for key in keys}
        views=dashboard_views(n.summarize([meal]),targets)
        self.assertEqual(len(views),6)
        self.assertTrue(all(view["percent_low"]==0 and view["percent_high"]==0 for view in views))
        self.assertTrue(all(view["accounting_complete"] for view in views))
        html=render_html(n.summarize([meal]),targets)
        self.assertNotIn('class="track unknown"',html)
        self.assertNotIn("食材估算未完整",html)

    def test_ordinary_food_needs_an_estimate_instead_of_silent_zero(self):
        meal = event()
        meal["items"][0]["quantity_reliable"] = False
        with self.assertRaisesRegex(ValueError,"Unreliable quantity"):
            n.summarize([meal])
        with self.assertRaisesRegex(ValueError,"conventional portion estimate"):
            n.exclude_unreliable_items(meal)
        meal["items"][0]["zero_accounting_reason"] = "unidentified"
        prepared = n.exclude_unreliable_items(meal)
        prepared["excluded_items"][0]["amount_g"] = 0
        with self.assertRaisesRegex(ValueError,"no grams or nutrient values"):
            n.summarize([prepared])
        meal = event()
        meal["items"][0].pop("amount_g")
        with self.assertRaisesRegex(ValueError,"conventional portion estimate"):
            n.exclude_unreliable_items(meal)
        meal["items"][0]["zero_accounting_reason"] = "negligible"
        prepared = n.exclude_unreliable_items(meal)
        self.assertNotIn("nutrients_per_100g",prepared["excluded_items"][0])
        self.assertNotIn("amount_g",prepared["excluded_items"][0])

    def test_unmeasured_ordinary_food_with_standard_portion_is_counted(self):
        meal = event()
        food = meal["items"][0]
        food["quantity_reliable"] = False
        food["amount_g"] = 69
        food["estimate_basis"] = 'One conventional serving; weight not measured <test>'
        prepared = n.exclude_unreliable_items(meal)
        self.assertEqual(len(prepared["items"]), len(meal["items"]))
        self.assertEqual(n.summarize([prepared])["nutrients"]["energy_kcal"]["known_subtotal"],
                         n.summarize([meal])["nutrients"]["energy_kcal"]["known_subtotal"])
        summary = d.day_summary([prepared], meal["date"])
        html = render_html(summary)
        self.assertIn("weight not measured &lt;test&gt;", html)

    def test_standard_portion_correction_replaces_zero_without_double_counting(self):
        with tempfile.TemporaryDirectory() as folder:
            meal = event()
            food = deepcopy(meal["items"][0])
            meal["items"] = []
            meal["excluded_items"] = [{"name":food["name"], "reason":"Legacy unweighed serving", "clarification":"quantity_unreliable"}]
            d.log_event(folder, meal)
            meal["items"] = [{**food, "amount_g":69, "quantity_reliable":False, "estimate_basis":"Conventional serving from a database; not weighed"}]
            meal["excluded_items"] = []
            result = d.log_event(folder, meal, replace=True)
            self.assertEqual(result["daily_summary"]["meal_count"],1)
            self.assertAlmostEqual(result["daily_summary"]["nutrients"]["energy_kcal"]["accounting_total"]["low"],69*food["nutrients_per_100g"]["energy_kcal"]/100)


if __name__ == "__main__":
    unittest.main()
