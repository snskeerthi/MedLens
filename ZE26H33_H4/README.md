# MedLens | ZENITH ’26 HC-04

MedLens helps a clinician review synthetic, multi-prescriber medication lists. It maps each entry to its ingredients, finds four types of potential problems, and shows the source lines, rationale, severity, confidence and an action for review. It uses the H4 exercise tables exclusively. Never use real patient data. A clinician decides. Escalate serious or uncertain findings to the prescribing clinician or pharmacist.

## Run the demo

1. Extract this project. Use Python 3.9 or later (tested with 3.13.7). The application, checker and verification script use only the standard library. No API keys, external services or downloaded models are required.
2. Obtain the [official challenge pack](https://www.zenith2k26.tech/packs/H4_Medication_Safety_Checker.zip). Keep the original ZIP in Downloads or place it inside FULL_CODE. Alternatively, copy its extracted data directory to FULL_CODE/data. The extracted directory takes priority.
3. Double-click FULL_CODE/Start.cmd on Windows or run the following from the project root.

    python FULL_CODE/app.py

The browser opens a loopback address printed by the terminal. Stop with Ctrl+C. The app keeps no case database. Choose Combination product and expand a source entry. Compare Stopped medicine. Edit a fictional list, separating entries with line breaks or semicolons, then select Review medications. Use Clear to start a new case. The fields focus on the variables used by H4 rules. Age, sex, weight and prescriber count do not enter these rules.

To create a read-only six-case HTML preview, run:

    python FULL_CODE/app.py --export MedLens.html

### Patient-aware demo features

- **Patient details.** Search a patient ID and select Load patient. The record comes from the pack's patients_train.csv and patients_test.csv (5,000 records, read-only, no duplicates). Values are shown exactly as stored. The database has no names, so the name shows as "Not recorded in database".
- **Patient-specific assessment.** The same medicines give different results for different patients, driven by diagnoses, allergies, eGFR, pregnancy and the current list. Age and polypharmacy appear as context notes only, because the exercise tables have no age rules.
- **Results.** Each finding shows what was detected, why it matters, the patient factor involved, the source table and the action.
- **Composition and flowchart.** An ingredient table and an interactive flowchart run Medication → Ingredient → Patient profile → Risk factor → Risk level → Recommendation.
- **Clear button.** Clear now empties only the medication list and the results. It no longer resets the top-right sample dropdown or the selected patient.

All of this lives in FULL_CODE/insights.py and the demo page. engine.py and the batch pipeline are unchanged, so the submission CSVs and evaluate.py scores are identical before and after (development primary score 0.9947 both times).

## Reproduce the submission

Run from the project root. The first command overwrites the two CSVs in submission. The second verifies the entry multiset, vocabulary, alert uniqueness, required values, selected boundary cases and local HTTP responses.

    python FULL_CODE/engine.py test submission
    python FULL_CODE/app.py --check --pack PACK

`--check` loads the organisers' evaluate.py unchanged and applies its own format validation to both CSVs. It also checks that every test entry and patient is covered and that every drug name is in drug_reference.csv. It replaces the older FULL_CODE/verify.py, which still works for the demo self-tests.

The submitted files cover 3,500 patients, 20,867 written entries and 5,701 alerts. A patient without an emitted alert has no prediction row. No test records were labelled by hand. Keep the original pack out of the submitted ZIP. Use the registered team ID in the archive name.

## Development evaluation

**Near-miss recall 100% (15/15). Resolution accuracy for misspelled entries 98.44%.** Primary score 0.994744. Serious recall 181/182, precision 485/486, severity-aware recall 99.59%, ingredient resolution 1,662/1,666. See FULL_CODE/development_score.json for the official report. The test labels are hidden.

The validation command assigns a patient to development when the integer SHA-256 digest of the patient ID modulo five equals zero. The alias counts and frequency priors exclude those 281 patients. Patterns were informed by the public training data, and development errors were inspected to refine handling of discontinued entries and abbreviations. These are tuning results and may overstate generalization. The small near-miss sample is especially uncertain. Final test generation uses the full public training set.

Extract the organizer pack separately and install pandas and numpy for its scorer (tested with 2.3.2 and 2.3.3 respectively). Replace PACK below with the directory containing evaluate.py.

    python FULL_CODE/app.py --evaluate validation --pack PACK

This builds the held-out predictions, scores them with the official evaluate.py, and prints two confusion matrices: TP/FP/FN by issue type, and true vs predicted severity. It writes validation/score.json, validation/confusion_matrix.json and FULL_CODE/development_score.json. If the pack zip sits in FULL_CODE or Downloads, --pack can be omitted.

Development confusion matrix (281 held-out patients, minor alerts withheld):

| issue_type | TP | FP | FN (non-minor) | FN (minor, withheld) |
|---|---|---|---|---|
| interaction | 279 | 0 | 2 | 48 |
| duplicate_therapy | 45 | 1 | 0 | 55 |
| renal_dose | 120 | 0 | 0 | 13 |
| contraindication | 41 | 0 | 0 | 0 |
| **Total** | **485** | **1** | **2** | **116** |

Severity: all 485 matched alerts carry the exact true severity (16 contraindicated, 165 major, 304 moderate). One major and one moderate issue were missed. There was one false moderate alert.

Add --minor to the command to compare all severities. With minor alerts included, the development score fell to 0.9434 because each correct minor alert adds 0.25 noise units. The competition export omits minor alerts. The interactive demo shows all detected severities.

## Method and limits

- Split entries while retaining original text and order. Strip common prefixes and dosage text for lookup. Look up canonical names and combination brands, then training aliases. For unseen forms, shortlist by shared character pairs and rank by sequence similarity, prefix agreement and a capped frequency prior. Resolve stopped entries for the CSV and omit them from current therapy checks. Old Rx alone prompts verification and remains in scope.
- Check distinct ingredient pairs against the interaction table. Count duplicates across separate entries. Pick the strictest applicable recorded eGFR tier using a strict less-than comparison. Missing eGFR skips renal checks. Match diagnosis and allergy phrases with negation handling. Include pregnancy table rows and exercise D/X categories. Keep the highest severity per issue and ingredient set.
- Match confidence uses 0.99 for dictionary hits, 0.96 times observed agreement for learned names and a capped similarity estimate for approximate matches. Each alert reports its weakest supporting ingredient match. These heuristics do not measure the probability of harm or diagnosis accuracy.
- Similar names, truncations, unusual strengths, negation within mixed clauses and ambiguous history can yield incorrect matches or omissions. Verify the original record, allergy context, kidney data and current use. The limited tables and simplified pregnancy categories are for this synthetic exercise only. A blank report cannot establish safety.

## Sources and tools

The [HC-04 brief](https://www.zenith2k26.tech/problem-statements/?id=HC-04), organizer-supplied reference tables, synthetic training labels and official scorer define the task. Suggested actions come from the exercise tables or generic review prompts. Codex assisted with implementation, documentation and testing. The project contains the demo and pipeline under FULL_CODE and machine-generated outputs under submission.
