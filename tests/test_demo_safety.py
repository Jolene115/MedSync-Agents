"""Run from the repo root with: python -m pytest tests"""
import json

from core.human_review import build_report, find_changes, remove_ai_override_claims
from data.mimic_loader import MimicLoader
from tools.medical_tools import history_tool, vitals_tool

SAVED_LOG = "logs/audit_patient_43881_20260405_153114.json"


def test_embolism_demo_uses_the_embolism_visit():
    loader = MimicLoader()
    assert "ACUTE PULMONARY EMBOLISM" in history_tool._run("43881")
    vitals = loader.get_patient_data("43881")
    assert set(vitals["hadm_id"]) == {172454}
    # The first readings are the ones printed on the case card
    first = {i: vitals[vitals["itemid"] == i]["valuenum"].iloc[0] for i in (220277, 220045, 220179, 220180)}
    assert first == {220277: 80, 220045: 112, 220179: 90, 220180: 55}
    assert "2104-10" not in vitals_tool._run("43881")


def test_other_patients_still_use_their_latest_visit():
    assert "PNEUMONIA" in MimicLoader().get_patient_history("40124")


def test_unchanged_plan_is_never_reported_as_an_override():
    log = json.load(open(SAVED_LOG))
    plan = log["clinician_reviewed_plan"]
    changes = find_changes(plan, plan.replace("\n", "\r\n") + "\n")
    assert changes == []
    report = build_report(changes, remove_ai_override_claims(log["final_ward_coordinator_output"]))
    assert "No changes were made" in report
    assert "override" not in report.lower()
    assert "modified by" not in report.lower()
    assert "Pantoprazole 80mg" in report and "9/10" in report


def test_real_edits_are_listed_exactly():
    ai_plan = "- Heparin 80 U/kg\n- Aspirin 325mg\n- Monitor aPTT"
    reviewed = "- Heparin 60 U/kg\n- Monitor aPTT\n- Severity: 9/10"
    changes = find_changes(ai_plan, reviewed)
    assert {"before": "", "after": "- Severity: 9/10"} in changes
    report = build_report(changes, "Orders")
    for text in ("modified by the Human Consultant", "Heparin 80 U/kg", "Heparin 60 U/kg", "Aspirin 325mg"):
        assert text in report


def test_removing_a_claim_keeps_clinical_content():
    assert remove_ai_override_claims("- Heparin 5000 U (per human override)") == "- Heparin 5000 U"
    text = "Per human override, the Dose was updated to 2.5 mg. Check INR daily."
    assert remove_ai_override_claims(text) == "Check INR daily."
