"""Весь путь: вход → настройки → поиск → список → карточка → статусы → перезапуск."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from tests.conftest import PASSWORD


@pytest.fixture()
def client(clean_db, fake_server):
    from app.main import app
    with TestClient(app) as c:
        yield c


def login(c):
    r = c.post("/api/login", json={"password": PASSWORD})
    assert r.status_code == 200, r.text


def wait_job(c, job_id, timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        job = c.get(f"/api/jobs/{job_id}").json()["job"]
        if job["status"] in ("done", "error", "cancelled"):
            return job
        time.sleep(0.2)
    raise AssertionError("job did not finish")


def test_pages_require_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.get("/api/places").status_code == 401
    assert client.post("/api/login", json={"password": "wrong"}).status_code == 401
    assert client.post("/api/setup/hash", json={"password": "12345678", "password2": "12345678"}).status_code == 403
    login(client)
    for path in ("/", "/filters", "/makety", "/history", "/work", "/settings"):
        r = client.get(path)
        assert r.status_code == 200 and 'id="main"' in r.text and "[hidden]" not in r.text
    assert client.get("/static/app.css").text.startswith("/*")
    assert "[hidden] { display: none !important; }" in client.get("/static/app.css").text


def test_health(client):
    h = client.get("/api/health").json()
    assert h["db"] == "ok" and h["password_set"] is True


def test_settings_changed_flag(client):
    login(client)
    s = client.get("/api/settings").json()
    assert s["settings"]["niches"] == ["tyres"] and s["settings"]["cities"] == ["volgograd"] and s["settings"]["amount"] == 10
    assert s["settings"]["categories"] == ["site", "card", "upgrade", "manual"]
    assert client.put("/api/settings", json={"cities": []}).status_code == 400
    assert client.put("/api/settings", json={"cities": ["volgograd", "mars"]}).status_code == 400
    r = client.put("/api/settings", json={"cities": ["rostov", "volgograd", "rostov"]}).json()
    assert r["settings"]["cities"] == ["volgograd", "rostov"] and r["changed"] == ["cities"]
    assert client.put("/api/settings", json={"cities": ["rostov", "volgograd"]}).json()["changed"] == []
    assert client.put("/api/settings", json={"categories": ["card", "site"]}).json()["settings"]["categories"] == ["site", "card"]
    assert client.put("/api/settings", json={"categories": []}).status_code == 400
    assert client.put("/api/settings", json={"amount": 10}).json()["changed"] == []
    assert client.put("/api/settings", json={"amount": 5}).json()["changed"] == ["amount"]
    assert client.put("/api/settings", json={"amount": 7}).status_code == 400
    r = client.put("/api/settings", json={"sources": {"osm": True, "yandex": True}})
    assert r.status_code == 400 and "позже" in r.json()["detail"]
    client.put("/api/settings", json={"sources": {"osm": False}})
    r = client.post("/api/search")
    assert r.status_code == 400 and "Ни одна карта" in r.json()["detail"]


def test_search_flow(client, fake_server):
    login(client)
    before = dict(fake_server.CALLS)
    job_id = client.post("/api/search").json()["job_id"]
    job = wait_job(client, job_id)
    assert job["status"] == "done", job
    assert job["found"] == 5 and job["to_check"] == 3 and job["checked"] == 3
    assert len(job["points"]) == 5 and job["center"] == [48.70, 44.51]

    places = client.get("/api/places").json()["places"]
    by_name = {p["name"]: p for p in places}
    assert by_name["Шиномонтаж Колесо"]["category"] == "site"
    assert by_name["Шины у Ашота"]["category"] == "card"
    assert by_name["Автошина"]["category"] == "upgrade"
    assert by_name["Резина 24"]["category"] == "upgrade"
    # тестовый «хороший» сайт работает по http — единственный признак «нет https»
    good = client.get(f"/api/places/{by_name['Шинный центр Про']['id']}").json()
    assert [p["label"] for p in good["score_parts"]][1:] == ["нет https"]
    assert good["stale"] is False
    ashot = client.get(f"/api/places/{by_name['Шины у Ашота']['id']}").json()
    assert ashot["stale"] is True and "2016" in " ".join(p["label"] for p in ashot["score_parts"])
    assert by_name["Автошина"]["stale"] is False  # правка старая, но check_date свежая
    assert "Шины Закрыто" not in by_name
    kolesо = by_name["Шиномонтаж Колесо"]
    assert kolesо["phone"].startswith("+7") and {l["label"] for l in kolesо["links"]} == {"VK", "Telegram", "Онлайн-запись"}
    assert job["map_data_at"] and fake_server.CALLS["stale_mirror"] >= 1
    assert good["score"] < by_name["Автошина"]["score"]
    assert [p["score"] for p in places] == sorted((p["score"] for p in places), reverse=True)

    card = client.get(f"/api/places/{by_name['Автошина']['id']}").json()
    labels = " | ".join(p["label"] for p in card["score_parts"])
    assert "нет https" in labels and "мобильной" in labels and "2014" in labels and "битые" in labels
    assert card["object_url"] == "https://www.openstreetmap.org/way/3"
    down = client.get(f"/api/places/{by_name['Резина 24']['id']}").json()
    assert down["site_check"]["opened"] is False and "502" in down["site_check"]["error"]

    pid = by_name["Шины у Ашота"]["id"]
    assert client.post(f"/api/places/{pid}/status", json={"status": "work"}).json()["changed"] is True
    assert client.post(f"/api/places/{pid}/status", json={"status": "work"}).json()["changed"] is False
    assert client.post(f"/api/places/{pid}/status", json={"status": "new"}).json()["changed"] is True

    # повтор в те же сутки: Overpass не трогаем, дублей нет, статусы целы
    client.post(f"/api/places/{pid}/status", json={"status": "skipped"})
    job2 = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job2["status"] == "done" and "сохранённого поиска" in job2["message"]
    assert fake_server.CALLS["overpass"] - before["overpass"] == 1
    assert fake_server.CALLS["nominatim"] - before["nominatim"] == 1
    places2 = client.get("/api/places").json()["places"]
    assert len(places2) == len(places)
    assert next(p for p in places2 if p["id"] == pid)["status"] == "skipped"
    assert job2["result_count"] == 4  # пропущенное не попадает в новую выдачу


def test_amount_limits_results(client, fake_server):
    login(client)
    client.put("/api/settings", json={"amount": 5})
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["result_count"] == 5
    client.put("/api/settings", json={"amount": 10})
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["result_count"] == 5 and "новых не появилось" in job["message"]


def test_interrupted_jobs_marked_on_restart(client):
    login(client)
    from app.db import fetch_one
    jid = fetch_one("INSERT INTO jobs(niches, cities, amount, sources, status) VALUES ('{tyres}','{volgograd}',10,'{osm}','running') RETURNING id")["id"]
    from app import jobs
    assert jobs.mark_interrupted() == 1
    job = client.get(f"/api/jobs/{jid}").json()["job"]
    assert job["status"] == "error" and "Повторить" in job["error"]
    new = client.post(f"/api/jobs/{jid}/retry").json()["job_id"]
    assert wait_job(client, new)["status"] == "done"


def test_migrations_are_recorded(client):
    from app.db import fetch_all
    names = [r["name"] for r in fetch_all("SELECT name FROM schema_migrations")]
    assert names == ["001_init.sql", "002_multi_niche_city.sql", "003_cancel_history_freshness.sql", "004_refresh_map_cache.sql", "005_2gis.sql", "006_contacts_known.sql", "007_website_manual.sql", "008_contact_log.sql", "009_site_on_map.sql", "010_mockup_tasks.sql"]
    from app.migrate import migrate
    assert migrate() == []


def test_several_cities_and_niches(client, fake_server):
    """Две ниши × два города: каждая пара — свой запрос к карте, N лучших — на всех вместе."""
    login(client)
    before = fake_server.CALLS["overpass"]
    client.put("/api/settings", json={"cities": ["volgograd", "volzhsky"], "niches": ["tyres", "car_repair"], "amount": 5})
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["status"] == "done", job
    assert fake_server.CALLS["overpass"] - before == 4
    assert job["city_title"] == "Волгоград, Волжский" and job["niche_title"] == "Шиномонтаж, Автосервис"
    assert job["center"] is None and len(job["points"]) == 5
    assert job["result_count"] == 5
    r = client.get("/api/places").json()
    assert r["city"] == "Волгоград, Волжский" and all("city_title" in p for p in r["places"])


def test_categories_limit_the_search(client):
    """«Что ищу» — условие поиска: в выдачу попадают только выбранные категории."""
    login(client)
    client.put("/api/settings", json={"categories": ["site", "card"], "amount": 10})
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["status"] == "done" and job["categories"] == ["site", "card"]
    assert job["result_count"] == 2
    places = client.get("/api/places").json()["places"]
    assert {p["category"] for p in places} == {"site", "card"}
    # потом добавили «Доработку»: прошлые поиски её не выдавали — в списке её нет, пока не поищешь
    client.put("/api/settings", json={"categories": ["site", "card", "upgrade"]})
    assert len(client.get("/api/places").json()["places"]) == 2
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["result_count"] == 5


def test_cancel_and_history(client):
    login(client)
    client.put("/api/settings", json={"niches": ["car_wash"]})  # поддельная карта отвечает на мойки 8 секунд
    job_id = client.post("/api/search").json()["job_id"]
    time.sleep(1.5)
    assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 200
    job = wait_job(client, job_id, timeout=15)
    assert job["status"] == "cancelled" and "ничего не добавлено" in job["message"]
    assert client.get("/api/places").json()["places"] == []
    r = client.post(f"/api/jobs/{job_id}/cancel")
    assert r.status_code == 409 and "ничего не изменилось" in r.json()["detail"]
    hist = client.get("/api/jobs").json()["jobs"]
    assert hist[0]["id"] == job_id and hist[0]["status"] == "cancelled"
    assert client.get("/history").status_code == 200


def test_themes(client):
    login(client)
    for t in ("graphite", "sand", "navy", "light"):
        assert client.put("/api/settings", json={"theme": t}).status_code == 200
    assert client.put("/api/settings", json={"theme": "pink"}).status_code == 400


def test_2gis_with_osm_merges_duplicates(client):
    login(client)
    r = client.put("/api/settings", json={"sources": {"osm": True, "2gis": True}})
    assert r.status_code == 200 and r.json()["settings"]["sources"]["2gis"] is True
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["status"] == "done", job
    places = client.get("/api/places").json()["places"]
    names = [p["name"] for p in places]
    assert "Колесо 34" in names
    assert "Шины у Ашота" not in names and "Шины у Ашота, шиномонтаж" in names  # склеились, осталась запись 2ГИС
    kol = next(p for p in places if p["name"] == "Колесо 34")
    assert kol["category"] == "site" and {l["label"] for l in kol["links"]} == {"VK", "Telegram"}
    card = client.get(f"/api/places/{kol['id']}").json()
    assert card["object_url"] == "https://2gis.ru/firm/70000001000000002" and card["attribution"] == "© 2ГИС"
    assert card["street"] == "Ленина" and card["housenumber"] == "10"
    from app.sources.dgis import used_last_30_days
    assert used_last_30_days() >= 2


def test_2gis_key_problems(client, monkeypatch):
    login(client)
    from app import config
    monkeypatch.setattr(config, "DGIS_API_KEY", "bad")
    r = client.post("/api/sources/2gis/check").json()
    assert r["ok"] is False and "не принял ключ" in r["message"] and "Ключ не активен" in r["message"]
    client.put("/api/settings", json={"sources": {"osm": False, "2gis": True}})
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["status"] == "error" and "не принял ключ" in job["error"]
    monkeypatch.setattr(config, "DGIS_API_KEY", "")
    r = client.post("/api/sources/2gis/check").json()
    assert r["ok"] is False and "DGIS_API_KEY" in r["message"]
    s = client.get("/api/settings").json()
    assert s["settings"]["sources"]["2gis"] is False  # без ключа включить нельзя
    assert client.put("/api/settings", json={"sources": {"osm": True, "2gis": True}}).status_code == 400


def test_2gis_without_contacts_intermediate_mode(client, monkeypatch):
    """Ключ без контактов: список из 2ГИС, контакты из OSM, остальные — «Проверить вручную»."""
    login(client)
    from app import config
    monkeypatch.setattr(config, "DGIS_API_KEY", "nocontacts")
    r = client.post("/api/sources/2gis/check").json()
    assert r["ok"] is True and "промежуточный режим" in r["message"]
    # включён только 2ГИС — OSM всё равно спрашивается ради контактов
    client.put("/api/settings", json={"sources": {"osm": False, "2gis": True},
                                      "categories": ["site", "card", "upgrade", "manual"]})
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["status"] == "done", job
    assert "проверить вручную — " in job["message"]
    places = {p["name"]: p for p in client.get("/api/places").json()["places"]}
    # OSM-записи без пары в 2ГИС не показываются: OSM здесь только помощник
    assert "Автошина" not in places and "Резина 24" not in places
    kol = places["Шиномонтаж Колесо, шиномонтажная мастерская"]
    assert kol["category"] == "site" and {l["label"] for l in kol["links"]} >= {"VK", "Telegram"}
    card = client.get(f"/api/places/{kol['id']}").json()
    assert card["contacts_from"] == "osm" and card["contacts_known"] is True
    ashot = places["Шины у Ашота, шиномонтаж"]  # пара в OSM есть по названию рядом
    assert ashot["category"] == "card" and ashot["phone"]
    plus = places["Резина Плюс, шинный центр"]
    # 2ГИС сам отметил «сайта нет»: это визитка, контакты — в карточке 2ГИС
    assert plus["category"] == "card" and plus["site_on_map"] == "no" and plus["phone"] == ""
    assert plus["contacts_url"].startswith("https://2gis.ru/firm/") and plus["no_site_on_map"] is False
    assert places["Колесо 34"]["category"] == "manual"  # в 2ГИС сайт есть, адрес закрыт
    # повтор в те же сутки берёт 2ГИС из кэша — «проверить вручную» должно остаться
    job2 = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job2["status"] == "done" and "сохранённого поиска" in job2["message"]
    places2 = {p["name"]: p for p in client.get("/api/places").json()["places"]}
    assert places2["Резина Плюс, шинный центр"]["category"] == "card"
    assert places2["Колесо 34"]["category"] == "manual"
    assert places2["Шиномонтаж Колесо, шиномонтажная мастерская"]["category"] == "site"


def test_2gis_check_ok(client):
    login(client)
    r = client.post("/api/sources/2gis/check").json()
    assert r["ok"] is True and "контакты отдаются" in r["message"]


def test_result_page_shows_only_that_search(client, monkeypatch):
    login(client)
    from app import catalog
    monkeypatch.setattr(catalog, "AMOUNTS", [2, *catalog.AMOUNTS])  # в поддельной карте всего 5 подходящих
    assert client.put("/api/settings", json={"amount": 2}).status_code == 200
    first = wait_job(client, client.post("/api/search").json()["job_id"])
    r = client.get(f"/api/jobs/{first['id']}/places").json()
    assert r["job"]["id"] == first["id"] and len(r["places"]) == first["result_count"] == 2
    scores = [p["score"] for p in r["places"]]
    assert scores == sorted(scores, reverse=True)
    page = client.get(f"/search/{first['id']}")
    assert page.status_code == 200 and f"Итог поиска №{first['id']}" in page.text
    # повтор выдаёт следующих, кого ещё не показывали; итог первого поиска не меняется
    second = wait_job(client, client.post("/api/search").json()["job_id"])
    ids1 = {p["id"] for p in r["places"]}
    ids2 = {p["id"] for p in client.get(f"/api/jobs/{second['id']}/places").json()["places"]}
    assert len(ids2) == 2 and not ids1 & ids2 and "Новых в списке: 2" in second["message"]
    third = wait_job(client, client.post("/api/search").json()["job_id"])  # осталось одно непоказанное + одно старое
    ids3 = {p["id"] for p in client.get(f"/api/jobs/{third['id']}/places").json()["places"]}
    assert len(ids3) == 2 and len(ids3 - ids1 - ids2) == 1
    assert {p["id"] for p in client.get(f"/api/jobs/{first['id']}/places").json()["places"]} == ids1
    assert client.get("/api/jobs/999999/places").status_code == 404
    client.cookies.clear()
    assert client.get(f"/search/{first['id']}", follow_redirects=False).status_code == 303


def test_work_page_collects_taken_places(client):
    login(client)
    assert client.get("/api/places/work").json()["places"] == []
    wait_job(client, client.post("/api/search").json()["job_id"])
    places = client.get("/api/places").json()["places"]
    a, b = places[0], places[1]
    client.post(f"/api/places/{a['id']}/status", json={"status": "work"})
    client.post(f"/api/places/{b['id']}/status", json={"status": "work"})
    # другой город в настройках — «В работе» всё равно показывает всё
    client.put("/api/settings", json={"cities": ["saratov"]})
    work = client.get("/api/places/work").json()["places"]
    assert [p["id"] for p in work] == [b["id"], a["id"]]  # сначала недавно взятые
    assert work[0]["city_title"] == "Волгоград" and work[0]["niche_title"] == "Шиномонтаж" and work[0]["status_at"]
    client.post(f"/api/places/{a['id']}/status", json={"status": "new"})
    assert [p["id"] for p in client.get("/api/places/work").json()["places"]] == [b["id"]]
    assert client.get("/work").status_code == 200
    client.cookies.clear()
    assert client.get("/work", follow_redirects=False).status_code == 303
    assert client.get("/api/places/work").status_code == 401


def test_project_stages(client):
    login(client)
    s = client.get("/api/settings").json()["catalog"]
    assert s["pipeline"] == ["work", "contacted", "no_answer", "agreed", "done", "refused"]
    wait_job(client, client.post("/api/search").json()["job_id"])
    pid = client.get("/api/places").json()["places"][0]["id"]
    for st in ("work", "contacted", "no_answer", "agreed", "done"):
        r = client.post(f"/api/places/{pid}/status", json={"status": st}).json()
        assert r["changed"] is True and r["status"] == st
    assert client.post(f"/api/places/{pid}/status", json={"status": "done"}).json()["changed"] is False
    assert client.post(f"/api/places/{pid}/status", json={"status": "paid"}).status_code == 400
    work = client.get("/api/places/work").json()["places"]
    assert [p["status"] for p in work] == ["done"]  # завершённые тоже отдаются, страница прячет их сама
    # взятое на любом этапе в новую выдачу поиска не попадает
    client.post(f"/api/places/{pid}/status", json={"status": "refused"})
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    ids = {p["id"] for p in client.get(f"/api/jobs/{job['id']}/places").json()["places"]}
    assert pid not in ids


def test_manual_website_and_breakdown(client, fake_server):
    login(client)
    client.put("/api/settings", json={"categories": ["site", "card"], "amount": 5})
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    # подробный итог: почему остальные не попали
    assert "Не попали в выдачу" in job["message"] and "«Доработка» — не выбрано в «Что ищу»" in job["message"]
    assert "включи в «Что ищу»: «Доработка»" in job["message"]
    places = {p["name"]: p for p in client.get("/api/places").json()["places"]}
    ashot = places["Шины у Ашота"]
    assert ashot["category"] == "card" and ashot["no_site_on_map"] is True and "yandex.ru/search" in ashot["find_site_url"]
    assert client.post(f"/api/places/{ashot['id']}/website", json={"url": "не сайт"}).status_code == 400
    # «нашёл сайт»: старый сайт → доработка
    from tests.fake_world import BASE
    r = client.post(f"/api/places/{ashot['id']}/website", json={"url": BASE + "/old"}).json()
    assert r["previous_category"] == "card" and r["place"]["category"] == "upgrade" and r["place"]["website_manual"]
    # новый поиск адрес не затирает
    client.put("/api/settings", json={"categories": ["site", "card", "upgrade"]})
    from app.db import execute
    execute("DELETE FROM source_fetches")
    wait_job(client, client.post("/api/search").json()["job_id"])
    card = client.get(f"/api/places/{ashot['id']}").json()
    assert card["website"] == BASE + "/old" and card["category"] == "upgrade"
    # хороший сайт → предлагать нечего
    r = client.post(f"/api/places/{ashot['id']}/website", json={"url": BASE + "/good"}).json()
    assert r["place"]["category"] == "upgrade"  # тестовый «хороший» сайт по http — признак «нет https»
    # «сайта нет» — адрес убран, снова визитка
    r = client.post(f"/api/places/{ashot['id']}/website", json={"url": ""}).json()
    assert r["place"]["category"] == "card" and r["place"]["website_manual"] == ""


def test_contact_log_and_channel_stats(client):
    login(client)
    wait_job(client, client.post("/api/search").json()["job_id"])
    places = client.get("/api/places").json()["places"]
    a, b = places[0]["id"], places[1]["id"]
    assert client.post(f"/api/places/{a}/contact-log", json={"channel": "pigeon"}).status_code == 400
    r = client.post(f"/api/places/{a}/contact-log", json={"channel": "whatsapp"}).json()
    assert r["status_changed"] is True and r["status"] == "contacted" and r["contact_log"][0]["answered"] is None
    e1 = r["contact_log"][0]["id"]
    r = client.post(f"/api/places/{a}/contact-log", json={"channel": "call"}).json()
    assert r["status_changed"] is False and len(r["contact_log"]) == 2  # этап уже «жду ответа» — не трогаем
    e2 = r["contact_log"][0]["id"]
    client.post(f"/api/contact-log/{e1}/answer", json={"answered": True})
    client.post(f"/api/contact-log/{e2}/answer", json={"answered": False})
    r = client.post(f"/api/places/{b}/contact-log", json={"channel": "whatsapp"}).json()
    client.post(f"/api/contact-log/{r['contact_log'][0]['id']}/answer", json={"answered": False})
    card = client.get(f"/api/places/{a}").json()
    assert [e["channel"] for e in card["contact_log"]] == ["call", "whatsapp"]
    stats = {c["channel"]: c for c in client.get("/api/contact-log/stats").json()["channels"]}
    assert stats["whatsapp"]["total"] == 2 and stats["whatsapp"]["answered"] == 1 and stats["whatsapp"]["rate"] == 50
    assert stats["call"]["rate"] == 0
    assert client.delete(f"/api/contact-log/{e2}").status_code == 200
    assert client.delete(f"/api/contact-log/{e2}").status_code == 404
    assert "call" not in {c["channel"] for c in client.get("/api/contact-log/stats").json()["channels"]}
    assert client.post(f"/api/contact-log/{e1}/answer", json={"answered": None}).json()["contact_log"][0]["answered"] is None


def test_one_failing_pair_does_not_kill_search(client, fake_server, monkeypatch):
    login(client)
    from app import config
    monkeypatch.setattr(config, "OVERPASS_RETRY_PAUSES", (0, 0))
    # без зеркала с устаревшими данными: иначе агент возьмёт их про запас вместо ошибки
    monkeypatch.setattr(config, "OVERPASS_URLS", [u for u in config.OVERPASS_URLS if "stale" not in u])
    client.put("/api/settings", json={"niches": ["tyres", "dance"]})
    before = fake_server.CALLS.get("dance_504", 0)
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["status"] == "done", job
    assert "Не удалось получить с карты: Школа танцев · Волгоград" in job["message"]
    assert fake_server.CALLS["dance_504"] - before == 3  # три круга
    assert job["result_count"] > 0
    client.put("/api/settings", json={"niches": ["dance"]})
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["status"] == "error" and "пробовал 3 раза" in job["error"]


def test_amount_is_a_hard_cap_with_manual(client, monkeypatch):
    login(client)
    from app import config
    monkeypatch.setattr(config, "DGIS_API_KEY", "nocontacts")
    client.put("/api/settings", json={"sources": {"osm": False, "2gis": True}, "amount": 5,
                                      "categories": ["site", "card", "upgrade", "manual"]})
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["status"] == "done" and job["result_count"] <= 5


def test_2gis_asks_only_for_places_without_site(client, fake_server, monkeypatch):
    """«Что ищу»: сайт и визитка → у 2ГИС спрашиваются только заведения без сайта в карточке."""
    login(client)
    from app import config
    monkeypatch.setattr(config, "DGIS_API_KEY", "nocontacts")
    client.put("/api/settings", json={"sources": {"osm": False, "2gis": True}, "categories": ["site", "card"]})
    fake_server.CALLS["has_site"] = []
    job = wait_job(client, client.post("/api/search").json()["job_id"])
    assert job["status"] == "done", job
    assert set(fake_server.CALLS["has_site"]) == {"false"}  # «с сайтом» не спрашивали — лимит не тратится
    places = client.get(f"/api/jobs/{job['id']}/places").json()["places"]
    assert places and all(p["site_on_map"] == "no" for p in places)
    assert "Колесо 34" not in {p["name"] for p in places}
