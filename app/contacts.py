"""Разбор контактов из тегов OpenStreetMap: телефоны, сайт, соцсети, мессенджеры, онлайн-запись.

Ссылка на VK или Instagram в теге website — это не сайт, а соцсеть: такие адреса уходят в каналы.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

# Каналы по имени тега (без приставки contact: и хвоста вроде :2): (kind, label, шаблон ссылки для имени).
# kind: social / messenger / booking. label — как показать владельцу.
_CHANNELS: dict[str, tuple[str, str, str]] = {
    "vk": ("social", "VK", "https://vk.com/{}"), "vkontakte": ("social", "VK", "https://vk.com/{}"),
    "ok": ("social", "Одноклассники", "https://ok.ru/{}"), "odnoklassniki": ("social", "Одноклассники", "https://ok.ru/{}"),
    "instagram": ("social", "Instagram", "https://instagram.com/{}"),
    "facebook": ("social", "Facebook", "https://facebook.com/{}"),
    "youtube": ("social", "YouTube", "https://youtube.com/{}"), "rutube": ("social", "Rutube", ""),
    "tiktok": ("social", "TikTok", "https://tiktok.com/@{}"),
    "telegram": ("messenger", "Telegram", "https://t.me/{}"),
    "whatsapp": ("messenger", "WhatsApp", "https://wa.me/{}"),
    "viber": ("messenger", "Viber", ""), "max": ("messenger", "MAX", ""),
    "booking": ("booking", "Онлайн-запись", ""),
}
_BOOKING_KEYS = ("website:booking", "contact:booking", "reservation:website", "booking:website")
_PHONE_KEY = re.compile(r"^(contact:)?(phone|mobile)(:[\w]+)*$")
_CHANNEL_KEY = re.compile(r"^(contact:)?([a-z]+)(:[\w]+)?$")
_WEBSITE_KEY = re.compile(r"^(contact:)?(website|url)(:\d+)?$")

# Домены, которые в теге website означают соцсеть, мессенджер или сервис записи, а не свой сайт.
_DOMAIN_CHANNELS: list[tuple[str, str, str]] = [
    ("vk.com", "social", "VK"), ("vk.ru", "social", "VK"), ("ok.ru", "social", "Одноклассники"),
    ("instagram.com", "social", "Instagram"), ("facebook.com", "social", "Facebook"),
    ("youtube.com", "social", "YouTube"), ("tiktok.com", "social", "TikTok"), ("dzen.ru", "social", "Дзен"),
    ("t.me", "messenger", "Telegram"), ("telegram.me", "messenger", "Telegram"),
    ("wa.me", "messenger", "WhatsApp"), ("whatsapp.com", "messenger", "WhatsApp"),
    ("taplink.cc", "social", "Taplink"), ("taplink.ws", "social", "Taplink"),
    ("dikidi.net", "booking", "Онлайн-запись"), ("dikidi.ru", "booking", "Онлайн-запись"),
    ("yclients.com", "booking", "Онлайн-запись"), ("n.yclients.com", "booking", "Онлайн-запись"),
    ("sonline.su", "booking", "Онлайн-запись"),
]
# Каталоги и карты: это не сайт заведения и не канал связи.
_CATALOG_DOMAINS = ("2gis.ru", "2gis.com", "yandex.ru", "yandex.com", "google.com", "avito.ru",
                    "zoon.ru", "flamp.ru", "yell.ru", "goo.gl")


def _split(value: str) -> list[str]:
    return [v.strip() for v in re.split(r"[;,]\s*(?=\S)", value or "") if v.strip()]


def _host(url: str) -> str:
    if "://" not in url:
        url = "http://" + url
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.").removeprefix("m.")
    except ValueError:
        return ""


def _matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _as_url(value: str, template: str) -> str:
    v = value.strip()
    if v.startswith(("http://", "https://")):
        return v
    if re.match(r"^[\w.-]+\.[a-z]{2,}(/|$)", v, re.I):
        return "https://" + v
    if template:
        return template.format(v.lstrip("@").lstrip("+"))
    return ""


def normalize_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if len(digits) == 11 and digits[0] in "78":
        return f"+7 {digits[1:4]} {digits[4:7]}-{digits[7:9]}-{digits[9:11]}"
    return value.strip()


def _digits_ru(value: str) -> str:
    """Номер для ссылок мессенджеров: только цифры, российские 8… → 7…"""
    d = re.sub(r"\D", "", value)
    return "7" + d[1:] if len(d) == 11 and d[0] == "8" else d


def _messenger_url(name: str, value: str) -> str:
    """WhatsApp, Telegram, Viber: номером или именем — рабочая ссылка."""
    v = value.strip()
    if v.startswith(("http://", "https://", "viber://", "tg://")):
        return v
    is_number = len(re.sub(r"\D", "", v)) >= 10 and not re.search(r"[a-zA-Z_]", v)
    if name == "whatsapp":
        return "https://wa.me/" + _digits_ru(v) if is_number else _as_url(v, "https://wa.me/{}")
    if name == "telegram":
        return "https://t.me/+" + _digits_ru(v) if is_number else _as_url(v, "https://t.me/{}")
    if name == "viber" and is_number:
        return "viber://chat?number=%2B" + _digits_ru(v)
    return _as_url(v, "")


def parse(tags: dict[str, str]) -> tuple[list[str], str, list[dict]]:
    """Возвращает (все телефоны, свой сайт или "", все каналы).

    Берутся все теги карты, где бывают контакты: phone, contact:phone, phone:mobile, contact:phone:2,
    mobile, contact:whatsapp (номером, именем или «yes» — тогда это первый телефон) и так далее."""
    phones: list[str] = []
    for key in sorted(tags, key=lambda k: (k != "phone", k)):  # основной телефон первым
        if _PHONE_KEY.match(key) and "fax" not in key:
            for p in _split(tags[key]):
                n = normalize_phone(p)
                if n not in phones:
                    phones.append(n)

    channels: list[dict] = []

    def add(kind: str, label: str, value: str, url: str) -> None:
        if not any(c["label"] == label and (c["value"] == value or (url and c["url"] == url)) for c in channels):
            channels.append({"kind": kind, "label": label, "value": value, "url": url})

    for key in sorted(tags):
        m = _CHANNEL_KEY.match(key)
        name = m.group(2) if m else ""
        if key in _BOOKING_KEYS:
            name = "booking"
        if name not in _CHANNELS or (m and m.group(3) and key not in _BOOKING_KEYS and not m.group(3)[1:].isdigit()):
            continue
        kind, label, template = _CHANNELS[name]
        for v in _split(tags[key]):
            if v.lower() == "yes":  # «есть WhatsApp» без номера — значит, на основной телефон
                if not phones:
                    continue
                v = phones[0]
            if v.lower() == "no":
                continue
            url = _messenger_url(name, v) if kind == "messenger" else _as_url(v, template)
            add(kind, label, v, url)

    website = ""
    for key in sorted(tags, key=lambda k: (not k.startswith("website"), k)):
        if not _WEBSITE_KEY.match(key):
            continue
        for v in _split(tags[key]):
            host = _host(v)
            if not host:
                continue
            hit = next(((k, l) for d, k, l in _DOMAIN_CHANNELS if _matches(host, d)), None)
            if hit:
                add(hit[0], hit[1], v, _as_url(v, ""))
            elif any(_matches(host, d) for d in _CATALOG_DOMAINS):
                continue
            elif not website:
                website = v if v.startswith(("http://", "https://")) else "http://" + v

    for key in ("email", "contact:email"):
        for v in _split(tags.get(key, "")):
            add("email", "Почта", v, "mailto:" + v)
    return phones, website, channels


def channel_kinds(channels: list[dict]) -> list[str]:
    """Разные каналы связи кроме телефона и почты: соцсети, мессенджеры, запись (по названию)."""
    out: list[str] = []
    for c in channels:
        if c["kind"] in ("social", "messenger", "booking") and c["label"] not in out:
            out.append(c["label"])
    return out
