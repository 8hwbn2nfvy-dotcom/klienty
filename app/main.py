"""Сайт-агент поиска клиентов: страницы, API, запуск миграций при старте."""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import re
from urllib.parse import quote

from app import auth, catalog, config, jobs, mockups, scoring, sitecheck, store
from app.prompt.build_make_prompt import PromptError
from app.db import DbNotConfigured, Jsonb, connect, execute, fetch_all, fetch_one
from app.migrate import migrate
from app.passwords import clean, hash_password
from app.scoring import CATEGORIES, is_stale
from app.sources import SOURCES, get as get_source

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("klienty")
ROOT = Path(__file__).resolve().parent.parent
PAGES = {"/": "list", "/history": "history", "/filters": "filters", "/makety": "makety", "/settings": "settings"}
TITLES = {"list": "Клиенты", "history": "История", "filters": "Фильтры", "makety": "Макеты",
          "settings": "Настройки", "login": "Вход"}
# Старые отдельные окна выбора теперь на одной странице «Фильтры».
OLD_FILTER_PAGES = ("/niches", "/cities", "/amount", "/sources")
STATUSES = {"new": "Новое", "work": "Взято в работу", "contacted": "Жду ответа", "no_answer": "Не ответили",
            "agreed": "Делаю сайт", "done": "Сделано", "refused": "Отказались", "skipped": "Пропущено"}
# этапы после «беру в работу» — страница «В работе»; порядок = порядок кнопок
PIPELINE = ["work", "contacted", "no_answer", "agreed", "done", "refused"]
CLOSED = ["done", "refused"]  # завершённые: на «В работе» скрыты, пока их не выбрать
# каналы для отметок контакта; порядок = порядок кнопок
CONTACT_CHANNELS = {"call": "Звонок", "whatsapp": "WhatsApp", "telegram": "Telegram", "instagram": "Instagram",
                    "vk": "ВКонтакте", "site": "Сайт", "email": "Почта", "other": "Другое"}


class DbState:
    ready = False
    error = ""
    last_try = 0.0


def ensure_db() -> None:
    """Миграции при старте; если база была недоступна — повторная попытка не чаще раза в 10 с."""
    if DbState.ready or time.time() - DbState.last_try < 10:
        if not DbState.ready:
            raise DbNotConfigured(DbState.error)
        return
    DbState.last_try = time.time()
    try:
        applied = migrate()
        n = jobs.mark_interrupted()
        DbState.ready, DbState.error = True, ""
        log.info("migrations applied: %s; interrupted jobs: %s", applied, n)
    except DbNotConfigured as e:
        DbState.error = str(e)
        raise
    except psycopg.Error as e:
        DbState.error = f"База недоступна: {e.__class__.__name__}: {str(e).strip()[:300]}"
        raise DbNotConfigured(DbState.error) from e


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        await asyncio.to_thread(ensure_db)
    except DbNotConfigured as e:
        log.error("DB not ready at startup: %s", e)
    yield


app = FastAPI(title="Klienty", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.exception_handler(DbNotConfigured)
async def _db_missing(_: Request, e: DbNotConfigured):
    return JSONResponse({"detail": str(e)}, status_code=503)


@app.exception_handler(mockups.MockupError)
async def _mockup_error(_: Request, e: mockups.MockupError):
    return JSONResponse({"detail": str(e)}, status_code=e.status)


@app.exception_handler(PromptError)
async def _prompt_error(_: Request, e: PromptError):
    return JSONResponse({"detail": str(e)}, status_code=500)


@app.exception_handler(psycopg.Error)
async def _db_error(_: Request, e: psycopg.Error):
    log.exception("db error")
    return JSONResponse({"detail": f"Ошибка базы: {e.__class__.__name__}. Изменения не сохранены."}, status_code=503)


# ---------- страницы ----------

def render_page(page: str, title: str | None = None) -> HTMLResponse:
    shell = (ROOT / "pages" / "shell.html").read_text(encoding="utf-8")
    body = (ROOT / "pages" / f"{page}.html").read_text(encoding="utf-8")
    html = (shell.replace("{{title}}", title or TITLES[page]).replace("{{page}}", page)
            .replace("{{version}}", config.VERSION).replace("{{main}}", body))
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if auth.is_logged_in(request):
        return RedirectResponse("/", status_code=303)
    return render_page("login")


def _page_route(path: str, page: str):
    def handler(request: Request):
        if not auth.is_logged_in(request):
            return RedirectResponse("/login", status_code=303)
        return render_page(page)
    app.add_api_route(path, handler, methods=["GET"], response_class=HTMLResponse, name=f"page_{page}")


for _path, _page in PAGES.items():
    _page_route(_path, _page)


def _old_filter_route(path: str):
    def handler():
        return RedirectResponse("/filters", status_code=301)
    app.add_api_route(path, handler, methods=["GET"], include_in_schema=False, name=f"old_{path[1:]}")


for _path in OLD_FILTER_PAGES:
    _old_filter_route(_path)


@app.get("/work", response_class=HTMLResponse)
def work_page(request: Request):
    """«В работе»: та же страница списка, она сама видит адрес и показывает взятые в работу."""
    if not auth.is_logged_in(request):
        return RedirectResponse("/login", status_code=303)
    return render_page("list", title="В работе")


@app.get("/search/{job_id}", response_class=HTMLResponse)
def result_page(job_id: int, request: Request):
    """Итог одного поиска: та же страница списка, она сама видит адрес и показывает только этот поиск."""
    if not auth.is_logged_in(request):
        return RedirectResponse("/login", status_code=303)
    return render_page("list", title=f"Итог поиска №{job_id}")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(ROOT / "static" / "icon.svg", media_type="image/svg+xml")


# ---------- здоровье и вход ----------

@app.get("/api/health")
def health():
    db = "ok"
    try:
        ensure_db()
        fetch_one("SELECT 1 AS ok")
    except Exception as e:  # здоровье отвечает всегда: ошибка базы видна в ответе и на сайте
        db = f"error: {e}"
    return {"ok": True, "version": config.VERSION, "db": db, "password_set": auth.configured()}


@app.get("/api/auth/state")
def auth_state(request: Request):
    return {"configured": auth.configured(), "logged_in": auth.is_logged_in(request),
            "hash_env_present": bool(config.PASSWORD_HASH)}


class SetupBody(BaseModel):
    password: str
    password2: str


@app.post("/api/setup/hash")
def setup_hash(body: SetupBody):
    """Первый запуск: считает хэш пароля, ничего не сохраняет. После установки PASSWORD_HASH — закрыто."""
    if auth.configured():
        raise HTTPException(403, "Пароль уже задан. Чтобы сменить его, удали PASSWORD_HASH в Render и открой /login снова.")
    p1, p2 = clean(body.password), clean(body.password2)
    if len(p1) < 8:
        raise HTTPException(400, "Пароль слишком короткий: нужно хотя бы 8 символов.")
    if p1 != p2:
        raise HTTPException(400, "Пароли не совпадают.")
    return {"name": "PASSWORD_HASH", "value": hash_password(p1)}


class LoginBody(BaseModel):
    password: str


@app.post("/api/login")
def login(body: LoginBody, request: Request, response: Response):
    auth.check_password(body.password, auth.client_ip(request))
    secure = request.url.scheme == "https"
    response.set_cookie(auth.COOKIE, auth.make_token(), max_age=auth.TTL, httponly=True,
                        samesite="lax", secure=secure)
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


# ---------- настройки и справочники ----------

def _catalog_payload() -> dict:
    return {
        "niches": [{"id": n.id, "title": n.title, "group": n.group} for n in catalog.NICHES],
        "niche_groups": catalog.GROUPS,
        "cities": [{"id": c.id, "title": c.title} for c in catalog.CITIES],
        "amounts": catalog.AMOUNTS,
        "sources": [{"id": s.id, "title": s.title, "available": s.available, "note": s.note,
                     "reason": "" if s.available else s.unavailable_reason, "checkable": s.checkable}
                    for s in SOURCES],
        "categories": CATEGORIES,
        "statuses": STATUSES, "pipeline": PIPELINE, "closed": CLOSED, "contact_channels": CONTACT_CHANNELS,
    }


@app.get("/api/settings")
def get_settings(request: Request):
    auth.require(request)
    ensure_db()
    return {"settings": store.get_all(), "catalog": _catalog_payload()}


@app.put("/api/settings")
def put_settings(changes: dict, request: Request):
    auth.require(request)
    ensure_db()
    try:
        settings, changed = store.update(changes)
    except store.BadSetting as e:
        raise HTTPException(400, str(e)) from e
    return {"settings": settings, "changed": changed}


# ---------- поиск ----------

def _titles(ids: list[str], lookup) -> str:
    return ", ".join((lookup(i).title if lookup(i) else i) for i in ids if i)


def _job_payload(job: dict | None) -> dict | None:
    if not job:
        return None
    niche_ids = job["niches"] or [job["niche"]]
    city_ids = job["cities"] or [job["city"]]
    return {k: job[k] for k in ("id", "status", "stage", "found", "to_check", "checked", "scored", "points",
                                "center", "message", "error", "amount", "sources", "categories",
                                "cancel_requested")} | {
        "niche_title": _titles(niche_ids, catalog.niche), "city_title": _titles(city_ids, catalog.city),
        "categories_title": ", ".join(CATEGORIES.get(c, c) for c in job["categories"]),
        "map_data_at": job["map_data_at"].isoformat() if job["map_data_at"] else None,
        "result_count": len(job["result_ids"] or []),
        "created_at": job["created_at"].isoformat(),
        "finished_at": job["finished_at"].isoformat() if job["finished_at"] else None}


async def _create_and_launch(niches: list[str], cities: list[str], amount: int, sources: list[str],
                             categories: list[str]):
    try:
        job_id = await asyncio.to_thread(jobs.create, niches, cities, amount, sources, categories)
    except jobs.JobBusy as e:
        return JSONResponse({"detail": "Поиск уже идёт — показываю его.", "job_id": e.job_id}, status_code=409)
    jobs.launch(job_id)
    return {"job_id": job_id}


@app.post("/api/search")
async def start_search(request: Request):
    auth.require(request)
    await asyncio.to_thread(ensure_db)
    s = await asyncio.to_thread(store.get_all)
    enabled = [sid for sid, on in s["sources"].items() if on]
    if not enabled:
        raise HTTPException(400, "Ни одна карта не включена. Открой «Фильтры», включи OpenStreetMap в разделе «Карты» и нажми «Сохранить».")
    return await _create_and_launch(s["niches"], s["cities"], s["amount"], enabled, s["categories"])


@app.post("/api/jobs/{job_id}/retry")
async def retry_job(job_id: int, request: Request):
    auth.require(request)
    await asyncio.to_thread(ensure_db)
    old = await asyncio.to_thread(jobs.get, job_id)
    if not old:
        raise HTTPException(404, "Такой задачи нет.")
    if old["status"] != "error":
        raise HTTPException(400, "Повторить можно только задачу с ошибкой.")
    return await _create_and_launch(list(old["niches"]) or [old["niche"]], list(old["cities"]) or [old["city"]],
                                    old["amount"], list(old["sources"]), list(old["categories"]))


@app.post("/api/sources/{source_id}/check")
async def check_source(source_id: str, request: Request):
    """Кнопка «Проверить ключ»: один пробный запрос к карте."""
    auth.require(request)
    await asyncio.to_thread(ensure_db)
    src = get_source(source_id)
    if not src or not src.checkable:
        raise HTTPException(404, "Для этой карты проверки нет.")
    return await src.check()


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: int, request: Request):
    auth.require(request)
    ensure_db()
    if not jobs.get(job_id):
        raise HTTPException(404, "Такой задачи нет.")
    if not jobs.request_cancel(job_id):
        return JSONResponse({"detail": "Поиск уже закончился — отменять нечего, ничего не изменилось."}, status_code=409)
    return {"ok": True}


@app.get("/api/jobs")
def job_history(request: Request):
    auth.require(request)
    ensure_db()
    return {"jobs": [_job_payload(j) for j in jobs.history()]}


@app.get("/api/jobs/latest")
def latest_job(request: Request):
    auth.require(request)
    ensure_db()
    return {"job": _job_payload(jobs.latest())}


@app.get("/api/jobs/{job_id}/places")
def job_places(job_id: int, request: Request):
    """Заведения, которые выдал этот поиск: сначала с оценкой по убыванию, потом «проверить вручную»."""
    auth.require(request)
    ensure_db()
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Такого поиска нет.")
    rows = fetch_all("""SELECT * FROM places WHERE id = ANY(%s)
                        ORDER BY (category = 'manual'), score DESC, source_updated_at DESC NULLS LAST, name""",
                     (list(job["result_ids"] or []),))
    many_cities = len(set(r["city"] for r in rows)) > 1
    return {"job": _job_payload(job),
            "places": [_place_brief(r) | ({"city_title": _titles([r["city"]], catalog.city)} if many_cities else {})
                       for r in rows]}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: int, request: Request):
    auth.require(request)
    ensure_db()
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Такой задачи нет.")
    return {"job": _job_payload(job)}


# ---------- заведения ----------

def _place_brief(r: dict) -> dict:
    # для строки списка: первый телефон и ссылки на соцсети, мессенджеры и запись
    links = [c for c in r["channels"] if c["kind"] in ("social", "messenger", "booking") and c.get("url")]
    return {"id": r["id"], "name": r["name"], "category": r["category"], "score": r["score"],
            "status": r["status"], "street": r["street"], "housenumber": r["housenumber"],
            "phone": (r["phones"] or [""])[0], "links": [{"label": c["label"], "url": c["url"]} for c in links],
            "more_phones": max(len(r["phones"] or []) - 1, 0),
            # «Найти сайт?» — только если карта сама не подтвердила, что сайта нет
            "no_site_on_map": not r["website"] and r["category"] in ("site", "card") and r["site_on_map"] != "no",
            "site_on_map": r["site_on_map"],
            "contacts_url": f"https://2gis.ru/firm/{r['ext_id']}" if r["source"] == "2gis" and not r["phones"] else "",
            "find_site_url": "https://yandex.ru/search/?text=" + quote(f"{r['name']} {_titles([r['city']], catalog.city)} сайт"),
            "stale": is_stale(r),
            "source_updated_at": r["source_updated_at"].date().isoformat() if r["source_updated_at"] else None}


@app.get("/api/places")
def list_places(request: Request):
    """Список для выбранных ниш и городов: всё, что хоть раз попадало в выдачу поиска.
    Показываются только выбранные для поиска категории (настройка categories)."""
    auth.require(request)
    ensure_db()
    s = store.get_all()
    rows = fetch_all("""SELECT * FROM places WHERE city = ANY(%s) AND niches && %s AND shown_at IS NOT NULL
                        AND category = ANY(%s) AND merged_into IS NULL
                        ORDER BY score DESC, source_updated_at DESC NULLS LAST, name""", (s["cities"], s["niches"], s["categories"]))
    many_cities = len(s["cities"]) > 1
    return {"places": [_place_brief(r) | ({"city_title": _titles([r["city"]], catalog.city)} if many_cities else {})
                       for r in rows],
            "niche": _titles(s["niches"], catalog.niche), "city": _titles(s["cities"], catalog.city)}


@app.get("/api/places/work")
def work_places(request: Request):
    """Всё, что взято в работу, на любом этапе — по всем нишам и городам, сначала недавно изменённые."""
    auth.require(request)
    ensure_db()
    rows = fetch_all("""SELECT * FROM places WHERE status = ANY(%s) AND merged_into IS NULL
                        ORDER BY status_at DESC NULLS LAST, name""", (PIPELINE,))
    return {"places": [_place_brief(r) | {
        "city_title": _titles([r["city"]], catalog.city),
        "niche_title": _titles(r["niches"][:1], catalog.niche),
        "status_at": r["status_at"].isoformat() if r["status_at"] else None} for r in rows]}


@app.get("/api/places/{place_id}")
def place_card(place_id: int, request: Request):
    auth.require(request)
    ensure_db()
    r = fetch_one("SELECT * FROM places WHERE id = %s", (place_id,))
    if not r:
        raise HTTPException(404, "Такой записи нет (возможно, её удалили).")
    return _card(r) | {"contact_log": _contact_log(place_id), "queued_task_id": mockups.queued_task_id(place_id)}


# ---------- макеты: «Сборка М» и страница «Макеты» ----------

@app.post("/api/places/{place_id}/mockup")
def create_mockup(place_id: int, request: Request):
    """«Сборка М»: снимок карточки + промт. Задача «в очереди» на место — не больше одной."""
    auth.require(request)
    ensure_db()
    return mockups.create(place_id)


@app.get("/api/mockups")
def list_mockups(request: Request, status: str | None = None):
    auth.require(request)
    ensure_db()
    return {"tasks": mockups.list_tasks(status or None), "statuses": mockups.STATUSES, "counts": mockups.counts()}


@app.get("/api/mockups/{task_id}")
def get_mockup(task_id: int, request: Request):
    auth.require(request)
    ensure_db()
    return mockups.get(task_id)


class MockupBody(BaseModel):
    status: str | None = None
    mockup_url: str | None = None


@app.put("/api/mockups/{task_id}")
def update_mockup(task_id: int, body: MockupBody, request: Request):
    auth.require(request)
    ensure_db()
    return mockups.update(task_id, body.model_dump(exclude_unset=True))


@app.delete("/api/mockups/{task_id}")
def delete_mockup(task_id: int, request: Request):
    auth.require(request)
    ensure_db()
    mockups.delete(task_id)
    return {"ok": True}


def _contact_log(place_id: int) -> list[dict]:
    rows = fetch_all("SELECT * FROM contact_log WHERE place_id = %s ORDER BY contacted_at DESC, id DESC", (place_id,))
    return [{"id": r["id"], "channel": r["channel"], "answered": r["answered"],
             "contacted_at": r["contacted_at"].isoformat()} for r in rows]


def _card(r: dict) -> dict:
    src = get_source(r["source"])
    c = catalog.city(r["city"])
    niche = next((catalog.niche(n) for n in r["niches"] if catalog.niche(n)), None)
    offer = (niche.offer if niche else {}).get(r["category"] or "", "")
    return {**_place_brief(r), "city_title": c.title if c else r["city"], "phones": r["phones"],
            "website": r["website"], "channels": r["channels"], "site_check": r["site_check"],
            "score_parts": r["score_parts"], "offer": offer,
            "contacts_known": r["contacts_known"], "contacts_from": r["contacts_from"],
            "website_manual": r["website_manual"], "site_on_map": r["site_on_map"],
            "find_site_url": "https://yandex.ru/search/?text=" + quote(f"{r['name']} {c.title if c else ''} сайт"),
            "object_url": src.object_url(r["ext_type"], r["ext_id"]) if src else "",
            "source_title": src.title if src else r["source"], "attribution": src.attribution if src else ""}


class WebsiteBody(BaseModel):
    url: str


@app.post("/api/places/{place_id}/website")
async def set_website(place_id: int, body: WebsiteBody, request: Request):
    """«Сайт есть»: владелец вписал адрес. Агент сразу проверяет сайт и пересчитывает категорию."""
    auth.require(request)
    await asyncio.to_thread(ensure_db)
    url = body.url.strip()
    if url and not url.startswith(("http://", "https://")):
        url = "http://" + url
    if url and not re.fullmatch(r"https?://[^\s/$.?#][^\s]*\.[^\s]{2,}", url):
        raise HTTPException(400, "Это не похоже на адрес сайта. Пример: kolesa34.ru")
    r = await asyncio.to_thread(fetch_one, "SELECT * FROM places WHERE id = %s", (place_id,))
    if not r:
        raise HTTPException(404, "Такой записи нет.")
    check = await sitecheck.check(url) if url else None
    row = await asyncio.to_thread(_save_manual_site, place_id, url, check)
    return {"place": _card(row), "previous_category": r["category"]}


def _save_manual_site(place_id: int, url: str, check: dict | None) -> dict:
    """Сохраняет вписанный сайт (пусто — убрать) и пересчитывает категорию и оценку."""
    with connect() as c:
        row = c.execute("""UPDATE places SET website_manual = %s,
                               website = CASE WHEN %s <> '' THEN %s ELSE website END,
                               site_check = %s, site_checked_at = CASE WHEN %s THEN now() END
                           WHERE id = %s RETURNING *""",
                        (url, url, url, Jsonb(check) if check else None, check is not None, place_id)).fetchone()
        if not url:  # «сайта нет» — вернуть то, что знает карта
            row = c.execute("""UPDATE places SET website = '' WHERE id = %s AND website_manual = ''
                               RETURNING *""", (place_id,)).fetchone()
        category, total, parts = scoring.score(row)
        return c.execute("""UPDATE places SET category = %s, score = %s, score_parts = %s WHERE id = %s
                            RETURNING *""", (category, total, Jsonb(parts), place_id)).fetchone()


class ContactBody(BaseModel):
    channel: str


@app.post("/api/places/{place_id}/contact-log")
def add_contact(place_id: int, body: ContactBody, request: Request):
    """Отметка «связался через канал». Новое или только что взятое заведение переходит в «Жду ответа»."""
    auth.require(request)
    ensure_db()
    if body.channel not in CONTACT_CHANNELS:
        raise HTTPException(400, "Неизвестный канал.")
    r = fetch_one("SELECT status FROM places WHERE id = %s", (place_id,))
    if not r:
        raise HTTPException(404, "Такой записи нет.")
    moved = r["status"] in ("new", "work")
    with connect() as c:
        c.execute("INSERT INTO contact_log(place_id, channel) VALUES (%s, %s)", (place_id, body.channel))
        if moved:
            c.execute("UPDATE places SET status = 'contacted', status_at = now() WHERE id = %s", (place_id,))
    return {"contact_log": _contact_log(place_id), "status": "contacted" if moved else r["status"],
            "status_changed": moved}


class AnswerBody(BaseModel):
    answered: bool | None


@app.post("/api/contact-log/{entry_id}/answer")
def set_answer(entry_id: int, body: AnswerBody, request: Request):
    """Ответили (true), не ответили (false) или снова «ждём» (null)."""
    auth.require(request)
    ensure_db()
    row = fetch_one("""UPDATE contact_log SET answered = %s::boolean, answered_at = CASE WHEN %s::boolean IS NULL THEN NULL ELSE now() END
                       WHERE id = %s RETURNING place_id""", (body.answered, body.answered, entry_id))
    if not row:
        raise HTTPException(404, "Такой отметки нет.")
    return {"contact_log": _contact_log(row["place_id"])}


@app.delete("/api/contact-log/{entry_id}")
def delete_contact(entry_id: int, request: Request):
    auth.require(request)
    ensure_db()
    row = fetch_one("DELETE FROM contact_log WHERE id = %s RETURNING place_id", (entry_id,))
    if not row:
        raise HTTPException(404, "Такой отметки нет — возможно, уже удалена.")
    return {"contact_log": _contact_log(row["place_id"])}


@app.get("/api/contact-log/stats")
def contact_stats(request: Request):
    """Какой канал работает: сколько раз связывался, сколько ответили, процент ответа."""
    auth.require(request)
    ensure_db()
    rows = fetch_all("""SELECT channel, count(*) AS total, count(*) FILTER (WHERE answered) AS answered,
                               count(*) FILTER (WHERE answered = false) AS no_answer,
                               count(*) FILTER (WHERE answered IS NULL) AS waiting
                        FROM contact_log GROUP BY channel""")
    by = {r["channel"]: r for r in rows}
    out = []
    for ch, title in CONTACT_CHANNELS.items():
        r = by.get(ch)
        if not r:
            continue
        decided = r["answered"] + r["no_answer"]
        out.append({"channel": ch, "title": title, "total": r["total"], "answered": r["answered"],
                    "no_answer": r["no_answer"], "waiting": r["waiting"],
                    "rate": round(100 * r["answered"] / decided) if decided else None})
    out.sort(key=lambda x: (x["rate"] is None, -(x["rate"] or 0), -x["total"]))
    return {"channels": out}


class StatusBody(BaseModel):
    status: str


@app.post("/api/places/{place_id}/status")
def set_status(place_id: int, body: StatusBody, request: Request):
    auth.require(request)
    ensure_db()
    if body.status not in STATUSES:
        raise HTTPException(400, "Неизвестный статус.")
    r = fetch_one("SELECT status FROM places WHERE id = %s", (place_id,))
    if not r:
        raise HTTPException(404, "Такой записи нет.")
    if r["status"] == body.status:
        return {"changed": False, "status": body.status}
    n = execute("UPDATE places SET status = %s, status_at = now() WHERE id = %s", (body.status, place_id))
    if n != 1:
        raise HTTPException(500, "Статус не сохранился. Попробуй ещё раз.")
    return {"changed": True, "status": body.status, "previous": r["status"]}
