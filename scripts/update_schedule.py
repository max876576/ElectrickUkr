#!/usr/bin/env python3
"""Fetch the public DTEK Odesa outage page and extract its embedded schedule JSON.

The script deliberately keeps only the public schedule objects (preset and fact).
It does not save address information, CSRF tokens, cookies, or personal data.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

URL = "https://www.dtek-oem.com.ua/ua/shutdowns"
OUTPUT = Path("data/schedule.json")
GROUPS = {f"GPV{i}.{j}" for i in range(1, 7) for j in (1, 2)}


def extract_js_object(source: str, property_name: str):
    marker = f"DisconSchedule.{property_name}"
    pos = source.find(marker)
    if pos < 0:
        raise ValueError(f"У відповіді ДТЕК не знайдено {marker}.")
    equals = source.find("=", pos + len(marker))
    if equals < 0:
        raise ValueError(f"Не знайдено знак '=' після {marker}.")
    start = equals + 1
    while start < len(source) and source[start].isspace():
        start += 1
    try:
        value, end = json.JSONDecoder().raw_decode(source[start:])
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Не вдалося розібрати {marker} як JSON: {exc}. "
            "Можливо, ДТЕК змінив формат сторінки."
        ) from exc
    if not isinstance(value, dict):
        raise ValueError(f"{marker} має бути об'єктом JSON.")
    return value


def fetch_page() -> str:
    request = Request(
        URL,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; PowerMonitor/2.0; +https://github.com/)",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.5",
            "Cache-Control": "no-cache",
        },
    )
    try:
        with urlopen(request, timeout=35) as response:
            raw = response.read()
            charset = response.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, errors="replace")
    except HTTPError as exc:
        raise RuntimeError(f"ДТЕК відповів HTTP {exc.code}.") from exc
    except URLError as exc:
        raise RuntimeError(f"Не вдалося під'єднатися до ДТЕК: {exc.reason}") from exc


def main() -> int:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    html = fetch_page()
    preset = extract_js_object(html, "preset")
    fact = extract_js_object(html, "fact")

    preset_data = preset.get("data")
    fact_data = fact.get("data")
    if not isinstance(preset_data, dict) or not isinstance(fact_data, dict):
        raise ValueError("У відповіді ДТЕК немає масивів preset.data або fact.data.")

    available_groups = set(preset_data)
    if not GROUPS.issubset(available_groups):
        raise ValueError(
            "У графіку не знайдено всі 12 черг. "
            f"Знайдено: {', '.join(sorted(available_groups))}"
        )
    for group in GROUPS:
        if not isinstance(preset_data[group], dict):
            raise ValueError(f"Некоректний розклад для {group}.")

    # Keep only fields required by the website. The address dictionary and
    # transient CSRF/session fields from the DTEK page are intentionally omitted.
    safe_preset = {
        "days": preset.get("days", {}),
        "days_mini": preset.get("days_mini", {}),
        "sch_names": preset.get("sch_names", {}),
        "time_zone": preset.get("time_zone", {}),
        "time_type": preset.get("time_type", {}),
        "data": preset_data,
        "updateFact": preset.get("updateFact"),
    }
    safe_fact = {
        "data": fact_data,
        "update": fact.get("update"),
        "today": fact.get("today"),
    }
    payload = {
        "source": URL,
        "mode": "automatic",
        "fetchedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "preset": safe_preset,
        "fact": safe_fact,
    }

    # Avoid a Git commit every 15 minutes if DTEK's schedule has not changed.
    old = None
    if OUTPUT.exists():
        try:
            old = json.loads(OUTPUT.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            old = None

    comparable = lambda obj: {
        key: value for key, value in obj.items() if key != "fetchedAt"
    } if isinstance(obj, dict) else obj

    if old and comparable(old) == comparable(payload):
        print("Графік не змінився; файл залишено без змін.")
        return 0

    OUTPUT.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    print(
        f"Збережено оновлений графік: {len(fact_data)} фактичних днів, "
        f"{len(preset_data)} черг. Оновлення ДТЕК: {fact.get('update') or preset.get('updateFact')}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ПОМИЛКА ОНОВЛЕННЯ: {exc}", file=sys.stderr)
        raise SystemExit(1)
