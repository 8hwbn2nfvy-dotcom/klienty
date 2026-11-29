"""Промт для Claude Code по снимку карточки (кнопка «Сборка М»).

Текст промта живёт только в шаблоне prompts/maket_template.md, особенности ниши —
в prompts/niches/<id ниши>.md. Здесь — только подстановка плейсхолдеров {{...}}.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
TEMPLATE = ROOT / "prompts" / "maket_template.md"
NICHES_DIR = ROOT / "prompts" / "niches"

PLACEHOLDERS = ("slug", "name", "niche", "city", "address", "phone", "hours", "rating", "channels",
                "osm_link", "mode", "data_json", "niche_hints")
NONE = "нет в данных"
_TOKEN = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


class PromptError(RuntimeError):
    """Шаблон промта сломан: текст показывается владельцу как есть."""


def niche_hints_path(niche_id: str) -> Path:
    return NICHES_DIR / f"{niche_id}.md"


def build_make_prompt(snapshot: dict, template: str | None = None,
                      niche_hints: str | None = None) -> tuple[str, list[str]]:
    """Собирает текст промта. Возвращает (текст, предупреждения для владельца).

    template и niche_hints — для тестов; по умолчанию читаются файлы из prompts/.
    Неизвестный плейсхолдер в шаблоне — PromptError: лучше ошибка на странице, чем промт с дырой.
    """
    warnings: list[str] = []
    if template is None:
        try:
            template = TEMPLATE.read_text(encoding="utf-8")
        except FileNotFoundError as e:
            raise PromptError("Нет файла шаблона prompts/maket_template.md — промт собрать не из чего.") from e
    if niche_hints is None:
        path = niche_hints_path(snapshot.get("niche_id", ""))
        if path.is_file():
            niche_hints = path.read_text(encoding="utf-8").strip()
        else:
            niche_hints = "Особенности ниши не описаны. Опирайся только на данные компании."
            warnings.append(f"Нет файла prompts/niches/{snapshot.get('niche_id')}.md: "
                            "в промт ушла строка «особенности ниши не описаны».")

    channels = "\n".join(f"- {c['label']}: {c['url']}" for c in snapshot.get("channels") or []) or NONE
    rating = snapshot.get("rating")
    values = {
        "slug": snapshot["slug"],
        "name": snapshot["name"],
        "niche": snapshot["niche"],
        "city": snapshot["city"],
        "address": snapshot.get("address") or NONE,
        "phone": snapshot.get("phone") or NONE,
        "hours": snapshot.get("hours") or NONE,
        "rating": NONE if rating is None else f"{rating} (оценок: {snapshot.get('rating_count') or NONE})",
        "channels": channels,
        "osm_link": snapshot.get("osm_link") or NONE,
        "mode": snapshot["mode"],
        "data_json": json.dumps(snapshot, ensure_ascii=False, indent=2),
        "niche_hints": niche_hints,
    }
    unknown: set[str] = set()

    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key not in values:
            unknown.add(key)
            return m.group(0)
        return str(values[key])

    # Один проход: текст из данных (например, «{{name}}» в названии) повторно не подставляется.
    text = _TOKEN.sub(sub, template)
    if unknown:
        raise PromptError("В шаблоне промта неизвестные плейсхолдеры: " + ", ".join(sorted(unknown))
                          + ". Исправь prompts/maket_template.md.")
    return text, warnings
