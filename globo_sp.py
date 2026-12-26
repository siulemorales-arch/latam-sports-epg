#!/usr/bin/env python3
"""Actualiza Globo São Paulo desde su guía regional."""

import html
import json
from html.parser import HTMLParser
import re
import time
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree import ElementTree as XML
from zoneinfo import ZoneInfo


CHANNEL_IDS = ("globo.sp.brasil.latam", "globo.sp.latam")
NAME = "Globo SP"
GUIDE = "https://americatvguide.com/pt/br/channel/tv_globo_sao_paulo"
OFFICIAL_GUIDE = "https://redeglobo.globo.com/sao-paulo/programacao/"
OFFICIAL_CHANNEL_CODE = "GGP1"
BRAZIL = ZoneInfo("America/Sao_Paulo")
ET = ZoneInfo("America/New_York")
ITEM = re.compile(r'href="/pt/br/c/tv-globo-sao-paulo/(\d{6})/[^\"]+" title="([^\"]+)"')
HEADING = re.compile(r'<h5>Hoje - (\d{1,2})/(\d{1,2})/(\d{2})')


def fetch_page(url=GUIDE):
    """Retry transient transport failures without accepting stale/empty data."""
    for attempt, timeout in enumerate((30, 45, 60)):
        request = Request(url, headers={"User-Agent": "Mozilla/5.0 (latam-sports-epg)"})
        try:
            with urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8")
        except HTTPError as exc:
            # Access denial and other permanent errors need a real source fix.
            if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == 2:
                raise
        except (URLError, TimeoutError, ConnectionError, IncompleteRead):
            if attempt == 2:
                raise
        print(f"{NAME}: fallo temporal de fuente; reintento {attempt + 2}/3")
        time.sleep(2 * (attempt + 1))


class OfficialGradeParser(HTMLParser):
    """Read Globo's server-rendered, regional, multi-day guide."""
    def __init__(self):
        super().__init__()
        self.grades = []

    def handle_starttag(self, tag, attrs):
        if tag != "section":
            return
        for key, value in attrs:
            if key != "data-props" or not value or '"grade"' not in value:
                continue
            try:
                data = json.loads(value)
                grade = data.get("context", {}).get("grade", [])
            except (ValueError, AttributeError):
                continue
            if isinstance(grade, list):
                self.grades.extend(grade)


def parse_official(page):
    parser = OfficialGradeParser()
    parser.feed(page)
    shows = set()
    for day in parser.grades:
        if day.get("channel", {}).get("code") != OFFICIAL_CHANNEL_CODE:
            continue
        for slot in day.get("slots", []):
            try:
                start = datetime.fromisoformat(slot["scheduledDate"])
                if start.tzinfo is None or start.utcoffset() is None:
                    continue
                h, m, sec = map(int, slot["duration"].split(":"))
                if h < 0 or not 0 <= m < 60 or not 0 <= sec < 60:
                    continue
                stop = start + timedelta(hours=h, minutes=m, seconds=sec)
                title = (slot.get("name") or slot.get("showName") or "").strip()
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if title and stop > start:
                shows.add((start.astimezone(ET), stop.astimezone(ET), title))
    return sorted(shows)


def continuous_until(shows, now):
    """Require actual coverage starting now, not just a distant last slot."""
    end = now
    for start, stop, title in sorted(shows):
        if not title or stop <= end:
            continue
        if start > end:
            break
        end = stop
    return end


def complete(shows, now):
    return len(shows) >= 20 and continuous_until(shows, now) >= now + timedelta(hours=12)


def fetch_legacy():
    page = fetch_page()
    match = HEADING.search(page)
    if not match:
        raise SystemExit("La guía de Globo SP no publicó su fecha")
    day, month, year = map(int, match.groups())
    guide_date = datetime(2000 + year, month, day, tzinfo=BRAZIL).date()
    if abs((guide_date - datetime.now(BRAZIL).date()).days) > 1:
        raise SystemExit(f"Guía de Globo SP desactualizada: {guide_date}")
    starts = []
    for code, raw_title in ITEM.findall(page):
        date_day, hour, minute = int(code[:2]), int(code[2:4]), int(code[4:6])
        on_date = next((guide_date + timedelta(days=shift) for shift in (-1, 0, 1)
                        if (guide_date + timedelta(days=shift)).day == date_day), None)
        if on_date is None:
            continue
        title = re.sub(r"^\d{2}:\d{2}\s+", "", html.unescape(raw_title)).strip()
        start = datetime(on_date.year, on_date.month, on_date.day, hour, minute, tzinfo=BRAZIL)
        starts.append((start.astimezone(ET), title))
    starts = sorted(set(starts))
    return [(start, starts[index + 1][0], title)
            for index, (start, title) in enumerate(starts[:-1])
            if starts[index + 1][0] > start and title]


def fetch():
    now = datetime.now(ET)
    try:
        shows = parse_official(fetch_page(OFFICIAL_GUIDE))
        if complete(shows, now):
            print(f"{NAME}: fuente oficial GGP1, cobertura hasta {continuous_until(shows, now).isoformat()}")
            return shows
        print(f"::warning::{NAME}: fuente oficial parcial ({len(shows)} intervalos)")
    except Exception as exc:
        print(f"::warning::{NAME}: fuente oficial no disponible: {exc}")
    return fetch_legacy()


def main():
    shows = fetch()
    if not complete(shows, datetime.now(ET)):
        raise SystemExit(f"Guía de Globo SP incompleta: {len(shows)}")
    path = Path("epg.xml")
    document = XML.parse(path)
    root = document.getroot()
    existing = {c.get("id"): c for c in root.findall("channel")}
    for channel_id in CHANNEL_IDS:
        channels = [c for c in root.findall("channel") if c.get("id") == channel_id]
        if len(channels) > 1:
            raise SystemExit(f"ID duplicado: {channel_id}")
        if not channels:
            channel = XML.Element("channel", {"id": channel_id})
            XML.SubElement(channel, "display-name", {"lang": "pt"}).text = NAME
            XML.SubElement(channel, "display-name", {"lang": "pt"}).text = "TV Globo São Paulo"
            root.insert(len(root.findall("channel")), channel)
            existing[channel_id] = channel
    for programme in list(root.findall("programme")):
        if programme.get("channel") in CHANNEL_IDS:
            root.remove(programme)
    for channel_id in CHANNEL_IDS:
        for start, stop, title in shows:
            programme = XML.SubElement(root, "programme", {
                "start": start.strftime("%Y%m%d%H%M%S %z"),
                "stop": stop.strftime("%Y%m%d%H%M%S %z"),
                "channel": channel_id,
            })
            XML.SubElement(programme, "title", {"lang": "pt"}).text = title
    XML.indent(root, space="  ")
    temporary = path.with_suffix(".xml.tmp")
    document.write(temporary, encoding="utf-8", xml_declaration=True)
    temporary.replace(path)
    print(f"{NAME}: {len(shows)} programas; ET")


if __name__ == "__main__":
    main()
