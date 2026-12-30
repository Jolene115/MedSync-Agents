import os
from core.crew import HospitalSystem
from core.final_decision import outdated_claims
from core.human_review import build_report, find_changes
from tools.medical_tools import CHECKS_NOT_DONE, latest_readings, latest_vitals, medication_tool
from data.mimic_loader import MimicLoader
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

def main():
    print("## Welcome to the MedSync Agents: Hospital Multi-Agent Coordination Platform")
    print("-------------------------------------------------------------")
    
    # Default to 40124 (Our processed patient)
    patient_id = input("Enter Patient ID (Default: 40124): ") or "40124"
    
    print(f"\n[INFO] Starting Simulation for Patient: {patient_id}...\n")
    
    history = MimicLoader().get_patient_history(patient_id)
    diagnosis = next((line.split(": ", 1)[1] for line in history.splitlines()
                      if line.startswith("Admission Diagnosis: ")), "Unknown")
    contraindications = medication_tool.contraindications(diagnosis)

    hospital_system = HospitalSystem()
    ai_plan = str(hospital_system.run_initial_phase(patient_id=patient_id, diagnosis=diagnosis))
    
    print("\n[HITL] Pharmacist's Proposed Plan:")
    print(ai_plan)
    print(f"\n[NOT CHECKED BY THE AI] {'; '.join(CHECKS_NOT_DONE)}")
    if contraindications:
        print(f"[CONTRAINDICATIONS IN THE PROTOCOL] {contraindications}")
    reviewed_plan = input("\nEdit the plan or press Enter to approve as-is: ") or ai_plan
    
    decision = hospital_system.run_final_phase(patient_id=patient_id, reviewed_plan=reviewed_plan)
    
    print("\n\n########################")
    print("## FINAL COORDINATION RESULT ##")
    print("########################\n")
    print(f"Severity Score: {decision.severity_score}/10\n")
    print(build_report(find_changes(ai_plan, reviewed_plan), decision.orders_text(), CHECKS_NOT_DONE,
                       contraindications, latest_vitals(patient_id),
                       outdated_claims(decision.clinical_summary, latest_readings(patient_id))))

if __name__ == "__main__":
    main()
