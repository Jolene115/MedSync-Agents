# Changelog

## 2026-12-30: Warning when no protocol matches the diagnosis

- **Problem caught in live testing:** On Patient 41976 (Respiratory Distress), the AI gave doses for albuterol and methylprednisolone. The app has no protocol for that diagnosis, and the page did not say so.
- **Fix:** Added a deterministic warning that asks the clinician to check every drug and dose. It appears before approval, on the final page, in the downloaded report and in the JSON audit log. It applies to 74 of the 99 patients.
- **Verification:** 68 passing tests, plus end-to-end runs with a simulated AI on Patients 41976 and 43881.

## 2026-12-30: Clinical Escalation Guardrail ("Critical score without ICU")

- **Problem caught in live testing:** On Patient 43881 (Acute Pulmonary Embolism), the rule-based triage score (8) and the AI severity score (7) were both critical, yet the model chose Step-Down Unit and the app showed no warning.
- **Fix:** Added a deterministic rule that flags the case when both scores are 7 or more and the disposition is not ICU. The warning appears on the final page, in the downloaded report and in the JSON audit log. The AI's original decision is left unchanged.
- **Verification:** 62 passing tests, plus an end-to-end run with a simulated AI on the 8 / 7 case.
