"""The Ward Coordinator's output, as fields instead of free text."""
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class Order(BaseModel):
    order: str = Field(description="One order from the plan, with drug, dose, route and timing where the plan gives them.")
    status: Literal["Give now", "Alternative", "Later step", "Only if needed", "Monitoring"] = Field(description=(
        "Give now: part of the starting treatment. Alternative: given instead of another order, never together with it. "
        "Later step: follows an earlier treatment. Only if needed: depends on something happening first. "
        "Monitoring: a test or check."
    ))
    condition: str = Field(description=(
        "When the order applies, as the plan says it, such as which drug it replaces, what it follows or what must "
        "happen first. Empty only if there is no condition."
    ))

    @model_validator(mode="after")
    def condition_is_given(self):
        if self.status in ("Alternative", "Later step", "Only if needed") and not self.condition.strip():
            raise ValueError(f"an order with status '{self.status}' needs a condition")
        return self

    def text(self):
        condition = f" ({self.condition.strip()})" if self.condition.strip() else ""
        return f"**{self.status}:** {self.order}{condition}"


# CrewAI sends this class to the AI, docstring included, so notes about the review stay in
# comments. There is no field for who reviewed or changed the plan: core.human_review adds that.
class FinalDecision(BaseModel):
    clinical_summary: str = Field(description="Short summary of the patient's clinical state and main risks.")
    final_orders: list[Order] = Field(description="Every order in the plan, one per item.")
    disposition: Literal["ICU", "Step-Down Unit", "General Ward"] = Field(description="Level of care for the patient.")
    severity_score: int = Field(description="Whole number from 0 (stable) to 10 (most critical).")

    @field_validator("severity_score")
    @classmethod
    def score_in_range(cls, score):
        if not 0 <= score <= 10:
            raise ValueError("severity_score must be from 0 to 10")
        return score

    def orders_text(self):
        orders = "\n".join(f"- {order.text()}" for order in self.final_orders)
        return (
            f"### Clinical Summary\n\n{self.clinical_summary}\n\n"
            f"### Final Orders\n\n{orders}\n\n"
            f"### Disposition\n\n{self.disposition}"
        )
