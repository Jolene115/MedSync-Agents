"""The Ward Coordinator's output, as fields instead of free text."""
from typing import Literal

from pydantic import BaseModel, Field, field_validator


# CrewAI sends this class to the AI, docstring included, so notes about the review stay in
# comments. There is no field for who reviewed or changed the plan: core.human_review adds that.
class FinalDecision(BaseModel):
    clinical_summary: str = Field(description="Short summary of the patient's clinical state and main risks.")
    final_orders: list[str] = Field(description="Every order in the plan, one per item, with drug, dose, route and timing.")
    disposition: Literal["ICU", "Step-Down Unit", "General Ward"] = Field(description="Level of care for the patient.")
    severity_score: int = Field(description="Whole number from 0 (stable) to 10 (most critical).")

    @field_validator("severity_score")
    @classmethod
    def score_in_range(cls, score):
        if not 0 <= score <= 10:
            raise ValueError("severity_score must be from 0 to 10")
        return score

    def orders_text(self):
        orders = "\n".join(f"- {order}" for order in self.final_orders)
        return (
            f"### Clinical Summary\n\n{self.clinical_summary}\n\n"
            f"### Final Orders\n\n{orders}\n\n"
            f"### Disposition\n\n{self.disposition}"
        )
