"""Run from the repo root with: python -m pytest tests"""
import glob
import json
from types import SimpleNamespace

import pandas as pd
import pytest
from pydantic import ValidationError

from core.audit import build_audit_record, save_audit_record
from core.final_decision import FinalDecision, drugs_given_together, final_decision_check, outdated_claims, severity_warning
from core.human_review import STATUS_APPROVED, build_report, find_changes, render_diff_table
from data.mimic_loader import MimicLoader, select_admission
from data.vitals_quality import LIMITS, check_vitals
from tools.medical_tools import CHECKS_NOT_DONE, first_vitals, history_tool, latest_readings, latest_vitals, medication_tool, tools_for_patient, vitals_tool

HEART_RATE, SPO2, SYSTOLIC, DIASTOLIC, RESP_RATE = 220045, 220277, 220179, 220180, 220210
DECISION = FinalDecision(
    clinical_summary="Stable.",
    final_orders=[
        {"order": "Heparin 60 U/kg IV", "status": "Give now", "replaces": "", "condition": ""},
        {"order": "Enoxaparin 1 mg/kg SC", "status": "Alternative", "replaces": "heparin", "condition": "if stable"},
    ],
    contraindications=["Active hemorrhage"],
    disposition="ICU", severity_score=8)


def readings(*rows):
    """rows of (itemid, value, time)"""
    return pd.DataFrame([
        {"row_id": i, "itemid": item, "valuenum": value, "charttime": pd.Timestamp(f"2100-01-01 {time}")}
        for i, (item, value, time) in enumerate(rows)
    ])


# ── Demo visit ──

def test_embolism_demo_uses_the_embolism_visit():
    vitals = MimicLoader().get_patient_data("43881")
    assert "ACUTE PULMONARY EMBOLISM" in history_tool._run("43881")
    assert set(vitals["hadm_id"]) == {172454}
    # The first readings are the ones printed on the case card
    first = {i: vitals[vitals["itemid"] == i]["valuenum"].iloc[0] for i in (220277, 220045, 220179, 220180)}
    assert first == {220277: 80, 220045: 112, 220179: 90, 220180: 55}
    assert "2104-10" not in vitals_tool._run("43881")


def test_other_patients_still_use_their_latest_visit():
    assert "PNEUMONIA" in MimicLoader().get_patient_history("40124")


def test_every_patient_has_vitals_and_diagnosis_from_one_visit():
    admissions = pd.read_csv("data/ADMISSIONS.csv")
    files = glob.glob("data/processed/patient_*_vitals.csv")
    assert files
    for path in files:
        patient_id = path.split("_")[1]
        visit = select_admission(admissions[admissions["subject_id"] == int(patient_id)], patient_id)
        assert set(MimicLoader().get_patient_data(patient_id)["hadm_id"]) == {visit["hadm_id"]}, patient_id


def test_patient_41976_uses_the_latest_visit_that_has_vitals():
    assert "RESPIRATORY DISTRESS" in history_tool._run("41976")
    loader = MimicLoader()
    vitals = loader.get_patient_data("41976")
    assert set(vitals["charttime"].dt.year) == {2202}
    # The dashboard used to ignore readings after the year 2200
    assert not loader.get_vitals_history(vitals, pd.Timestamp.max).empty


def test_agents_can_only_look_up_the_current_patient():
    vitals, history = tools_for_patient("43881")
    assert "Patient ID: 43881" in history.run()
    assert "patient 43881" in vitals.run()
    for tool in (vitals, history):
        assert tool.args_schema.model_json_schema().get("properties", {}) == {}


# ── Vitals checks ──

@pytest.mark.parametrize("item, value", [
    (SYSTOLIC, 0), (SYSTOLIC, -5), (SYSTOLIC, 11647), (HEART_RATE, 0), (HEART_RATE, -1), (SPO2, 0), (SPO2, 101),
])
def test_impossible_readings_are_left_out_and_recorded(item, value):
    kept, record = check_vitals(readings((item, value, "10:00"), (HEART_RATE, 80, "10:00")))
    assert list(kept["valuenum"]) == [80]
    assert record["excluded_count"] == 1 and record["flagged"] == []
    assert record["excluded"][0]["value"] == value


def test_possible_readings_are_kept():
    rows = [(SYSTOLIC, 1, "10:00"), (SYSTOLIC, 300, "10:00"), (SPO2, 1, "10:00"), (SPO2, 100, "10:00"),
            (HEART_RATE, None, "10:00"), (RESP_RATE, 0, "10:00")]
    kept, record = check_vitals(readings(*rows))
    assert len(kept) == len(rows) and record["excluded"] == [] and record["flagged"] == []


def test_zeros_in_several_vitals_are_flagged_not_hidden():
    kept, record = check_vitals(readings((HEART_RATE, 0, "10:00"), (RESP_RATE, 0, "10:05")))
    assert len(kept) == 2 and record["flagged_count"] == 1 and record["excluded_count"] == 0


def test_two_blood_pressure_zeros_are_one_disconnected_cuff():
    _, record = check_vitals(readings((SYSTOLIC, 0, "10:00"), (DIASTOLIC, 0, "10:00")))
    assert record["excluded_count"] == 2 and record["flagged_count"] == 0


def test_demo_data():
    loader = MimicLoader()
    record = loader.get_patient_data("43881").attrs["data_hygiene"]
    assert [r["row_id"] for r in record["excluded"]] == [7346762]
    # Charted minutes before this patient died
    assert loader.get_patient_data("10036").attrs["data_hygiene"]["flagged_count"] == 1
    assert "possible critical event" in vitals_tool._run("10036")


# ── Review record ──

@pytest.mark.parametrize("edit", [
    lambda plan: plan.replace("\n", "\r\n"),
    lambda plan: plan.replace("\n", "   \n") + "\n\n",
    lambda plan: plan.replace("- ", "-  ").replace("\n", "\n\n"),
    lambda plan: "\n\t" + plan,
])
def test_spacing_and_line_endings_are_not_edits(edit):
    plan = "### PLAN\n- Heparin 80 U/kg\n- Monitor aPTT"
    assert find_changes(plan, edit(plan)) == []
    assert STATUS_APPROVED in build_report(find_changes(plan, edit(plan)), "Orders", CHECKS_NOT_DONE, "", "HR 95")


def test_real_edits_are_listed_exactly():
    ai_plan = "- Heparin 80 U/kg\n- Aspirin 325mg\n- Monitor aPTT"
    reviewed = "- Heparin 60 U/kg\n- Monitor aPTT\n- Severity: 9/10 <b>"
    changes = find_changes(ai_plan, reviewed)
    assert {"before": "", "after": "- Severity: 9/10 <b>"} in changes
    report, table = build_report(changes, "Orders", CHECKS_NOT_DONE, "", "HR 95"), render_diff_table(changes)
    for text in ("Heparin 80 U/kg", "Heparin 60 U/kg", "Aspirin 325mg"):
        assert text in report and text in table
    assert "Modified by the clinician" in report
    assert "&lt;b&gt;" in table


# ── Final decision and audit log ──

def test_final_decision_rejects_bad_values():
    assert set(FinalDecision.model_fields) == {
        "clinical_summary", "final_orders", "contraindications", "disposition", "severity_score"}
    for bad in ({"severity_score": 11}, {"disposition": "Home"}):
        with pytest.raises(ValidationError):
            FinalDecision(**{**DECISION.model_dump(), **bad})


def test_alternatives_never_look_like_orders_to_give_together():
    text = DECISION.orders_text()
    assert "- **Give now, if the safety checks are clear:** Heparin 60 U/kg IV\n" in text
    assert "- **Alternative:** Enoxaparin 1 mg/kg SC (instead of heparin; if stable)" in text
    assert "- Active hemorrhage" in text
    for status in ("Alternative", "Later step", "Only if needed"):
        with pytest.raises(ValidationError):
            FinalDecision(**{**DECISION.model_dump(),
                             "final_orders": [{"order": "Enoxaparin", "status": status, "replaces": "", "condition": " "}]})


@pytest.mark.parametrize("orders, safe", [
    ([("Rivaroxaban 15 mg", "Later step"), ("Warfarin, INR 2-3", "Later step")], False),
    ([("Heparin 80 U/kg", "Give now"), ("Enoxaparin (LMWH) 1 mg/kg", "Give now")], False),
    ([("Rivaroxaban 15 mg", "Later step"), ("Warfarin, INR 2-3", "Alternative")], True),
    ([("Heparin bolus", "Give now"), ("Heparin infusion", "Give now")], True),
    ([("Heparin 80 U/kg", "Give now"), ("Warfarin, overlapping with heparin", "Later step")], True),
    ([("Enoxaparin (LMWH)", "Give now"), ("Check INR for warfarin", "Monitoring")], True),
])
def test_two_drugs_of_the_same_type_are_never_both_ordered(orders, safe):
    decision = FinalDecision(**{**DECISION.model_dump(), "final_orders": [
        {"order": o, "status": s, "replaces": "other", "condition": "when stable"} for o, s in orders]})
    assert (drugs_given_together(decision) == []) == safe


def test_protocol_contraindications_are_word_for_word():
    text = medication_tool.contraindications("Acute Pulmonary Embolism")
    assert text.startswith("Anticoagulation contraindicated if active hemorrhage") and "(HIT)" in text
    assert text in medication_tool._run("Acute Pulmonary Embolism")
    assert text in build_report([], "Orders", CHECKS_NOT_DONE, text, "HR 95")
    assert medication_tool.contraindications("Sprained ankle") == ""
    assert "No specific protocol" in medication_tool._run("Sprained ankle")


def test_ai_is_not_told_about_the_review():
    schema = json.dumps(FinalDecision.model_json_schema()).lower()
    for word in ("review", "human", "clinician", "override"):
        assert word not in schema


def test_latest_vitals_come_from_the_last_reading():
    assert "Heart rate 95 bpm (26 Sep 14:00)" in latest_vitals("43881")
    assert latest_vitals("99999999") == "No vitals recorded"


def test_first_vitals_come_from_the_first_reading():
    text = first_vitals("43881")
    for part in ("Heart rate 112 bpm", "Systolic BP 90 mmHg", "SpO2 80 %"):
        assert part in text
    assert first_vitals("99999999") == "No vitals recorded"


def test_first_and_latest_vitals_are_from_the_same_visit():
    # This patient's file holds visits from February and August
    assert "Feb" not in first_vitals("40124") and "Aug" in first_vitals("40124")


@pytest.mark.parametrize("summary, outdated", [
    # From a real run on the live app, when the latest heart rate and SpO2 were both 95
    ("Acute pulmonary embolism, evidenced by tachycardia and decreased oxygen saturation.", 2),
    ("The patient is hypotensive.", 1),
    ("Heart rate is 95 bpm and SpO2 is 95%.", 0),
    ("Presented with tachycardia, hypoxia and hypotension on arrival. Heart rate is now 95 bpm.", 0),
    ("Tachycardia earlier (111 bpm), now 95 bpm. At risk of hypotension.", 0),
])
def test_summary_is_compared_with_the_latest_vitals(summary, outdated):
    assert len(outdated_claims(summary, latest_readings("43881"))) == outdated


def test_true_abnormal_vitals_are_not_called_outdated():
    now = {"Heart rate": (120, "bpm", None), "SpO2": (85, "%", None), "Systolic BP": (80, "mmHg", None)}
    assert outdated_claims("Tachycardia, hypoxia and hypotension.", now) == []
    assert outdated_claims("Tachycardia.", {}) == []


def test_outdated_summary_is_sent_back_once_but_unsafe_orders_every_time():
    def answer(**changes):
        return SimpleNamespace(pydantic=FinalDecision(**{**DECISION.model_dump(), **changes}))
    check = final_decision_check(latest_readings("43881"))
    outdated = answer(clinical_summary="Marked tachycardia.")
    ok, feedback = check(outdated)
    assert not ok and "latest Heart rate is 95 bpm" in feedback
    assert check(outdated)[0]
    unsafe = answer(final_orders=[{"order": drug, "status": "Give now", "replaces": "", "condition": ""}
                                  for drug in ("Heparin", "Enoxaparin")])
    assert not check(unsafe)[0] and not check(unsafe)[0]


@pytest.mark.parametrize("disposition, score, urgency", [
    ("ICU", 8, "high"), ("ICU", 3, "high"), ("General Ward", 7, "high"),
    ("Step-Down Unit", 2, "medium"), ("General Ward", 4, "medium"), ("General Ward", 3, "low"),
])
def test_urgency_colour_follows_the_final_decision(disposition, score, urgency):
    decision = FinalDecision(**{**DECISION.model_dump(), "disposition": disposition, "severity_score": score})
    assert decision.urgency() == urgency
    assert decision.urgency(always_high=True) == "high"


@pytest.mark.parametrize("triage, ai, warned", [(8, 6, True), (5, 8, True), (3, 4, True), (8, 8, False), (8, 7, False)])
def test_different_severity_levels_are_pointed_out(triage, ai, warned):
    # 8 and 6 are from a real run on the live app
    text = severity_warning(triage, FinalDecision(**{**DECISION.model_dump(), "severity_score": ai}))
    assert bool(text) == warned
    if warned:
        assert f"{triage}/10" in text and f"{ai}/10" in text and "ICU" in text


@pytest.mark.parametrize("triage, ai, disposition, warned", [
    (8, 7, "Step-Down Unit", True),  # from a real run on the live app
    (8, 8, "General Ward", True), (8, 7, "ICU", False), (5, 5, "Step-Down Unit", False),
])
def test_critical_score_without_icu_is_pointed_out(triage, ai, disposition, warned):
    text = severity_warning(triage, FinalDecision(**{
        **DECISION.model_dump(), "severity_score": ai, "disposition": disposition}))
    assert text.startswith("Critical score without ICU") == warned
    assert bool(text) == warned


@pytest.mark.parametrize("text", ["Intensive Care Unit", "Medical ICU (MICU)", "Transfer to ICU", "icu"])
def test_icu_can_only_be_written_one_way(text):
    # So the ICU check cannot be fooled by other wording
    with pytest.raises(ValidationError):
        FinalDecision(**{**DECISION.model_dump(), "disposition": text})


@pytest.mark.parametrize("triage, changes, expected", [
    (8, {"severity_score": 7, "disposition": "Step-Down Unit"}, ["Critical score without ICU"]),
    (8, {"severity_score": 6}, ["The severity scores do not agree"]),
    (8, {"clinical_summary": "Marked tachycardia."}, ["The AI summary does not match"]),
    (8, {}, []),
])
def test_audit_log_records_the_warnings(triage, changes, expected):
    decision = FinalDecision(**{**DECISION.model_dump(), **changes})
    record = build_audit_record("43881", "Embolism", "a", "a", decision, triage_score=triage)
    assert record["triage_score"] == triage
    assert len(record["warnings"]) == len(expected)
    assert all(text.startswith(start) for text, start in zip(record["warnings"], expected))


def test_doses_without_a_protocol_are_flagged():
    text = medication_tool.no_protocol_warning("Respiratory Distress")
    assert text.startswith("No protocol matched")
    assert medication_tool.no_protocol_warning("Acute Pulmonary Embolism") == ""
    assert text in build_audit_record("41976", "Respiratory Distress", "a", "a", DECISION)["warnings"]
    assert text in build_report([], "Orders", CHECKS_NOT_DONE, "", "HR 87", no_protocol=text)
    assert "No protocol" not in build_report([], "Orders", CHECKS_NOT_DONE, "", "HR 95")


def test_sample_logs_match_the_current_format():
    record = build_audit_record("43881", "Embolism", "a", "b", DECISION, {})
    logs = glob.glob("logs/audit_patient_*.json")
    assert logs
    for path in logs:
        saved = json.load(open(path, encoding="utf-8"))
        # The sample is a real run from before these two fields were added, so it is left as it was
        assert set(saved) | {"triage_score", "warnings"} == set(record)
        FinalDecision(**saved["final_decision"])


def test_missing_safety_checks_are_always_stated():
    report = build_report([], "Orders", CHECKS_NOT_DONE, "", "HR 95")
    assert "Not checked by the AI" in report and "- Allergies" in report
    _, history = tools_for_patient("43881")
    assert "NOT IN THIS RECORD: Allergies" in history.run()


def test_audit_log_format(tmp_path):
    hygiene = MimicLoader().get_patient_data("43881").attrs["data_hygiene"]
    record = build_audit_record("43881", "Embolism", "- Heparin 80 U/kg", "- Heparin 60 U/kg", DECISION, hygiene)
    saved = json.load(open(save_audit_record(record, tmp_path), encoding="utf-8"))
    assert saved["ai_plan"] == "- Heparin 80 U/kg"
    assert saved["reviewed_plan"] == "- Heparin 60 U/kg"
    assert saved["changes"] == [{"before": "- Heparin 80 U/kg", "after": "- Heparin 60 U/kg"}]
    assert saved["checks_not_done"] == CHECKS_NOT_DONE
    assert saved["final_decision"] == DECISION.model_dump()
    assert saved["data_hygiene"]["excluded_count"] == 1
    assert saved["data_hygiene"]["limits"]["SpO2"] == list(LIMITS["SpO2"][:2])
