"""«Фильтры» вместо отдельных окон, меню v2 и задачи на макеты («Сборка М», страница «Макеты»)."""
from __future__ import annotations

import json
import re

import pytest

from app.prompt.build_make_prompt import PLACEHOLDERS, TEMPLATE, PromptError, build_make_prompt
from app import catalog
from tests.test_flow import client, login, wait_job  # noqa: F401  (фикстура client)


def test_menu_and_old_routes(client):
    login(client)
    html = client.get("/").text
    menu = re.search(r'<nav id="menu".*?</nav>', html, re.S).group(0)
    assert re.findall(r">([^<>]+)</(?:a|button)>", menu) == ["Список", "Фильтры", "Макеты", "История", "Настройки"]
    assert 'href="/work"' in html  # «В работе» — ссылкой со «Списка»
    assert "data-logout" in client.get("/settings").text  # «Выйти» — только в «Настройках»
    for old in ("/niches", "/cities", "/amount", "/sources"):
        r = client.get(old, follow_redirects=False)
        assert r.status_code == 301 and r.headers["location"] == "/filters"
    page = client.get("/filters").text
    assert page.count('id="save"') == 1 and "Сохранить" in page
    assert client.get("/makety").status_code == 200


def test_filters_saved_in_one_request(client):
    login(client)
    body = {"niches": ["tyres", "car_wash"], "cities": ["volgograd"], "amount": 20, "sources": {"osm": True}}
    r = client.put("/api/settings", json=body).json()
    assert sorted(r["changed"]) == ["amount", "niches"]
    assert client.put("/api/settings", json=body).json()["changed"] == []
    s = client.get("/api/settings").json()["settings"]
    assert s["niches"] == ["tyres", "car_wash"] and s["amount"] == 20


def test_every_niche_has_hints():
    missing = [n.id for n in catalog.NICHES if not (TEMPLATE.parent / "niches" / f"{n.id}.md").is_file()]
    assert missing == []


def test_prompt_template():
    text = TEMPLATE.read_text(encoding="utf-8")
    for p in PLACEHOLDERS:
        assert "{{" + p + "}}" in text, p
    snap = {"slug": "abc", "name": "Шина {{name}} $1", "niche_id": "tyres", "niche": "Шиномонтаж", "city": "Волгоград",
            "mode": "создание визитки", "channels": []}
    out, warnings = build_make_prompt(snap)
    assert warnings == [] and "Шина {{name}} $1" in out and "mockups/abc/" in out
    # публикация на GitHub Pages и ссылка первой строкой отчёта, без «claude»
    url = "https://8hwbn2nfvy-dotcom.github.io/klienty/mockups/abc/"
    assert url in out and "onrender.com" not in out and "Render **не использовать**" in out
    assert "claude" not in url.lower()
    # правила владельца для макета: каждое должно быть в промте
    for rule in ("подключи его к сессии и склонируй", "Коммит сразу в ветку `main`, без других веток",
                 "Ничего не создавать вне папки `mockups/abc/`", "Новых сервисов на Render и других хостингах не создавать",
                 "Макеты на GitHub Pages", "Ветку `gh-pages` руками не трогать", "ссылки внутри макета — относительные",
                 "нет слов `claude` и `клод`",
                 "`style.css` и `site.js` отвечают кодом 200",
                 "**нет атрибута `name`**", 'method="get"', 'action="spasibo.html"', "`required` у всех полей",
                 "**не считается страницей сайта**", "а не на `tel:`", "«Скопировать телефон» скрыта",
                 "ширина документа равна ширине окна", "спрятанной мобильной панелью меню",
                 "наклонными или бегущими полосами", "**Первая строка отчёта — ссылка на полноценный макет**",
                 "**Первая строка отчёта — ссылка на полноценный макет**, отдельно: " + url, "«дай итог» или «дай ссылку»", "с отметкой «открывается»"):
        assert rule in out, rule
    assert not re.search(r"\{\{(slug|mode|data_json|niche_hints|channels|osm_link)\}\}", out)
    _, warnings = build_make_prompt(snap | {"niche_id": "nope"})
    assert "prompts/niches/nope.md" in warnings[0]
    with pytest.raises(PromptError):
        build_make_prompt(snap, template="{{oops}}", niche_hints="")


def test_mockup_tasks_flow(client, fake_server):
    login(client)
    assert wait_job(client, client.post("/api/search").json()["job_id"])["status"] == "done"
    by_name = {p["name"]: p for p in client.get("/api/places").json()["places"]}
    pid = by_name["Шиномонтаж Колесо"]["id"]
    assert client.get("/api/mockups").json()["tasks"] == []

    r = client.post(f"/api/places/{pid}/mockup").json()
    assert r["existing"] is False
    task = r["task"]
    assert re.fullmatch(r"[a-z0-9]{12}", task["slug"]) and task["status"] == "queued" and task["mode"] == "создание сайта"
    prompt = task["prompt"]
    assert f"mockups/{task['slug']}/" in prompt and "Шиномонтаж Колесо" in prompt and "Mo-Su 09:00-20:00" in prompt
    assert "https://www.openstreetmap.org/node/1" in prompt and "сезонная замена шин" in prompt
    data = json.loads(prompt.split("```json\n", 1)[1].split("\n```", 1)[0])
    assert data["phone"] == "+7 844 211-22-33" and data["address"] == "улица Мира, 5" and data["rating"] is None

    # повтор — та же задача, вторую не создаёт
    again = client.post(f"/api/places/{pid}/mockup").json()
    assert again["existing"] is True and again["task"]["id"] == task["id"]
    assert client.get(f"/api/places/{pid}").json()["queued_task_id"] == task["id"]

    # снимок не меняется от правок карточки
    client.post(f"/api/places/{pid}/website", json={"url": ""})
    assert client.get(f"/api/mockups/{task['id']}").json()["prompt"] == prompt

    # «собран» без адреса нельзя, только https
    tid = task["id"]
    r = client.put(f"/api/mockups/{tid}", json={"status": "built"})
    assert r.status_code == 400 and "без адреса" in r.json()["detail"]
    assert client.put(f"/api/mockups/{tid}", json={"status": "built", "mockup_url": "http://x.ru"}).status_code == 400
    r = client.put(f"/api/mockups/{tid}", json={"status": "built", "mockup_url": "https://maket.onrender.com"}).json()
    assert r["changed"] is True and r["task"]["status"] == "built"
    assert client.put(f"/api/mockups/{tid}", json={"status": "built", "mockup_url": "https://maket.onrender.com"}).json()["changed"] is False
    assert [t["id"] for t in client.get("/api/mockups?status=built").json()["tasks"]] == [tid]
    q = client.get("/api/mockups?status=queued").json()
    assert q["tasks"] == [] and q["counts"] == {"queued": 0, "built": 1, "error": 0}
    assert client.get("/api/mockups?status=bad").status_code == 400

    # после «собран» можно поставить новую задачу; вернуть первую в очередь — нельзя, пока вторая там
    second = client.post(f"/api/places/{pid}/mockup").json()["task"]
    assert second["id"] != tid and second["slug"] != task["slug"]
    r = client.put(f"/api/mockups/{tid}", json={"status": "queued"})
    assert r.status_code == 409

    # «Проверить вручную» и без категории — нельзя
    ok_place = by_name.get("Шинный центр Про")
    if ok_place and ok_place["category"] not in ("site", "card", "upgrade"):
        assert client.post(f"/api/places/{ok_place['id']}/mockup").status_code == 400

    assert client.delete(f"/api/mockups/{tid}").json()["ok"] is True
    assert client.delete(f"/api/mockups/{tid}").status_code == 404
    assert client.post("/api/places/999999/mockup").status_code == 404
