"""Reviewed US/Canada DRI comparison builder for ages 14–18, not a deficit plan."""

from nutrition import iso_day, number, validate_targets

ENERGY_SOURCE = "https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/dietary-reference-intakes/tables/equations-estimate-energy-requirement.html"
MACRO_SOURCE = "https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/dietary-reference-intakes/tables/reference-values-macronutrients.html"
VITAMIN_C_SOURCE = "https://ods.od.nih.gov/factsheets/VitaminC-HealthProfessional/"
REVIEWED_ON = "2026-11-27"

# EER 2023, age 14 to <19, cm/kg. Final +20 is growth energy.
EQUATIONS = {
    "male": {
        "inactive": (-447.51, 3.68, 13.01, 13.15),
        "low_active": (19.12, 3.68, 8.62, 20.28),
        "active": (-388.19, 3.68, 12.66, 20.46),
        "very_active": (-671.75, 3.68, 15.38, 23.25),
    },
    "female": {
        "inactive": (55.59, -22.25, 8.43, 17.07),
        "low_active": (-297.54, -22.25, 12.77, 14.73),
        "active": (-189.55, -22.25, 11.74, 18.34),
        "very_active": (-709.59, -22.25, 18.22, 14.25),
    },
}


def us_ca_teen_targets(profile, reviewed_on=REVIEWED_ON):
    iso_day(reviewed_on)
    age = number(profile.get("age_years"))
    height = number(profile.get("height_cm"))
    weight = number(profile.get("weight_kg"))
    if not 14 <= age < 19:
        raise ValueError("This reviewed reference set covers ages 14–18 only; retrieve the applicable official age group")
    sex = profile.get("sex")
    activity = profile.get("activity_category")
    if sex not in EQUATIONS or activity not in EQUATIONS[sex]:
        raise ValueError("US/Canada energy comparison needs the equation's sex input and activity_category")
    if height <= 0 or weight <= 0:
        raise ValueError("Positive height and weight required")
    intercept, age_factor, height_factor, weight_factor = EQUATIONS[sex][activity]
    eer = intercept + age_factor * age + height_factor * height + weight_factor * weight + 20
    smoking = profile.get("smoking_status", "unknown")
    if smoking not in {"yes", "no", "unknown"}:
        raise ValueError("smoking_status must be yes, no or unknown")
    vitamin_c = (75 if sex == "male" else 65) + (35 if smoking == "yes" else 0)
    population = f"US/Canada general healthy {sex}, age 14–18; comparisons for usual intake, not a therapeutic plan"

    def goal(kind, value, source, reference_type, **extra):
        return {"kind":kind, "value":value, "source":source, "population":population,
                "reference_type":reference_type, "review_date":reviewed_on,
                "profile_dependent":True, **extra}

    targets = {
        "energy_kcal": goal("reference", round(eer,2), ENERGY_SOURCE,
                            f"2023 EER prediction; activity={activity}; not measured expenditure or a calorie-deficit target",
                            assumption=profile.get("activity_category_basis", "Activity category supplied to the calculator"),
                            calculation=f"{intercept} + {age_factor}×{age} + {height_factor}×{height} + {weight_factor}×{weight} + 20; activity={activity}"),
        "protein_g": goal("reference", round(0.85*weight,2), MACRO_SOURCE,
                          "Weight-normalized DRI protein reference: 0.85 g/kg/day; distinct from the table's reference-weight absolute RDA",
                          calculation=f"0.85 g/kg × {weight} kg"),
        "carbs_total_g": goal("range", {"low":round(eer*0.45/4,2),"high":round(eer*0.65/4,2)}, MACRO_SOURCE,
                              "AMDR: 45–65% of energy, converted with 4 kcal/g"),
        "fat_g": goal("range", {"low":round(eer*0.25/9,2),"high":round(eer*0.35/9,2)}, MACRO_SOURCE,
                      "Age 4–18 AMDR: 25–35% of energy, converted with 9 kcal/g"),
        "fiber_g": goal("reference", 38 if sex=="male" else 26, MACRO_SOURCE,
                        "AI for total fibre, age 14–18; food-only dietary fibre is a partial comparison if functional fibre is unrecorded"),
        "vitamin_c_mg": goal("reference", vitamin_c, VITAMIN_C_SOURCE,
                             "RDA age 14–18; smokers +35 mg/day",
                             additional_information_needed=["smoking_status"] if smoking=="unknown" else [],
                             assumption="Non-smoker baseline pending smoking status" if smoking=="unknown" else f"Smoking status: {smoking}"),
    }
    return validate_targets(targets)
