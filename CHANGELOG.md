# Changelog

## 2026-12-30: Clinical Escalation Guardrail ("Critical score without ICU")

- **Problem caught in live testing:** On Patient 43881 (Acute Pulmonary Embolism), the rule-based triage score (8) and the AI severity score (7) were both critical, yet the model chose Step-Down Unit and the app showed no warning.
- **Fix:** Added a deterministic rule that flags the case when both scores are 7 or more and the disposition is not ICU. The warning appears on the final page, in the downloaded report and in the JSON audit log. The AI's original decision is left unchanged.
- **Verification:** 62 passing tests, plus an end-to-end run with a simulated AI on the 8 / 7 case.
