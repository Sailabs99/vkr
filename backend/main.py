from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .data import GROUPS, REQUIREMENT_ALIASES, REQUIREMENTS, load_data
from .ranking import evaluate, group_scores


class Settings(BaseModel):
    weights: dict[str, Annotated[float, Field(strict=True, allow_inf_nan=False)]]
    max_price: Annotated[int, Field(strict=True, ge=1)] | None = None
    required: list[str] = Field(default_factory=list)


@asynccontextmanager
async def lifespan(app):
    districts, geometry, metrics = load_data()
    app.state.data = {"districts": districts, "metrics": metrics,
                      "groups": list(GROUPS), "requirements": list(REQUIREMENTS)}
    app.state.geometry = geometry
    app.state.scores = group_scores(districts, GROUPS)
    yield


app = FastAPI(title="Районы Москвы", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def invalid_settings(_request: Request, _error: RequestValidationError):
    return JSONResponse(status_code=422, content={
        "detail": "Вес должен быть числом, а лимит цены — целым числом от 1 ₽ за м²."
    })


@app.get("/api/data")
def data(request: Request):
    return request.app.state.data


@app.get("/api/geometry")
def geometry(request: Request):
    return request.app.state.geometry


@app.post("/api/ranking")
def ranking(settings: Settings, request: Request):
    required = dict.fromkeys(REQUIREMENT_ALIASES.get(label, label) for label in settings.required)
    if set(settings.weights) != set(GROUPS) or set(required) - set(REQUIREMENTS):
        raise HTTPException(422, "Проверьте группы критериев и обязательные требования.")
    try:
        return evaluate(request.app.state.data["districts"], request.app.state.scores,
                        settings.weights, settings.max_price, required)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


frontend = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if frontend.is_dir():
    app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
