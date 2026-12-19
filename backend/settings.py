from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .data import GROUPS, REQUIREMENTS, REQUIREMENT_ALIASES
from .ranking import normalize_weights


class Settings(BaseModel):
    weights: dict[str, Annotated[float, Field(strict=True, allow_inf_nan=False)]]
    max_price: Annotated[int, Field(strict=True, ge=1, le=2**53 - 1)] | None = None
    required: list[str] = Field(default_factory=list)

    def checked(self, active):
        required = list(dict.fromkeys(REQUIREMENT_ALIASES.get(label, label) for label in self.required))
        if set(self.weights) not in (set(GROUPS), set(active)):
            raise HTTPException(422, "Проверьте группы критериев.")
        if set(required) - set(REQUIREMENTS):
            raise HTTPException(422, "Для выбранных требований нет подтверждённых данных. Снимите их и повторите расчёт.")
        try:
            normalize_weights(self.weights, active)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return self.model_copy(update={"required": required})
