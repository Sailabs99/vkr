import json
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .assistant import AIProvider, MockAIProvider
from .auth import COOKIE, check_origin
from .settings import Settings

router = APIRouter(prefix="/api/auth", tags=["Сохранения и помощник"])
provider: AIProvider = MockAIProvider()


def account(request: Request, response: Response):
    check_origin(request)
    response.headers["Cache-Control"] = "no-store"
    user = request.app.state.accounts.current_user(request.cookies.get(COOKIE))
    expected = request.headers.get("x-vkr-user")
    if expected is not None and expected != str(user["id"] if user else 0):
        raise HTTPException(401, "Аккаунт изменился. Обновите страницу.")
    return user["id"] if user else None


def owner(user_id=Depends(account)):
    if not user_id:
        raise HTTPException(401, "Войдите в аккаунт.")
    return user_id


def require_row(row):
    if not row:
        raise HTTPException(404, "Запись не найдена.")


def validate_districts(request, ids):
    valid = {d["district_id"] for d in request.app.state.data["districts"]}
    if len(set(ids)) != len(ids) or set(ids) - valid:
        raise HTTPException(422, "Проверьте выбранные районы.")


class Scenario(BaseModel):
    name: str = Field(min_length=1, max_length=70)
    settings: Settings
    districts: list[str] = Field(default_factory=list, max_length=4)


class Message(BaseModel):
    message: str = Field(min_length=1, max_length=600)
    settings: Settings
    dialog_id: int | None = None


@router.get("/library")
def library(request: Request, uid=Depends(owner)):
    with request.app.state.accounts.connect() as db:
        favorites = [r[0] for r in db.execute("SELECT district_id FROM favorites WHERE user_id=?", (uid,))]
        scenarios = [dict(r) for r in db.execute("""SELECT id,name,settings,districts,version,created,updated
            FROM scenarios WHERE user_id=? ORDER BY updated DESC,id DESC""", (uid,))]
        for item in scenarios:
            for key in ("settings", "districts"):
                item[key] = json.loads(item[key])
        dialogs = [dict(r) for r in db.execute("""SELECT id,title,updated FROM dialogs
            WHERE user_id=? ORDER BY updated DESC,id DESC""", (uid,))]
    return {"favorites": favorites, "scenarios": scenarios, "dialogs": dialogs}


@router.put("/favorites/{district_id}")
@router.delete("/favorites/{district_id}")
def favorite(district_id: str, request: Request, uid=Depends(owner)):
    with request.app.state.accounts.connect() as db:
        if request.method == "PUT":
            validate_districts(request, [district_id])
            db.execute("INSERT OR IGNORE INTO favorites VALUES (?,?)", (uid, district_id))
        else:
            db.execute("DELETE FROM favorites WHERE user_id=? AND district_id=?", (uid, district_id))
    return {"ok": True}


@router.post("/scenarios")
@router.put("/scenarios/{scenario_id}")
def save(body: Scenario, request: Request, scenario_id: int | None = None, uid=Depends(owner)):
    name = body.name.strip()
    if not name or len(body.districts) == 1:
        raise HTTPException(422, "Укажите название. Для сравнения нужны 2–4 района.")
    validate_districts(request, body.districts)
    settings = body.settings.checked(request.app.state.model.active)
    now = int(time.time())
    values = (name, settings.model_dump_json(), json.dumps(body.districts), request.app.state.data["version"], now)
    with request.app.state.accounts.connect() as db:
        if scenario_id is None:
            scenario_id = db.execute("""INSERT INTO scenarios(name,settings,districts,version,updated,created,user_id)
                VALUES(?,?,?,?,?,?,?)""", (*values, now, uid)).lastrowid
        else:
            require_row(db.execute("""UPDATE scenarios SET name=?,settings=?,districts=?,version=?,updated=?
                WHERE id=? AND user_id=?""", (*values, scenario_id, uid)).rowcount)
    return {"id": scenario_id}


@router.delete("/scenarios/{scenario_id}")
def delete_scenario(scenario_id: int, request: Request, uid=Depends(owner)):
    with request.app.state.accounts.connect() as db:
        require_row(db.execute("DELETE FROM scenarios WHERE id=? AND user_id=?", (scenario_id, uid)).rowcount)
    return {"ok": True}


@router.post("/chat")
def chat(body: Message, request: Request, uid=Depends(account)):
    message = body.message.strip()
    if not message:
        raise HTTPException(422, "Введите сообщение.")
    answer = provider.suggest(message, body.settings.checked(request.app.state.model.active))
    dialog_id = body.dialog_id
    if uid:
        now = int(time.time())
        with request.app.state.accounts.connect() as db:
            if dialog_id is None:
                dialog_id = db.execute("INSERT INTO dialogs(user_id,title,updated) VALUES(?,?,?)",
                                       (uid, message[:60], now)).lastrowid
            else:
                require_row(db.execute("UPDATE dialogs SET updated=? WHERE id=? AND user_id=?",
                                       (now, dialog_id, uid)).rowcount)
            db.execute("INSERT INTO turns(dialog_id,question,answer) VALUES(?,?,?)",
                       (dialog_id, message, json.dumps(answer, ensure_ascii=False)))
    elif dialog_id is not None:
        raise HTTPException(401, "Войдите для доступа к истории.")
    return {"dialog_id": dialog_id, "question": message, "answer": answer}


@router.get("/dialogs/{dialog_id}")
def history(dialog_id: int, request: Request, uid=Depends(owner)):
    with request.app.state.accounts.connect() as db:
        rows = db.execute("""SELECT question,answer FROM turns JOIN dialogs ON dialogs.id=turns.dialog_id
            WHERE dialog_id=? AND dialogs.user_id=? ORDER BY turns.id""", (dialog_id, uid)).fetchall()
    require_row(rows)
    return [{"question": row["question"], "answer": json.loads(row["answer"])} for row in rows]


@router.delete("/dialogs/{dialog_id}")
def delete_dialog(dialog_id: int, request: Request, uid=Depends(owner)):
    with request.app.state.accounts.connect() as db:
        require_row(db.execute("DELETE FROM dialogs WHERE id=? AND user_id=?", (dialog_id, uid)).rowcount)
    return {"ok": True}
