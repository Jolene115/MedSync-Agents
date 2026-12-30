"""The Ward Coordinator's output, as fields instead of free text."""
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# Only one drug from each group is given at a time. Any other must be an Alternative.
ONE_AT_A_TIME = {
    "injected blood thinners": ("heparin", "enoxaparin", "lmwh", "dalteparin", "fondaparinux"),
    "oral blood thinners": ("warfarin", "rivaroxaban", "apixaban", "dabigatran", "edoxaban"),
}


# Words that say a vital is abnormal, and the readings for which that is not true now.
VITAL_CLAIMS = {
    "Heart rate": (r"tachycardi\w*|(elevated|high|raised|rapid|increased) heart rate", lambda value: value <= 100),
    "SpO2": (r"hypox\w*|desaturat\w*|(decreased|low|reduced|declining|poor) (oxygen|o2|spo2)( saturation)?", lambda value: value >= 95),
    "Systolic BP": (r"hypotens\w*|(decreased|low|reduced) (systolic|blood pressure|bp)", lambda value: value >= 90),
}
# Wording that makes such a sentence true: it is about the past, a risk, or says it is absent.
NOT_A_CURRENT_CLAIM = (r"\b(arrival|arrived|admission|presented|earlier|previous(ly)?|initial(ly)?|resolved|improved|"
                       r"was|were|had|risk|if|no|not|without)\b")


class Order(BaseModel):
    order: str = Field(description="One order from the plan, with drug, dose, route and timing where the plan gives them.")
    status: Literal["Give now", "Alternative", "Later step", "Only if needed", "Monitoring"] = Field(description=(
        "Give now: part of the starting treatment. Alternative: given instead of another order, never together with it. "
        "Later step: follows an earlier treatment. Only if needed: depends on something happening first. "
        "Monitoring: a test or check."
    ))
    replaces: str = Field(description="For an Alternative: the drug it is given instead of. Empty for every other status.")
    condition: str = Field(description=(
        "When the order applies, as the plan says it, such as what it follows or what must happen first. "
        "Empty only if there is no condition."
    ))

    @model_validator(mode="after")
    def details_are_given(self):
        if self.status == "Alternative" and not self.replaces.strip():
            raise ValueError("an order with status 'Alternative' must name the drug it replaces")
        if self.status in ("Later step", "Only if needed") and not self.condition.strip():
            raise ValueError(f"an order with status '{self.status}' needs a condition")
        return self

    def text(self):
        details = [f"instead of {self.replaces.strip()}"] if self.status == "Alternative" else []
        if self.condition.strip():
            details.append(self.condition.strip())
        label = "Give now, if the safety checks are clear" if self.status == "Give now" else self.status
        return f"**{label}:** {self.order}" + (f" ({'; '.join(details)})" if details else "")


# CrewAI sends this class to the AI, docstring included, so notes about the review stay in
# comments. There is no field for who reviewed or changed the plan: core.human_review adds that.
class FinalDecision(BaseModel):
    clinical_summary: str = Field(description="Short summary of the patient's clinical state and main risks.")
    final_orders: list[Order] = Field(description="Every order in the plan, one per item.")
    contraindications: list[str] = Field(description=(
        "Every contraindication, dose limit and missing safety check in the plan, one per item. Empty list if there are none."
    ))
    disposition: Literal["ICU", "Step-Down Unit", "General Ward"] = Field(description="Level of care for the patient.")
    severity_score: int = Field(description="Whole number from 0 (stable) to 10 (most critical).")

    @field_validator("severity_score")
    @classmethod
    def score_in_range(cls, score):
        if not 0 <= score <= 10:
            raise ValueError("severity_score must be from 0 to 10")
        return score

    def urgency(self, always_high=False):
        """"high", "medium" or "low", for the colours on the final page."""
        if always_high or self.disposition == "ICU" or self.severity_score >= 7:
            return "high"
        if self.disposition == "Step-Down Unit" or self.severity_score >= 4:
            return "medium"
        return "low"

    def orders_text(self):
        orders = "\n".join(f"- {order.text()}" for order in self.final_orders)
        contraindications = "\n".join(f"- {item}" for item in self.contraindications) or "- None listed in the plan"
        return (
            f"### Clinical Summary\n\n{self.clinical_summary}\n\n"
            f"### Final Orders\n\n{orders}\n\n"
            f"### Contraindications and Dose Limits in the Plan\n\n{contraindications}\n\n"
            f"### Disposition\n\n{self.disposition}"
        )


def drugs_given_together(decision):
    """Problems where two drugs that must never be combined are both ordered. The first drug
    named in an order is the one it is for ("Warfarin, overlapping with heparin")."""
    problems = []
    for group, names in ONE_AT_A_TIME.items():
        ordered = []
        for order in decision.final_orders:
            text = order.order.lower()
            found = sorted((text.index(name), name) for names_ in ONE_AT_A_TIME.values() for name in names_ if name in text)
            if order.status not in ("Alternative", "Monitoring") and found and found[0][1] in names:
                drug = "enoxaparin" if found[0][1] == "lmwh" else found[0][1]
                if drug not in ordered:
                    ordered.append(drug)
        if len(ordered) > 1:
            problems.append(f"{' and '.join(ordered)} are both {group} and must not be given together")
    return problems


def severity_level(score):
    return "critical" if score >= 7 else "moderate" if score >= 4 else "low"


def severity_warning(triage_score, decision):
    """Warning for when the triage score, which comes from fixed rules, and the AI's score are at
    different levels, or both are critical but the AI did not choose ICU. Empty otherwise. The AI's
    answer can change from run to run."""
    triage, ai = severity_level(triage_score), severity_level(decision.severity_score)
    if triage == ai == "critical" and decision.disposition != "ICU":
        return (f"Critical score without ICU. The rule-based triage score is {triage_score}/10 and the AI's score is "
                f"{decision.severity_score}/10, but the AI chose {decision.disposition}. "
                "Please check the patient and decide the level of care.")
    if triage == ai:
        return ""
    return (f"The severity scores do not agree. The rule-based triage score is {triage_score}/10 ({triage}), but the "
            f"AI's score is {decision.severity_score}/10 ({ai}), with {decision.disposition}. "
            "Please check the patient and decide the level of care.")


def outdated_claims(summary, readings):
    """Where the summary calls a vital abnormal but its latest reading is not. `readings` is
    from tools.medical_tools.latest_readings. It looks for set phrases, so it can miss some."""
    problems = []
    for name, (words, is_normal) in VITAL_CLAIMS.items():
        if name not in readings or not is_normal(readings[name][0]):
            continue
        for sentence in re.split(r"(?<=[.;])\s+", summary):
            found = re.search(words, sentence, re.IGNORECASE)
            if found and not re.search(NOT_A_CURRENT_CLAIM, sentence, re.IGNORECASE):
                value, unit, _ = readings[name]
                problems.append(f'"{found.group()}", but the latest {name} is {value:g} {unit}')
                break
    return problems


def final_decision_check(readings):
    """CrewAI guardrail: sends the answer back to the coordinator if it is not safe to use.
    An outdated summary is sent back once. If it is still outdated, the page shows a warning,
    because failing here would leave the clinician with no orders at all."""
    summary_sent_back = False

    def check(output):
        nonlocal summary_sent_back
        if output.pydantic is None:
            return False, "Return the final decision in the required format, with every field filled in."
        feedback = []
        problems = drugs_given_together(output.pydantic)
        if problems:
            feedback.append(f"{'; '.join(problems)}. Keep the first one and mark the other as an Alternative that replaces it.")
        claims = outdated_claims(output.pydantic.clinical_summary, readings)
        if claims and not summary_sent_back:
            summary_sent_back = True
            feedback.append(f"The clinical summary says {'; '.join(claims)}. Describe the latest vitals in the summary. "
                            "Keep the orders, level of care and severity score from the plan.")
        return (False, " ".join(feedback)) if feedback else (True, output)

    return check
