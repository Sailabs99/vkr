from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .auth import AccountStore, router as auth_router
from .data import GROUPS, REQUIREMENT_ALIASES, REQUIREMENTS
from .ranking import evaluate, prepare_model
from .snapshot import database_path, import_snapshot, read_snapshot


class Settings(BaseModel):
    weights: dict[str, Annotated[float, Field(strict=True, allow_inf_nan=False)]]
    max_price: Annotated[int, Field(strict=True, ge=1)] | None = None
    required: list[str] = Field(default_factory=list)


@asynccontextmanager
async def lifespan(app):
    path = database_path()
    report = import_snapshot(path)
    snapshot, app.state.geometry = read_snapshot(path, report["version"])
    app.state.model = prepare_model(snapshot["districts"], GROUPS)
    app.state.data = {**snapshot, "groups": list(app.state.model.active), "requirements": list(REQUIREMENTS)}
    default_db = Path(__file__).resolve().parents[1] / "data" / "accounts.sqlite3"
    app.state.accounts = AccountStore(Path(os.environ.get("VKR_ACCOUNTS_DB") or default_db))
    yield


app = FastAPI(title="Районы Москвы", lifespan=lifespan)
app.include_router(auth_router)


@app.exception_handler(RequestValidationError)
async def invalid_settings(request: Request, _error: RequestValidationError):
    if request.url.path.startswith("/api/auth/"):
        return JSONResponse(status_code=422, content={"detail": "Проверьте логин и длину пароля."})
    return JSONResponse(status_code=422, content={
        "detail": "Вес должен быть числом, а лимит цены — целым числом от 1 ₽ за м²."
    })


@app.get("/api/data")
def data(request: Request):
    return request.app.state.data


@app.get("/api/geometry")
def geometry(request: Request):
    return request.app.state.geometry


@app.get("/api/districts/{slug}")
def district(slug: str, request: Request):
    snapshot = request.app.state.data
    for row in snapshot["districts"]:
        if row["slug"] == slug:
            return {**row, "version": snapshot["version"]}
    raise HTTPException(404, "Район не найден.")


@app.post("/api/ranking")
def ranking(settings: Settings, request: Request):
    snapshot = request.app.state.data
    model = request.app.state.model
    required = dict.fromkeys(REQUIREMENT_ALIASES.get(label, label) for label in settings.required)
    if set(settings.weights) not in (set(GROUPS), set(model.active)):
        raise HTTPException(422, "Проверьте группы критериев.")
    if set(required) - set(REQUIREMENTS):
        raise HTTPException(422, "Для выбранных требований нет подтверждённых данных. Снимите их и повторите расчёт.")
    try:
        results = evaluate(snapshot["districts"], model.scores, settings.weights, settings.max_price, required)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    districts = {d["id"]: d for d in snapshot["districts"]}
    for row in results:
        district_data = districts[row["id"]]
        row.update(version=snapshot["version"], district_id=district_data["district_id"],
                   metrics=district_data["metrics"], normalized=model.normalized[row["id"]])
    return results


frontend = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if frontend.is_dir():
    app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
