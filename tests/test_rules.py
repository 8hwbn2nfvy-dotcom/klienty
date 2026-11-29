from datetime import date

from app import contacts, scoring


def test_vk_in_website_is_a_channel_not_a_site():
    phones, website, channels = contacts.parse({
        "website": "https://vk.com/shina", "contact:telegram": "@shina", "phone": "8 (8442) 12-34-56; +79001112233"})
    assert website == ""
    assert [c["label"] for c in channels] == ["Telegram", "VK"] or {c["label"] for c in channels} == {"VK", "Telegram"}
    assert phones == ["+7 844 212-34-56", "+7 900 111-22-33"]


def test_catalog_links_are_ignored_and_bare_domain_gets_scheme():
    _, website, channels = contacts.parse({"website": "2gis.ru/volgograd/firm/1", "url": "shina34.ru"})
    assert website == "http://shina34.ru" and channels == []


def test_categories():
    site = {"website": "", "phones": ["1"], "channels": [
        {"kind": "social", "label": "VK", "value": "x", "url": ""},
        {"kind": "messenger", "label": "Telegram", "value": "x", "url": ""}]}
    assert scoring.score(site)[0] == "site"
    assert scoring.score({"website": "", "phones": ["1"], "channels": []})[0] == "card"
    old = {"website": "http://a", "site_check": {"opened": True, "https": False, "viewport": False,
                                                 "footer_year": date.today().year - 10, "text_len": 100,
                                                 "internal_links": 0, "broken_links": 0}}
    cat, total, parts = scoring.score(old)
    assert cat == "upgrade" and total == sum(p["points"] for p in parts)
    fine = {"website": "http://a", "site_check": {"opened": True, "https": True, "viewport": True,
                                                  "footer_year": date.today().year, "text_len": 5000,
                                                  "internal_links": 5, "broken_links": 0}}
    assert scoring.score(fine)[0] is None


def test_site_down_is_not_no_site():
    cat, _, parts = scoring.score({"website": "http://a", "site_check": {"opened": False, "error": "не ответил за 10 секунд"}})
    assert cat == "upgrade"
    assert "не открывается" in parts[1]["label"]


def test_score_clamped():
    p = {"website": "", "phones": [], "channels": []}
    assert 0 <= scoring.score(p)[1] <= 100


def test_2gis_site_from_name_and_merge_names():
    from app.merge import find_pairs
    from app.sources.dgis import site_from_name
    assert site_from_name("700shin.ru, шиномонтажная мастерская") == "http://700shin.ru"
    assert site_from_name("Шина34, шинный центр") == ""
    assert site_from_name("700 shin.ru, сервисный центр") == "http://700shin.ru"
    osm = [{"id": 1, "source": "osm", "city": "v", "name": "Шина34", "lat": 48.7, "lon": 44.5, "phones": []}]
    dgis = [{"id": 2, "source": "2gis", "city": "v", "name": "Шина34, шинный центр", "lat": 48.7005, "lon": 44.5, "phones": []},
            {"id": 3, "source": "2gis", "city": "v", "name": "Шина34, шинный центр", "lat": 48.8, "lon": 44.5, "phones": []}]
    assert find_pairs(osm, dgis) == {1: 2}  # тот же, что рядом; далёкий филиал не склеивается


def test_bot_protected_site_is_not_a_lead():
    cat, _, parts = scoring.score({"website": "https://big.ru", "phones": ["1"], "channels": [],
                                   "site_check": {"opened": False, "protected": True, "status_code": 401}})
    assert cat is None and "защищён" in parts[0]["label"]


def test_niche_catalog_is_consistent():
    import re
    from app import catalog
    ids = [n.id for n in catalog.NICHES]
    assert len(ids) == len(set(ids)) == 36
    for n in catalog.NICHES:
        assert n.group in catalog.GROUPS and n.search_text and n.osm_filters
        assert {"site", "card", "upgrade", "manual"} <= set(n.offer)
        for f in n.osm_filters:  # каждый фильтр — набор условий в квадратных скобках
            assert re.fullmatch(r'(\["[a-z:_]+"(=|~)"[^"]+"(,i)?\]|\["[a-z:_]+"\])+', f), f


def test_all_osm_contacts_are_taken():
    phones, website, channels = contacts.parse({
        "phone": "+7 (8442) 11-22-33", "contact:phone:2": "8 900 111-22-33", "phone:mobile": "+79002223344",
        "fax": "+7 8442 00-00-00", "contact:whatsapp": "yes", "contact:telegram": "+7 900 111 22 33",
        "contact:instagram": "@shina_vlg", "contact:viber": "89005556677", "website": "https://shina34.ru"})
    assert phones == ["+7 844 211-22-33", "+7 900 111-22-33", "+7 900 222-33-44"]  # факс не телефон
    by = {c["label"]: c["url"] for c in channels}
    assert by["WhatsApp"] == "https://wa.me/78442112233"  # «yes» — на основной номер
    assert by["Telegram"] == "https://t.me/+79001112233"
    assert by["Instagram"] == "https://instagram.com/shina_vlg"
    assert by["Viber"] == "viber://chat?number=%2B79005556677"
    assert website == "https://shina34.ru"
