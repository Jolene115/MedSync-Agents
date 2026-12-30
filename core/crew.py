from functools import partial

from crewai import Crew, Task, Process
from agents.hospital_agents import HospitalAgents
from core.final_decision import FinalDecision, final_decision_check
from tools.medical_tools import (
    first_vitals, escalation_tool, latest_readings, latest_vitals, medication_tool, tools_for_patient)

def report_steps(agents, step_callback):
    """Makes each agent call step_callback(agent_role, step_output). CrewAI does not say
    which agent a step came from, and the text can mention other agents."""
    if step_callback:
        for agent in agents:
            agent.step_callback = partial(step_callback, agent.role)


class HospitalSystem:
    def __init__(self):
        self.agents = HospitalAgents()

    def run_initial_phase(self, patient_id, diagnosis="Unknown", step_callback=None):
        # 1. Define Agents
        nurse = self.agents.triage_nurse()
        specialist = self.agents.diagnostic_specialist()
        pharmacist = self.agents.clinical_pharmacist()
        report_steps([nurse, specialist, pharmacist], step_callback)

        # 2. Define Tasks
        vitals_tool, history_tool = tools_for_patient(patient_id)
        vitals_now = (
            f"First recorded vitals of this visit: {first_vitals(patient_id)}.\nLatest vitals: {latest_vitals(patient_id)}.\n"
            "Only call a vital abnormal now if its latest value is abnormal. Give the time of any earlier value you "
            "mention. Judge how serious the case is from the diagnosis, the first vitals and the latest vitals "
            "together. Vitals that look better now do not by themselves make the case low risk."
        )
        format_rules = "Format Rules: Use clear Markdown headers (###) for each section. Use bullet points for vital readings. NEVER use escaped characters like \\n in your final answer; provide raw, readable text that a human doctor can immediately act upon.\n\nCRITICAL: You MUST end your response with exactly these two sections:\n### KEY FINDING:\n(One sentence summarizing the single most important clinical finding)\n### RECOMMENDATION:\n(One actionable sentence for the next clinician in the chain)"

        # Task 1: Monitoring
        monitor_task = Task(
            description=f'As the Triage Nurse, begin by identifying yourself and stating your task: monitoring vitals for Subject {patient_id}. Analyze these vitals and flag any anomalies for the team. Do not assume a diagnosis.\n\n{vitals_now}\n\n{format_rules}',
            expected_output='A report on the current vitals, identified trends, and any flagged anomalies based on a single tool reading. MUST end with ### KEY FINDING: and ### RECOMMENDATION: sections.',
            agent=nurse,
            tools=[vitals_tool]
        )

        # Task 2: Diagnosis
        diagnosis_task = Task(
            description=f'As the Diagnostic Specialist, you must acknowledge the work done by the Triage Nurse for Subject {patient_id}. Read the diagnosis from the patient history. Compare it to the Nurse\'s flags. Provide a Differential Diagnosis for this {diagnosis} case. Your output must be clear for the Pharmacist.\n\n{vitals_now}\n\n{format_rules}',
            expected_output='A definitive diagnostic assessment, a differential diagnosis ruling out other conditions, and a severity level (Low, Medium, High). MUST end with ### KEY FINDING: and ### RECOMMENDATION: sections.',
            agent=specialist,
            context=[monitor_task],
            tools=[history_tool]
        )

        # Task 3: Pharmacy Review
        pharmacy_task = Task(
            description=f'As the Clinical Pharmacist, you must acknowledge the work done by the Diagnostic Specialist. The Pharmacist\'s output is a MANDATORY prerequisite for the Ward Coordinator. Review the Specialist\'s diagnosis. Recommend a medication plan based on {diagnosis}. Crucial: Perform a safety check against the current vitals and history of Subject {patient_id}. The history tool lists what is not in the record. Say in the plan that those checks still have to be done by the clinician, and never suggest that they came back clear. If a lookup fails, say so.\n\n{vitals_now}\n\n{format_rules}',
            expected_output='A treatment plan outlining the prescribed medication, validated side effects context, dosage, and rationale considering the patient history. MUST end with ### KEY FINDING: and ### RECOMMENDATION: sections.',
            agent=pharmacist,
            context=[diagnosis_task],
            tools=[medication_tool, history_tool]
        )

        # 3. Create Crew (Phase 1)
        initial_crew = Crew(
            agents=[nurse, specialist, pharmacist],
            tasks=[monitor_task, diagnosis_task, pharmacy_task],
            process=Process.sequential,
            verbose=True
        )

        result = initial_crew.kickoff()
        return result

    def run_final_phase(self, patient_id, reviewed_plan, step_callback=None):
        """Finalizes the reviewed plan. Returns a FinalDecision.
        The coordinator is not told whether a human changed the plan, so it cannot make claims
        about that. core.human_review adds the exact record of the review to the report."""
        coordinator = self.agents.ward_coordinator()
        report_steps([coordinator], step_callback)

        # Task 4: Coordination
        coordination_task = Task(
            description=(
                f"Task Contract: You are the Ward Coordinator. Your primary directive is to finalize the "
                f"orders and level of care for Patient {patient_id}.\n\n"
                f"Plan to finalize:\n{reviewed_plan}\n\n"
                f"First recorded vitals of this visit: {first_vitals(patient_id)}\n"
                f"Latest vitals: {latest_vitals(patient_id)}\n\n"
                "Instructions:\n"
                "1. Follow the plan exactly. Do not add, drop or change a medication, dose, severity score or "
                "level of care that it gives.\n"
                "2. If the plan gives a severity score or level of care, use it. If not, assess it "
                "from the diagnosis, the first vitals and the latest vitals together. Vitals that look better now do "
                "not by themselves make the case low risk.\n"
                "3. Keep every choice and condition in the plan. If it offers a drug as an alternative, as a later step "
                "or only in some cases, say so on that order. Drugs that replace each other must never look like they "
                "are given together.\n"
                "   Copy every contraindication, dose limit and missing check from the plan into the contraindications. "
                "Keep every monitoring target, such as a lab range.\n"
                "4. Log the decision with the escalation tool once.\n"
                "5. Write only about the patient's care. Do not write about how the plan was made, reviewed, "
                "approved or changed.\n"
                "6. In the summary, use the latest vitals above, even where the plan describes earlier ones. "
                "Do not add a clinical conclusion that is not in the plan, such as calling the patient unstable."
            ),
            expected_output='The clinical summary, final orders including prescribed medication, contraindications, disposition, and severity score from 0 to 10.',
            agent=coordinator,
            tools=[escalation_tool],
            output_pydantic=FinalDecision,
            guardrail=final_decision_check(latest_readings(patient_id))
        )

        # Create Crew (Phase 2)
        final_crew = Crew(
            agents=[coordinator],
            tasks=[coordination_task],
            process=Process.sequential,
            verbose=True
        )

        result = final_crew.kickoff()
        if result.pydantic is None:
            raise ValueError("The Ward Coordinator did not return a valid final decision. Please run it again.")
        return result.pydantic
