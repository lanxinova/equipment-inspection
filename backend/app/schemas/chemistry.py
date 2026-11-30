"""化学定期工作触发器与离线观测。"""
from typing import Annotated, Literal
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ShiftRule(Rule):
    kind: Literal["SHIFT"]
    anchor: AwareDatetime


Hours = Annotated[int, Field(strict=True, gt=0, le=87600)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Reading = Annotated[FiniteFloat, Field(strict=True, ge=-1e15, le=1e15)]


class PeriodRule(Rule):
    kind: Literal["PERIOD"]
    anchor: AwareDatetime
    interval_hours: Hours


class RuntimeRule(Rule):
    kind: Literal["RUNTIME"]
    interval_hours: Hours


class ConditionRule(Rule):
    kind: Literal["CONDITION"]
    metric: Label
    unit: Label
    threshold: Reading


ChemistryRule = Annotated[ShiftRule | PeriodRule | RuntimeRule | ConditionRule, Field(discriminator="kind")]


class ChemistryObservation(Rule):
    observed_at: AwareDatetime
    value: Reading | None = None
