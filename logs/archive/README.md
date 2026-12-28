# Old audit logs

These two logs were saved on 5 April 2026, before two fixes, so do not use them as examples of what the app does now:

- They use the old format, with no `ai_plan`, `reviewed_plan` or `changes`.
- They say the clinician changed the severity. The AI wrote that claim, and nothing in the log backs it up.
- Patient 43881 is now shown with the pulmonary embolism visit, not the GI bleed visit.

They are kept as a record. New logs are saved in `logs/` in the current format (see `core/audit.py`).
