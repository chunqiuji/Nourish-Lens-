# Reviewed US/Canada references / 美加参考

Reviewed 2026-11-27. Scope: generally healthy ages 14–18, with equation sex input and activity category supplied. This is a comparison set, not a treatment plan or a weight-loss calorie prescription. It is intentionally narrower than the skill's global conversational capability.

- [Health Canada EER equations](https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/dietary-reference-intakes/tables/equations-estimate-energy-requirement.html): use the age 14 to <19 equations (2023 energy review), including growth energy. Height is in cm, weight in kg. The four PA categories are inactive, low active, active and very active. Do not silently choose a category when unknown; a provisional mapping from a user's description must be stated. An EER is a prediction, not measured individual expenditure, and should be reviewed against actual activity and longer-term weight trends.
- [Health Canada macronutrient tables](https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/dietary-reference-intakes/tables/reference-values-macronutrients.html): ages 14–18 use 0.85 g/kg for the weight-normalized protein reference, and sex-specific total-fibre AI. The absolute protein RDA shown in the table uses reference body weight; do not present a calculation using the user's own weight as that table's absolute number. Carbohydrate AMDR is 45–65% of energy; ages 4–18 fat AMDR is 25–35%. Convert to gram ranges using 4 and 9 kcal/g respectively. They are ranges, not six independently maximized quotas. Total fibre includes dietary and functional fibre; food-only records may not cover both.
- [NIH vitamin C](https://ods.od.nih.gov/factsheets/VitaminC-HealthProfessional/): apply the correct age/sex RDA and the additional amount for smokers. If smoking status is unknown, explicitly mark a non-smoker baseline and ask for the missing input; never claim a personal adjustment was confirmed.

```bash
python scripts/daily.py profile --activity-category inactive --smoking no --standard us-ca-14-18
```

Existing age, height, weight and sex are reused. Optional flags update a profile only when justified by the user's answers/context. This command computes and saves six sourced references. With another age group, the helper stops and requests a verified applicable source; the host AI can still prepare a sourced target JSON and use `--targets`.
