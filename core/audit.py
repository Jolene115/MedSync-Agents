"""The audit log saved for each finished case."""
import json
import os
from datetime import datetime

from core.human_review import find_changes, review_status
from tools.medical_tools import CHECKS_NOT_DONE, medication_tool


def build_audit_record(patient_id, diagnosis, ai_plan, reviewed_plan, decision, data_hygiene=None):
    """`decision` is the Ward Coordinator's FinalDecision."""
    changes = find_changes(ai_plan, reviewed_plan)
    return {
        "patient_id": str(patient_id),
        "timestamp": datetime.now().isoformat(),
        "diagnosis": diagnosis,
        "ai_plan": ai_plan,
        "reviewed_plan": reviewed_plan,
        "changes": changes,
        "review_status": review_status(changes),
        "checks_not_done": CHECKS_NOT_DONE,
        "protocol_contraindications": medication_tool.contraindications(diagnosis),
        "final_decision": decision.model_dump(),
        "data_hygiene": data_hygiene,
    }


def save_audit_record(record, folder="logs"):
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(folder, f"audit_patient_{record['patient_id']}_{stamp}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=4, ensure_ascii=False)
    return path
