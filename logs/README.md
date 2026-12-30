# Audit logs

The app saves one JSON file here for each finished case (see `core/audit.py`).

`audit_patient_43881_20261229_210348.json` is a sample from a real run with OpenAI (`gpt-4o-mini` and `gpt-4o`), on de-identified MIMIC-III demo data. A test script approved the plan without edits, so it is not a real clinician's decision.

**Known problem in this sample:** the AI summary says a heart rate of 111 bpm suggests "potential hemodynamic instability". That was an earlier reading, and the last one was 95 bpm. The app now shows the latest vitals from the chart beside the summary, and gives them to the AI.

This sample was made before `triage_score` and `warnings` were added to the log. Newer logs have both.

Logs in the old format are in `archive/`.
