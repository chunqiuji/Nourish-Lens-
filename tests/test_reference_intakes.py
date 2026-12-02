import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from reference_intakes import us_ca_teen_targets


class ReviewedReferenceTests(unittest.TestCase):
    def profile(self):
        return {"age_years":18,"height_cm":180,"weight_kg":75,"sex":"male",
                "activity_category":"inactive","smoking_status":"no"}

    def test_age_18_uses_teen_growth_energy_and_teen_fat_range(self):
        result = us_ca_teen_targets(self.profile())
        self.assertAlmostEqual(result["energy_kcal"]["value"],2966.78)
        self.assertAlmostEqual(result["protein_g"]["value"],63.75)
        self.assertEqual(result["fiber_g"]["value"],38)
        self.assertEqual(result["vitamin_c_mg"]["value"],75)
        self.assertEqual(result["fat_g"]["value"],{"low":82.41,"high":115.37})
        self.assertEqual(result["carbs_total_g"]["value"],{"low":333.76,"high":482.1})

    def test_smoking_adjustment_and_unknown_baseline_are_explicit(self):
        profile = self.profile()
        profile["smoking_status"]="yes"
        self.assertEqual(us_ca_teen_targets(profile)["vitamin_c_mg"]["value"],110)
        profile["smoking_status"]="unknown"
        goal=us_ca_teen_targets(profile)["vitamin_c_mg"]
        self.assertEqual(goal["additional_information_needed"],["smoking_status"])
        self.assertIn("baseline",goal["assumption"])

    def test_other_age_group_and_missing_activity_are_not_silently_defaulted(self):
        profile=self.profile()
        profile["age_years"]=19
        with self.assertRaises(ValueError):us_ca_teen_targets(profile)
        profile=self.profile()
        profile.pop("activity_category")
        with self.assertRaises(ValueError):us_ca_teen_targets(profile)


if __name__=="__main__":unittest.main()
