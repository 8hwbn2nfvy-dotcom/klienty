"""Задачи на сборку макета: кнопка «Сборка М» в карточке и страница «Макеты».

Агент макеты не делает. Он сохраняет снимок карточки, собирает по нему промт
(app/prompt/build_make_prompt.py) и ставит задачу «в очереди». Промт владелец
вставляет в Claude Code сам; статус «собран» или «ошибка» ставит тоже он.
"""
from __future__ import annotations

import re
import secrets
import string
from datetime import datetime, timezone
from urllib.parse import urlsplit

import psycopg

from app import catalog
from app.db import Jsonb, connect, fetch_all, fetch_one
from app.prompt.build_make_prompt import build_make_prompt
from app.scoring import CATEGORIES
from app.sources import get as get_source

STATUSES = {"queued": "в очереди", "built": "собран", "error": "ошибка"}
MODES = ("site", "card", "upgrade")  # «Проверить вручную» — без данных, макет не из чего собирать
_ALPHABET = string.ascii_lowercase + string.digits


class MockupError(ValueError):
    """Понятная ошибка для страницы; status — HTTP-код."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def make_slug() -> str:
    """Случайная строка из 12 символов [a-z0-9] — она же имя папки макета."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(12))


def make_snapshot(r: dict, slug: str) -> dict:
    """Снимок карточки на момент постановки задачи. Дальнейшие правки места его не меняют."""
    niche = next((catalog.niche(n) for n in r["niches"] if catalog.niche(n)), None)
    city = catalog.city(r["city"])
    src = get_source(r["source"])
    phones = list(r["phones"] or [])
    channels = [{"label": "Позвонить", "value": p, "url": "tel:" + re.sub(r"[^\d+]", "", p)} for p in phones]
    channels += [{"label": c["label"], "value": c["value"], "url": c["url"]}
                 for c in r["channels"] or [] if c.get("url")]
    if r["website"]:
        channels.append({"label": "Сайт", "value": r["website"], "url": r["website"]})
    return {
        "slug": slug,
        "name": r["name"],
        "niche_id": niche.id if niche else (r["niches"][0] if r["niches"] else ""),
        "niche": niche.title if niche else "",
        "city": city.title if city else r["city"],
        "address": ", ".join(x for x in (r["street"], r["housenumber"]) if x) or None,
        "phone": phones[0] if phones else None,
        "phones": phones,
        "hours": r.get("opening_hours") or None,
        "rating": None,
        "rating_count": None,
        "reviews": [],
        "prices": [],
        "services": [],
        "website": r["website"] or None,
        "channels": channels,
        "mode": CATEGORIES[r["category"]].lower(),
        "osm_link": src.object_url(r["ext_type"], r["ext_id"]) if src else None,
        "source": f"{src.title if src else r['source']} ({src.attribution if src and src.attribution else 'данные карты'})",
        "taken_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def _view(t: dict) -> dict:
    s = t["card_snapshot"]
    return {"id": t["id"], "place_id": t["place_id"], "slug": t["slug"], "name": s["name"],
            "niche": s["niche"], "city": s["city"], "mode": t["mode"], "status": t["status"],
            "status_title": STATUSES[t["status"]], "mockup_url": t["mockup_url"],
            "created_at": t["created_at"].isoformat(), "updated_at": t["updated_at"].isoformat()}


def _full(t: dict) -> dict:
    return _view(t) | {"prompt": t["prompt_text"]}


def queued_task_id(place_id: int) -> int | None:
    r = fetch_one("SELECT id FROM mockup_tasks WHERE place_id = %s AND status = 'queued' ORDER BY id LIMIT 1",
                  (place_id,))
    return r["id"] if r else None


def create(place_id: int) -> dict:
    """«Сборка М». Если у места уже есть задача «в очереди» — вернуть её (existing=True), вторую не создавать."""
    r = fetch_one("SELECT * FROM places WHERE id = %s", (place_id,))
    if not r:
        raise MockupError("Такой записи нет (возможно, её удалили).", 404)
    if r["category"] not in MODES:
        raise MockupError("«Сборка М» работает для «создания сайта», «создания визитки» и «доработки». "
                          "У этой записи другая категория.")
    existing = fetch_one("SELECT * FROM mockup_tasks WHERE place_id = %s AND status = 'queued' ORDER BY id LIMIT 1",
                         (place_id,))
    if existing:
        return {"existing": True, "task": _full(existing), "warnings": []}
    slug = make_slug()
    snapshot = make_snapshot(r, slug)
    text, warnings = build_make_prompt(snapshot)
    try:
        with connect() as c:
            t = c.execute("""INSERT INTO mockup_tasks(place_id, card_snapshot, slug, mode, status, prompt_text)
                             VALUES (%s, %s, %s, %s, 'queued', %s) RETURNING *""",
                          (place_id, Jsonb(snapshot), slug, snapshot["mode"], text)).fetchone()
    except psycopg.errors.UniqueViolation:
        # Две кнопки одновременно: уникальный индекс не дал создать вторую задачу — отдаём первую.
        return create(place_id)
    return {"existing": False, "task": _full(t), "warnings": warnings}


def list_tasks(status: str | None) -> list[dict]:
    if status and status not in STATUSES:
        raise MockupError("Неизвестный статус задачи.")
    rows = fetch_all("""SELECT * FROM mockup_tasks WHERE (%(s)s::text IS NULL OR status = %(s)s)
                        ORDER BY created_at DESC, id DESC""", {"s": status})
    return [_view(t) for t in rows]


def counts() -> dict[str, int]:
    """Сколько задач в каждом статусе: для счётчиков на вкладках «Макетов»."""
    out = {k: 0 for k in STATUSES}
    for r in fetch_all("SELECT status, count(*) AS n FROM mockup_tasks GROUP BY status"):
        out[r["status"]] = r["n"]
    return out


def _load(task_id: int) -> dict:
    t = fetch_one("SELECT * FROM mockup_tasks WHERE id = %s", (task_id,))
    if not t:
        raise MockupError("Такой задачи нет (возможно, её удалили).", 404)
    return t


def get(task_id: int) -> dict:
    return _full(_load(task_id))


def clean_url(raw: str | None) -> str | None:
    """Адрес макета: только https://. Пустая строка — адреса нет."""
    v = (raw or "").strip()
    if not v:
        return None
    parts = urlsplit(v)
    if parts.scheme != "https":
        raise MockupError("Адрес макета должен начинаться с https://")
    if not parts.netloc or "." not in parts.netloc or re.search(r"\s", v):
        raise MockupError("Это не похоже на адрес макета. Пример: https://maket-shina.onrender.com")
    return v


def update(task_id: int, changes: dict) -> dict:
    """Ручная смена статуса и адреса. «Собран» без адреса запрещён. Возвращает {changed, task}."""
    t = _load(task_id)
    status = changes.get("status", t["status"])
    if status not in STATUSES:
        raise MockupError("Неизвестный статус задачи.")
    url = clean_url(changes["mockup_url"]) if "mockup_url" in changes else t["mockup_url"]
    if status == "built" and not url:
        raise MockupError("Статус «собран» нельзя поставить без адреса макета (https://…).")
    if status == "queued" and t["status"] != "queued" and t["place_id"]:
        other = fetch_one("""SELECT id FROM mockup_tasks WHERE place_id = %s AND status = 'queued' AND id <> %s""",
                          (t["place_id"], task_id))
        if other:
            raise MockupError(f"У этого заведения уже есть задача в очереди (№{other['id']}).", 409)
    if status == t["status"] and url == t["mockup_url"]:
        return {"changed": False, "task": _full(t)}
    with connect() as c:
        t = c.execute("""UPDATE mockup_tasks SET status = %s, mockup_url = %s, updated_at = now()
                         WHERE id = %s RETURNING *""", (status, url, task_id)).fetchone()
    return {"changed": True, "task": _full(t)}


def delete(task_id: int) -> None:
    with connect() as c:
        if not c.execute("DELETE FROM mockup_tasks WHERE id = %s", (task_id,)).rowcount:
            raise MockupError("Такой задачи нет или она уже удалена.", 404)
