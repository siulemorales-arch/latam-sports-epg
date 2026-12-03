#!/usr/bin/env python3
import html as html_lib
import json
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from xml.etree import ElementTree as ET

import requests
from bs4 import BeautifulSoup

GATO = "https://www.gatotv.com/guia_tv/completa"
GATO_CATALOG = "https://www.gatotv.com/canales"
DSPORTS = "https://dsports-widgets.tbxnet.com/widgets/epg/sports"
DSPORTS_API = "https://epg.tbxapis.com/v0/epg/external/entries"
MOVISTAR_SPORTS = "https://www.movistarplus.es/programacion-tv/cpdep"
TELEMUNDO_SPORTS = "https://www.telemundo.com/deportes/telemundo-deportes-ahora"
TELEVEN_EPG = "https://app.televen.com/modules/epg"
FOX_ONE_MX = "https://www.foxone.mx/linearchannel/caliente-live"
DAZN_1_ITALIA = "https://tv-programmi.it/dazn-1"
DAZN_2_ITALIA = "https://guidatv.org/canali/zona-dazn-2"
SKY_SPORT_ITALIA = "https://guidatv.org/canali/sky-sport-hd-1"
PRIME_UCL_UK_CHANNELS = [f"UCL on Prime UK {number:02d}" for number in range(1, 11)]
PRIME_UCL_IT_CHANNELS = [f"UCL on Prime Italia {number:02d}" for number in range(1, 11)]
PRIME_UCL_CHANNELS = PRIME_UCL_UK_CHANNELS + PRIME_UCL_IT_CHANNELS
MANUAL_CHANNELS = Path("manual_channels.json")
# Los cambios diarios en manual_channels.json disparan la publicación del EPG.
ESPN_PREMIUM_AR = "https://americatvguide.com/es/ar/channel/espn_premium"
ESPN_PREMIUM_GAMES = "https://www.futbolenvivoargentina.com/canal/espn-premium-argentina"
TYC_SPORTS_AR = "https://mi.tv/ar/async/channel/tyc-sports"
UA = "Mozilla/5.0 (compatible; latam-sports-epg/1.0; +https://github.com/siulemorales-arch/latam-sports-epg)"
SPORTS = re.compile(r"(?:^|\b)(?:ESPN(?:\s|$)|Fox Sports|TNT Sports|TyC Sports|TUDN|Win Sports|DSports|DirecTV Sports|Claro Sports|Sky Sports|TVC Deportes|Azteca Deportes|CDN Deportes|WAPA 2 Deportes|GolTV|Gol Peru|Gol Caracol|beIN Sports|AYM Sports|Adrenalina Sports|Teledeporte)(?:\b|$)", re.I)
# Además de los deportes, el mismo XML incluye las señales colombianas
# Caracol/RCN y todas las variantes que GatoTV identifique como Venezuela.
# Esto mantiene el descubrimiento dinámico cuando aparezcan señales nuevas.
GENERAL_LATAM = re.compile(r"\b(?:Caracol|RCN)\b|\bVenezuela\b", re.I)
MOVIE_CHANNELS = re.compile(r"\b(?:AMC|Cinemax|Cinecanal|Cine Latino|Cinema Dinamita|De Película|DHE|Europa Europa|Film ?& ?Arts|FX|Golden|HBO|Max|Mórbido|Multipremier|Paramount Network|Sony Movies|Space|Star Channel|Studio Universal|TCM|TNT|Universal TV)\b", re.I)
MOVIE_REGIONS = re.compile(r"\b(?:Latinoamérica|Latinoamerica|México|Mexico|Panregional)\b", re.I)
SPAIN_SPORTS = re.compile(r"(?:M\+ (?:Deportes|Golf|LALIGA|Liga de Campeones|Vamos|Baloncesto)|DAZN|Eurosport|Teledeporte|LALIGA TV|GOL$|Real Madrid TV|Canal Fútbol Replay|Caza y Pesca)", re.I)
EXCLUDE = re.compile(r"Espa(?:n|ñ)a|France|Italia|UK|Portugal", re.I)

TZ_RULES = [
    (re.compile(r"Mexico|México", re.I), "America/Mexico_City"),
    (re.compile(r"Chile|Sur|Argentina|TyC|TNT Sports", re.I), "America/Argentina/Buenos_Aires"),
    (re.compile(r"Colombia|Per[uú]|Ecuador|Win Sports", re.I), "America/Bogota"),
    (re.compile(r"Venezuela", re.I), "America/Caracas"),
    (re.compile(r"USA|Deportes", re.I), "America/New_York"),
]

# Nombres observados en la lista Xtream "1- WEIBTV LAT". XMLTV permite
# varios display-name por señal; así UHF puede asociar los nombres del
# proveedor sin cambiar los IDs estables.
DISPLAY_ALIASES = {
    **{
        f"Fubo Sports {number}": [
            f"FUBO SPORTS {number}", f"FUBO SPORTS {number:02d}",
            f"CA| FUBO PPV {number:02d}",
        ]
        for number in range(1, 11)
    },
    **{
        f"Sky Sports+ {number}": [
            f"SKY SPORTS+ {number}", f"SKY SPORT+ {number}",
            f"UK| SKY SPORT+ {number:02d}",
        ]
        for number in range(1, 11)
    },
    **{
        f"Peacock {number:02d}": [
            f"PEACOCK {number:02d}", f"PEACOCK {number}",
            f"US| PEACOCK PPV {number:02d}",
        ]
        for number in range(1, 21)
    },
    **{
        f"Coupang Play {number}": [
            f"COUPANG PLAY {number}", f"COUPANG PLAY {number:02d}",
            f"KR| COUPANG PLAY PPV {number:02d}",
            *(["KR| COUPANG PLAY PPV"] if number == 1 else []),
        ]
        for number in range(1, 9)
    },
    **{
        f"Setanta {number}": [
            f"SETANTA {number}", f"SETANTA {number:02d}",
            f"IE| SETANTA PPV {number:02d}",
            *(["IE| SETANTA PPV"] if number == 1 else []),
        ]
        for number in range(1, 6)
    },
    **{
        f"MonoMax {number}": [
            f"MONOMAX {number}", f"MONOMAX {number:02d}",
            f"MONO MAX {number}", f"MONO MAX {number:02d}",
            f"UK| MONO MAX PPV {number:02d}",
            *(["UK| MONO MAX PPV"] if number == 1 else []),
        ]
        for number in range(1, 24)
    },
    **{
        name: [name.upper(), name.replace("UCL", "CHAMPIONS LEAGUE")]
        for name in PRIME_UCL_CHANNELS
    },
    **{
        f"Sky Sport {channel} Italia": [
            f"SKY SPORT {channel}", f"SKY SPORT {channel} IT",
            f"SKY SPORT HD {channel - 250}",
        ]
        for channel in range(251, 260)
    },
    "DSPORTS": [
        "DIRECTV SPORTS ARGENTINA", "DIRECTV SPORTS CHILE",
        "DIRECTV SPORTS URUGUAY", "DIRECTV SPORTS PERU",
    ],
    "DSPORTS 2": [
        "DSPORTS II COLOMBIA", "DSPORTS 2 | COLOMBIA",
        "DSPORTS II ARGENTINA", "DSPORTS 2 | ARGENTINA",
    ],
    "DSPORTS+": ["DSPORTS +"],
    "ESPN Sur": ["ESPN Argentina", "ESPN (Argentina)", "ESPN FHD | AR"],
    "ESPN Chile": ["ESPN 1 CH HD", "ESPN 1 HD | CH"],
    "ESPN México": ["ESPN 1 MEX HD", "ESPN 1 MEX FHD", "ESPN 1 HD | MX"],
    "ESPN 4 México": ["ESPN 4 MX", "ESPN 4 HD | MX"],
    "Fox Sports Cono Norte": [
        "FOX SPORT 1 MX", "FOX SPORT 1 MX FHD",
        "FOX SPORTS 1 MX", "FOX SPORTS 1 FHD | MX",
    ],
    "Fox Sports 2 Cono Norte": [
        "FOX SPORTS 2 MX", "FOX SPORTS 2 FHD | MX",
    ],
    "Fox Sports 3 Cono Norte": [
        "FOX SPORTS 3 MX", "FOX SPORTS 3 HD | MX", "FOX SPORTS 3 FHD | MX",
    ],
    "TUDN México": ["TUDN HD | MX", "TUDN MX FHD", "TUDN FHD | MX"],
    "TUDN USA": ["TUDN HD | USA", "TUDN FHD | USA"],
    "FOX One México": ["FOX ONE", "FOX ONE MX", "FOX ONE MEXICO", "CALIENTE TV"],
    "DAZN 1 Italia": ["DAZN 1", "DAZN 1 IT", "DAZN 1 ITALIA", "ZONA DAZN"],
    "DAZN 2 Italia": [
        "DAZN 2", "DAZN 2 IT", "DAZN 2 ITALIA", "ZONA DAZN 2",
        "DAZN 2 HD", "ZONA DAZN 2 HD", "SKY 215",
    ],
    "ESPN Premium Argentina": [
        "ESPN PREMIUM | AR", "ESPN PREMIUM AR", "ESPN PREMIUM ARGENTINA",
        "ESPN PREMIUM FHD | AR", "ESPN PREMIUM HD | AR",
    ],
    "TyC Sports Argentina": [
        "TYC SPORTS ARG", "TYC SPORTS | AR", "TYC SPORTS AR",
        "TYC SPORTS ARGENTINA", "TYC SPORTS HD | AR", "TYC SPORTS FHD | AR",
    ],
    "Telemundo Deportes Ahora (USA)": ["Telemundo Deportes Ahora"],
    "Televen (Venezuela)": ["Televen", "Televen HD"],
    "Venevisión (Venezuela)": ["Venevisión", "Venevision"],
    "Meridiano TV (Venezuela)": ["Meridiano TV", "Meridiano"],
    "Globovisión (Venezuela)": ["Globovisión", "Globovision"],
    "TVES (Venezuela)": ["TVES", "TVes"],
    "IVC (Venezuela)": ["IVC", "IVC Network"],
}

# IDs alternativos para proveedores Xtream que usan el nombre visible como
# epg_channel_id. Se publican además del ID canónico, sin reemplazarlo.
PROVIDER_CHANNEL_IDS = {
    "ESPN Sur": ["ESPN FHD | AR"],
    "DSPORTS": [
        "DSPORTS | AR", "DSPORTS | CO", "DIRECTV SPORTS ARGENTINA",
        "DIRECTV SPORTS CHILE", "DIRECTV SPORTS URUGUAY", "DIRECTV SPORTS PERU",
    ],
    "DSPORTS 2": [
        "DSPORTS II COLOMBIA", "DSPORTS 2 || COLOMBIA",
        "DSPORTS II ARGENTINA", "DSPORTS 2 | ARGENTINA",
    ],
    "DSPORTS+": ["DSPORTS +"],
}

def clean(s):
    return " ".join((s or "").split())

def slug(s):
    if s == "DSPORTS+":
        return "dsports.plus.latam"
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", ".", s).strip(".")
    return s + ".latam"

def timezone_for(name):
    for rx, tz in TZ_RULES:
        if rx.search(name): return ZoneInfo(tz)
    return ZoneInfo("America/Bogota")

def spanish_provider_aliases(name):
    """Nombres observados en la categoría FÚTBOL ESPAÑA de WEIBTV."""
    if not name.endswith(" (España)"):
        return []
    base = name[:-9]
    aliases = {base, base.upper()}
    for quality in ("SD", "HD", "FHD"):
        aliases.add(f"{base} {quality}")
        aliases.add(f"{base.upper()} {quality}")
    # El canal principal aparece como "M+ Deportes" en Movistar, pero
    # muchos proveedores IPTV lo numeran como Deportes 1. Incluimos ambas
    # formas y las variantes "por M+" para que UHF pueda asociarlas solo.
    m = re.fullmatch(r"M\+ Deportes(?: (\d+))?", base, re.I)
    if m:
        number = m.group(1) or "1"
        provider_names = {
            f"M+ DEPORTES {number}", f"MOVISTAR DEPORTES {number}",
            f"DEPORTES {number} POR M+", f"M DEPORTES {number}",
        }
        if number == "1":
            provider_names.update({"MOVISTAR DEPORTES", "DEPORTES POR M+"})
        for provider_name in provider_names:
            aliases.add(provider_name)
            for quality in ("SD", "HD", "FHD"):
                aliases.add(f"{provider_name} {quality}")
    m = re.fullmatch(r"M\+ Liga de Campeones(?: (\d+))?", base, re.I)
    if m:
        number = f" {m.group(1)}" if m.group(1) else ""
        for quality in ("SD", "HD", "FHD"):
            aliases.add(f"LIGA DE CAMPEONES{number} POR M+ {quality}")
    m = re.fullmatch(r"M\+ LALIGA(?: (\d+))?(?: HDR)?", base, re.I)
    if m:
        number = f" {m.group(1)}" if m.group(1) else ""
        for quality in ("SD", "HD", "FHD"):
            aliases.add(f"LALIGA TV{number} POR M+ {quality}")
            aliases.add(f"LALIGA{number} POR M+ {quality}")
    if base.upper().startswith("DAZN LALIGA"):
        number = base[len("DAZN LALIGA"):]
        for quality in ("SD", "HD", "FHD"):
            aliases.add(f"DAZN LALIGA{number} {quality}")
            aliases.add(f"DZN LALIGA{number} {quality}")
    if base.upper().startswith("LALIGA TV HYPERMOTION"):
        number = base[len("LALIGA TV HYPERMOTION"):]
        for quality in ("SD", "HD", "FHD"):
            aliases.add(f"LALIGA TV HYPERMOTION{number} {quality}")
    if base == "GOL": aliases.update({"GOL PLAY", "GOL PLAY HD", "GOL PLAY FHD"})
    if base == "Real Madrid TV": aliases.update({"REAL MADRID TV HD", "REAL MADRID TV FHD"})
    if base == "M+ Golf": aliases.update({"M+ GOL HD", "M+ GOL FHD"})
    return sorted(aliases, key=str.casefold)

def get(url, timeout=30):
    r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
    r.raise_for_status()
    return r.text

def discover_gato_channels():
    soup = BeautifulSoup(get(GATO), "html.parser")
    found = {}
    for a in soup.select('a[href*="/canal/"]'):
        name, href = clean(a.get_text()), a.get("href", "")
        movie_feed = MOVIE_CHANNELS.search(name) and MOVIE_REGIONS.search(name)
        if name and (SPORTS.search(name) or GENERAL_LATAM.search(name) or movie_feed) and not EXCLUDE.search(name):
            found[href] = name
    # La guía completa no siempre muestra todas las señales venezolanas.
    # Complementamos desde el catálogo, que actualmente enumera decenas de
    # variantes y permite descubrir automáticamente las nuevas.
    catalog = BeautifulSoup(get(GATO_CATALOG), "html.parser")
    for a in catalog.select('a[href*="/canal/"]'):
        name, href = clean(a.get_text()), a.get("href", "")
        if name.lower().startswith("canal "):
            name = name[6:]
        movie_feed = MOVIE_CHANNELS.search(name) and MOVIE_REGIONS.search(name)
        if name and (GENERAL_LATAM.search(name) or movie_feed) and not EXCLUDE.search(name):
            found.setdefault(href, name)
    return sorted(found.items(), key=lambda x: x[1].casefold())

def parse_clock(text, day, tz):
    text = clean(text).upper().replace("A. M.", "AM").replace("P. M.", "PM")
    for fmt in ("%I:%M %p", "%H:%M"):
        try:
            t = datetime.strptime(text, fmt).time()
            return datetime.combine(day, t, tzinfo=tz)
        except ValueError:
            pass
    raise ValueError(text)

def scrape_gato_channel(url, name):
    out = []
    fallback_tz = timezone_for(name)
    today = datetime.now(fallback_tz).date()
    # These monitored linear feeds need tomorrow's dated schedule too;
    # today's page alone cannot satisfy the six-hour horizon late in the day.
    monitored_linear = name.startswith(("Caracol", "Cinemax", "Max Anime"))
    guide_days = 5 if name.upper().startswith("ESPN") else (2 if monitored_linear else 1)
    for day_offset in range(guide_days):
        guide_day = today + timedelta(days=day_offset)
        page_url = f"{url.rstrip('/')}/{guide_day.isoformat()}" if guide_days > 1 else url
        html = get(page_url)
        soup = BeautifulSoup(html, "html.parser")
        target = None
        for table in soup.select("table.tbl_EPG"):
            heads = clean(table.get_text(" "))
            if "Hora Inicio" in heads and "Hora Fin" in heads and "Programa" in heads:
                target = table; break
        if target is None: continue
        # GatoTV ya convierte los relojes y publica el desfase usado.
        offset_match = re.search(r"utcOffset\s*:\s*(-?\d+(?:\.\d+)?)", html)
        tz = timezone(timedelta(hours=float(offset_match.group(1)))) if offset_match else fallback_tz
        for tr in target.find_all("tr"):
            times = [clean(x.get_text()) for x in tr.find_all("time")]
            cells = tr.find_all(["td", "th"])
            if len(times) < 2 or len(cells) < 3: continue
            # Cuando GatoTV incluye una miniatura, la tercera celda es solo
            # la imagen y el título real pasa a una cuarta celda. Esto ocurre
            # mucho con SportsCenter y antes producía huecos en ESPN Sur.
            programme_title = tr.select_one(".div_program_title_on_channel")
            title = clean(programme_title.get_text(" ")) if programme_title else clean(cells[-1].get_text(" "))
            if not title or title.lower() == "canal no disponible": continue
            try:
                start = parse_clock(times[0], guide_day, tz)
                stop = parse_clock(times[1], guide_day, tz)
            except ValueError: continue
            if stop <= start:
                if tr.find("time").find_parent(class_="tbl_EPG_TimesColumnOutOfSchedule"):
                    # Overnight carry-in belongs to the previous date, not
                    # the end of this date. GatoTV marks it explicitly.
                    start -= timedelta(days=1)
                else:
                    stop += timedelta(days=1)
            out.append((start, stop, title, "GatoTV"))
    return out

def scrape_dsports():
    # El widget visual recorta la parrilla al ancho visible. Su API oficial
    # entrega la programación completa de varios días en UTC.
    names = {
        "1610": "DSPORTS", "1612": "DSPORTS 2", "1613": "DSPORTS+",
        "1614": "DSPORTS Eventos 1", "1615": "DSPORTS Eventos 2",
        "1616": "DSPORTS Eventos 3", "1618": "DSPORTS Eventos 4",
    }
    result = {name: [] for name in names.values()}
    try:
        payload = requests.get(DSPORTS_API, headers={"User-Agent": UA}, timeout=30)
        payload.raise_for_status()
        for item in payload.json().get("data", {}).get("programs", []):
            name = names.get(str(item.get("ChannelNum", "")))
            title = clean(item.get("Title"))
            if not name or not title: continue
            start = datetime.fromisoformat(item["StartDate"].replace("Z", "+00:00"))
            stop = datetime.fromisoformat(item["EndDate"].replace("Z", "+00:00"))
            if stop > start:
                result[name].append((start, stop, title, "DSPORTS API oficial"))
    except Exception as e:
        print(f"DSPORTS omitido sin inventar datos: {e}", file=sys.stderr)
    return {k:v for k,v in result.items() if v}

def scrape_movistar_sports():
    """Descubre y obtiene todas las señales deportivas de Movistar Plus."""
    result = {}
    try:
        index = BeautifulSoup(get(MOVISTAR_SPORTS), "html.parser")
        feeds = {}
        for a in index.select('a[href*="/programacion-tv/"]'):
            img, href = a.find("img"), a.get("href", "")
            name = clean(img.get("title")) if img else ""
            if name and SPAIN_SPORTS.search(name):
                display = f"{name} (España)"
                feeds[href.split("/2026-")[0]] = display
        tz = ZoneInfo("Europe/Madrid")
        today = datetime.now(tz).date()
        for url, name in sorted(feeds.items(), key=lambda x: x[1].casefold()):
            shows = []
            # Movistar asigna la madrugada (00:00-05:00 aprox.) a la
            # parrilla del día anterior. Consultarla evita que UHF muestre
            # huecos durante esas horas en DAZN y en las señales M+.
            for day_offset in range(-1, 5):
                guide_day = today + timedelta(days=day_offset)
                page_url = f"{url.rstrip('/')}/{guide_day.isoformat()}"
                try:
                    soup = BeautifulSoup(get(page_url), "html.parser")
                except Exception as e:
                    print(f"{name} {guide_day} omitido: {e}", file=sys.stderr)
                    continue
                raw = []
                for box in soup.select("div.box"):
                    title_el, time_el = box.select_one("li.title"), box.select_one("li.time")
                    if not title_el or not time_el: continue
                    title, clock = clean(title_el.get_text(" ")), clean(time_el.get_text(" "))
                    try: moment = parse_clock(clock, guide_day, tz)
                    except ValueError: continue
                    detail = box.find_parent("a", href=True)
                    detail_url = detail.get("href", "") if detail else ""
                    raw.append((moment, title, detail_url))
                # Algunas parrillas empiezan mostrando el programa que
                # comenzó la noche anterior (p. ej. 23:30) y luego pasan a
                # las 08:00 del día elegido. Esa primera hora pertenece al
                # día anterior, no convierte las 08:00 en el día siguiente.
                if (len(raw) >= 2 and raw[0][0].hour >= 18
                        and raw[1][0].hour < 12 and raw[1][0] <= raw[0][0]):
                    raw[0] = (raw[0][0] - timedelta(days=1), raw[0][1], raw[0][2])
                for i in range(1, len(raw)):
                    moment, title, detail_url = raw[i]
                    while moment <= raw[i - 1][0]:
                        moment += timedelta(days=1)
                    raw[i] = (moment, title, detail_url)
                for i, (start, title, detail_url) in enumerate(raw):
                    stop = raw[i + 1][0] if i + 1 < len(raw) else start + timedelta(hours=1)
                    if stop > start:
                        shows.append((start, stop, title, "Movistar Plus oficial"))
                time.sleep(0.06)
            if shows: result[name] = shows
        # En las señales HDR/eventos, UHF debe mostrar una guía continua.
        # Conservamos cada programa oficial y rellenamos únicamente huecos
        # reales con un aviso explícito, tal como pidió el usuario.
        for hdr_name in [name for name in result if " HDR (España)" in name]:
            original = sorted(result[hdr_name], key=lambda x: x[0])
            fillers = []
            for day_offset in range(5):
                day_start = datetime.combine(today + timedelta(days=day_offset), datetime.min.time(), tzinfo=tz)
                day_stop = day_start + timedelta(days=1)
                cursor = day_start
                for start, stop, _title, _source in original:
                    if stop <= day_start or start >= day_stop:
                        continue
                    clipped_start, clipped_stop = max(start, day_start), min(stop, day_stop)
                    if clipped_start > cursor:
                        fillers.append((cursor, clipped_start, f"{hdr_name[:-9]} — Sin emisión", "Relleno explícito"))
                    cursor = max(cursor, clipped_stop)
                if cursor < day_stop:
                    fillers.append((cursor, day_stop, f"{hdr_name[:-9]} — Sin emisión", "Relleno explícito"))
            result[hdr_name] = original + fillers

    except Exception as e:
        print(f"Movistar Plus omitido sin inventar datos: {e}", file=sys.stderr)
    return result

def scrape_telemundo_sports():
    """Usa toda la parrilla fechada que Telemundo publica en NEXT_DATA."""
    name = "Telemundo Deportes Ahora (USA)"
    try:
        page = get(TELEMUNDO_SPORTS)
        match = re.search(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
        if not match:
            raise ValueError("la página no publicó __NEXT_DATA__")
        data = json.loads(html_lib.unescape(match.group(1)))
        schedules = data["props"]["pageProps"]["ramenBentoAPISWRFallbackData"]["broadcastSchedules"]
        items = schedules["TELEMUNDO_DEPORTES_AHORA"]["scheduleItems"]
        shows = []
        for item in items:
            title = clean(item.get("title"))
            if not title: continue
            start = datetime.fromisoformat(item["startDateTime"].replace("Z", "+00:00"))
            stop = datetime.fromisoformat(item["endDateTime"].replace("Z", "+00:00"))
            if stop > start:
                shows.append((start, stop, title, "Telemundo oficial"))
        return {name: shows} if shows else {}
    except Exception as e:
        print(f"Telemundo Deportes Ahora omitido sin inventar datos: {e}", file=sys.stderr)
        return {}

def scrape_venezuela_epg():
    """Extrae la ventana máxima (hoy + 7 días) publicada por Televen Max.

    La aplicación es dinámica. Playwright inicia su sesión de invitado y
    reutilizamos exactamente la llamada EPG que realiza la propia página.
    """
    wanted = {
        "televen": "Televen (Venezuela)",
        "venevision": "Venevisión (Venezuela)",
        "meridiano": "Meridiano TV (Venezuela)",
        "globovision": "Globovisión (Venezuela)",
        "tves": "TVES (Venezuela)",
        "ivc": "IVC (Venezuela)",
    }

    def normalized(value):
        return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", value or "")
                      .encode("ascii", "ignore").decode().lower())

    result = {display: [] for display in wanted.values()}
    try:
        from playwright.sync_api import sync_playwright

        tz = ZoneInfo("America/Caracas")
        today = datetime.now(tz).date()
        page_url = f"{TELEVEN_EPG}?categoryName=All&date={today.isoformat()}"
        channel_payloads, epg_requests = [], []

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context(user_agent=UA, locale="es-VE")
            page = context.new_page()

            def remember_request(request):
                if "/media/tv/epg" in request.url and request.method == "POST":
                    epg_requests.append(request)

            def remember_response(response):
                if "/v3/channels?" in response.url and "type=TV" in response.url:
                    try:
                        channel_payloads.append(response.json())
                    except Exception:
                        pass

            page.on("request", remember_request)
            page.on("response", remember_response)
            page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(12000)
            if not epg_requests:
                raise ValueError("la aplicación no emitió la solicitud EPG")

            channels = []
            for payload in channel_payloads:
                body = payload.get("payload", payload) if isinstance(payload, dict) else {}
                content = body.get("content", []) if isinstance(body, dict) else []
                channels.extend(x for x in content if isinstance(x, dict))

            selected = {}
            for channel in channels:
                label = normalized(channel.get("name", ""))
                for key, display in wanted.items():
                    # Evita confundir Televen con canales de nombre parecido.
                    if (key == "televen" and label in {"televen", "televenhd"}) or (
                        key != "televen" and key in label
                    ):
                        epg_id = str(channel.get("epgId") or "")
                        if epg_id:
                            selected[display] = epg_id

            if not selected:
                raise ValueError("no se encontraron IDs de los seis canales solicitados")

            original = epg_requests[-1]
            epg_url = original.url
            headers = {
                k: v for k, v in original.headers.items()
                if k.lower() not in {"content-length", "host", "cookie"}
            }
            start = datetime.combine(today, datetime.min.time(), tzinfo=tz)
            stop = start + timedelta(days=8)
            body = {
                "channelEpgIds": sorted(set(selected.values())),
                "fromDate": start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "toDate": stop.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            response = context.request.post(epg_url, headers=headers, data=body, timeout=60000)
            if not response.ok:
                raise ValueError(f"servicio EPG respondió HTTP {response.status}")
            epg = response.json()

            for display, epg_id in selected.items():
                for item in epg.get(epg_id, []) if isinstance(epg, dict) else []:
                    title = clean(item.get("title"))
                    if not title or not item.get("start") or not item.get("stop"):
                        continue
                    begin = datetime.fromisoformat(item["start"].replace("Z", "+00:00"))
                    end = datetime.fromisoformat(item["stop"].replace("Z", "+00:00"))
                    if end > begin:
                        result[display].append((begin, end, title, "Televen Max oficial"))
            browser.close()
    except Exception as e:
        print(f"Televen Max omitido sin inventar datos: {e}", file=sys.stderr)
    return {name: shows for name, shows in result.items() if shows}

def scrape_fox_one_mexico():
    """Extrae la parrilla oficial Gracenote usada por FOX One México."""
    name = "FOX One México"
    try:
        shows = []
        today = datetime.now(timezone.utc).date()
        api = "https://data.tmsapi.com/v1.1/stations/155368/airings"
        for day_offset in range(5):
            day = today + timedelta(days=day_offset)
            response = requests.get(api, headers={"User-Agent": UA}, params={
                "api_key": "hj5e3a2skerqupcuqsg9x758",
                "startDateTime": f"{day.isoformat()}T00:00Z",
                "endDateTime": f"{(day + timedelta(days=1)).isoformat()}T00:00Z",
            }, timeout=30)
            response.raise_for_status()
            for airing in response.json():
                program = airing.get("program") or {}
                title = clean(program.get("eventTitle") or program.get("title"))
                if not title: continue
                start = datetime.fromisoformat(airing["startTime"].replace("Z", "+00:00"))
                stop = datetime.fromisoformat(airing["endTime"].replace("Z", "+00:00"))
                if stop > start:
                    shows.append((start, stop, title, "FOX One oficial"))
        if not shows:
            raise ValueError("la parrilla oficial llegó vacía")
        return {name: shows}
    except Exception as e:
        print(f"FOX One México omitido sin inventar datos: {e}", file=sys.stderr)
        return {}

def scrape_dazn_1_italia():
    """Extrae la parrilla publicada de DAZN 1 Italia para hoy y seis días más."""
    name = "DAZN 1 Italia"
    tz = ZoneInfo("Europe/Rome")
    today = datetime.now(tz).date()
    shows = []
    try:
        for day_offset in range(7):
            guide_day = today + timedelta(days=day_offset)
            soup = BeautifulSoup(get(f"{DAZN_1_ITALIA}/{guide_day.isoformat()}"), "html.parser")
            items = soup.select("article.channel-day-item")
            for index, item in enumerate(items):
                start_node = item.select_one(".channel-day-start")
                stop_node = item.select_one(".channel-day-end")
                title_node = item.select_one(".channel-day-heading h2")
                if not start_node or not stop_node or not title_node:
                    continue
                title = clean(title_node.get_text(" "))
                if not title:
                    continue
                start = parse_clock(start_node.get_text(), guide_day, tz)
                stop = parse_clock(stop_node.get_text(), guide_day, tz)
                # El primer bloque puede ser la continuación de la noche
                # anterior (por ejemplo 20:45-00:30) y aparece antes de las
                # emisiones de las 06:00 del día seleccionado.
                if stop <= start:
                    if index == 0 and len(items) > 1:
                        start -= timedelta(days=1)
                    else:
                        stop += timedelta(days=1)
                shows.append((start, stop, title, "tv-programmi.it"))
        if not shows:
            raise ValueError("la parrilla llegó vacía")
        return {name: shows}
    except Exception as e:
        print(f"DAZN 1 Italia omitido sin inventar datos: {e}", file=sys.stderr)
        return {}

def scrape_dazn_2_italia():
    """Crea Zona DAZN 2 (Sky 215) con su agenda lineal confirmada."""
    name = "DAZN 2 Italia"
    rome_tz = ZoneInfo("Europe/Rome")
    miami_tz = ZoneInfo("America/New_York")
    today = datetime.now(rome_tz).date()
    window_start = datetime.combine(today, datetime.min.time(), tzinfo=rome_tz)
    window_stop = window_start + timedelta(days=7)
    shows = []
    seen = set()

    for suffix in ("", "/domani", "/dopodomani"):
        try:
            page = get(DAZN_2_ITALIA + suffix)
        except Exception as e:
            print(f"DAZN 2 Italia {suffix or '/oggi'} no disponible: {e}", file=sys.stderr)
            continue
        pattern = re.compile(
            r'\\"canale\\":\\{[^{}]*?\\"number\\":\\"215\\"[^{}]*?\\},'
            r'\\"prog\\":\\{.*?\\"title\\":\\"(.*?)\\"'
            r'.*?\\"inizio\\":\\"([^\\"]+)\\"'
            r'.*?\\"fine\\":\\"([^\\"]+)\\"',
            re.S,
        )
        for raw_title, raw_start, raw_stop in pattern.findall(page):
            title = clean(raw_title.replace(r'\\"', '"').replace(r'\\n', ' '))
            try:
                start = datetime.fromisoformat(raw_start.replace("Z", "+00:00"))
                stop = datetime.fromisoformat(raw_stop.replace("Z", "+00:00"))
            except ValueError:
                continue
            key = (start, stop, title.casefold())
            is_placeholder = re.search(
                r"^(?:nessun evento|programmazione (?:non disponibile|da definire))",
                title,
                re.I,
            )
            if title and not is_placeholder and stop > start and key not in seen:
                seen.add(key)
                shows.append((start, stop, title, "GuidaTV Italia"))

    confirmed = [
        (
            datetime(2026, 9, 19, 15, 0, tzinfo=rome_tz),
            datetime(2026, 9, 19, 17, 30, tzinfo=rome_tz),
            "Udinese vs. Cagliari",
        ),
        (
            datetime(2026, 9, 20, 15, 0, tzinfo=rome_tz),
            datetime(2026, 9, 20, 17, 30, tzinfo=rome_tz),
            "Parma vs. Genoa",
        ),
    ]
    for start, stop, title in confirmed:
        if stop <= window_start or start >= window_stop:
            continue
        if not any(existing[0] < stop and existing[1] > start for existing in shows):
            shows.append((start, stop, title, "Agenda DAZN 2 Italia confirmada"))

    scheduled = sorted(
        (show for show in shows if show[1] > window_start and show[0] < window_stop),
        key=lambda item: item[0],
    )
    filled = []
    cursor = window_start
    for start, stop, title, source in scheduled:
        if start > cursor:
            next_miami = start.astimezone(miami_tz)
            next_label = next_miami.strftime("%m/%d %I:%M %p").replace(" 0", " ")
            filled.append((
                cursor, start,
                f"No event • Next: {next_label} Miami — {title}",
                "DAZN 2 Italia off-air interval",
            ))
        filled.append((start, stop, title, source))
        cursor = max(cursor, stop)
    if cursor < window_stop:
        filled.append((
            cursor, window_stop,
            "No event • Next event not announced",
            "DAZN 2 Italia off-air interval",
        ))
    return {name: filled}

def scrape_sky_sport_italia():
    """Extrae Sky Sport 251–259 usando los horarios publicados por la guía italiana.

    Estas señales son canales de evento: cuando Sky no programa una emisión,
    el canal se conserva en XMLTV sin inventar bloques ni restaurar eventos
    antiguos. Las horas ISO de la fuente vienen en UTC y XMLTV preserva ese
    instante; los reproductores las convierten a Europe/Rome automáticamente.
    """
    names = {str(number): f"Sky Sport {number} Italia" for number in range(251, 260)}
    result = {name: [] for name in names.values()}
    seen = set()
    # La web ofrece hoy, mañana y pasado mañana. Cada página también incrusta
    # datos de otras señales; filtramos estrictamente los números 251–259.
    for suffix in ("", "/domani", "/dopodomani"):
        try:
            page = get(SKY_SPORT_ITALIA + suffix)
        except Exception as e:
            print(f"Sky Sport Italia {suffix or '/oggi'} omitido: {e}", file=sys.stderr)
            continue
        # Next.js serializa el catálogo dentro de self.__next_f con comillas
        # escapadas. Acotamos cada coincidencia al objeto de un solo programa.
        pattern = re.compile(
            r'\\"number\\":\\"(25[1-9])\\".*?\\"prog\\":\{'
            r'.*?\\"title\\":\\"(.*?)\\"'
            r'.*?\\"inizio\\":\\"([^\\"]+)\\"'
            r'.*?\\"fine\\":\\"([^\\"]+)\\"',
            re.S,
        )
        for channel, raw_title, raw_start, raw_stop in pattern.findall(page):
            title = clean(raw_title.replace(r'\\"', '"').replace(r'\\n', ' '))
            if not title or title.casefold().startswith("programmazione "):
                continue
            try:
                start = datetime.fromisoformat(raw_start.replace("Z", "+00:00"))
                stop = datetime.fromisoformat(raw_stop.replace("Z", "+00:00"))
            except ValueError:
                continue
            key = (channel, start, stop, title.casefold())
            if stop <= start or key in seen:
                continue
            seen.add(key)
            result[names[channel]].append((start, stop, title, "GuidaTV Italia / dati Sky"))

    tz = ZoneInfo("Europe/Rome")
    miami_tz = ZoneInfo("America/New_York")
    today = datetime.now(tz).date()
    window_start = datetime.combine(today, datetime.min.time(), tzinfo=tz)
    window_stop = window_start + timedelta(days=3)
    for name, shows in result.items():
        scheduled = sorted(shows, key=lambda item: item[0])
        filled = []
        cursor = window_start
        for show in scheduled:
            start, stop, title, source = show
            miami_start = start.astimezone(miami_tz)
            if start > cursor:
                next_label = miami_start.strftime("%d/%m %I:%M %p").replace(" 0", " ")
                filled.append((
                    cursor, start,
                    f"Nessuna trasmissione • Prossimo evento: {next_label} Miami — {title}",
                    "Intervallo esplicito Sky Sport Italia",
                ))
            filled.append(show)
            cursor = max(cursor, stop)
        if cursor < window_stop:
            filled.append((
                cursor, window_stop,
                "Nessuna trasmissione • Prossimo evento non ancora annunciato",
                "Intervallo esplicito Sky Sport Italia",
            ))
        result[name] = filled
    return result

def scrape_prime_ucl():
    """Publica por separado las selecciones británica/irlandesa e italiana.

    Cada territorio tiene diez IDs espejo estables para facilitar la asociación
    con los nombres cambiantes del proveedor. Alemania no se publica aquí.
    """
    # Todos los kickoffs conocidos equivalen a las 3:00 PM ET. Se usa
    # America/New_York para que el cambio estacional quede calculado bien.
    et_tz = ZoneInfo("America/New_York")
    events = {
        "uk": [
            (2026, 9, 8, "FC Porto vs. Manchester City"),
            (2026, 10, 13, "Atlético Madrid vs. Manchester United"),
            (2026, 10, 20, "Liverpool vs. Villarreal"),
            (2026, 11, 3, "Manchester United vs. Roma"),
            (2026, 11, 24, "Arsenal vs. Borussia Dortmund"),
        ],
        "it": [
            (2026, 9, 9, "Napoli vs. Arsenal"),
            (2026, 10, 14, "Roma vs. Real Madrid"),
            (2026, 10, 21, "Inter vs. Shakhtar Donetsk"),
            (2026, 11, 4, "Porto vs. Napoli"),
            (2026, 11, 25, "PSG vs. Roma"),
            (2026, 12, 9, "Borussia Dortmund vs. Inter"),
            (2027, 1, 20, "Como vs. PSG"),
        ],
    }

    month_it = ("gen", "feb", "mar", "apr", "mag", "giu",
                "lug", "ago", "set", "ott", "nov", "dic")

    def build_territory(territory):
        scheduled = []
        for year, month, day, game in events[territory]:
            start = datetime(year, month, day, 15, 0, tzinfo=et_tz)
            stop = start + timedelta(hours=2, minutes=45)
            prefix = "UK/IE" if territory == "uk" else "IT"
            title = f"{prefix} • LIVE: {game} • 3:00 PM ET"
            scheduled.append((start, stop, title, "Agenda territorial Prime Video"))

        def next_territory(after):
            for start, _stop, title, _source in scheduled:
                game = title.split("LIVE: ", 1)[1].rsplit(" • ", 1)[0]
                if start >= after:
                    if territory == "uk":
                        date_label = start.strftime("%-d %b")
                        return f"UK/IE: No live match • Next: {game} • {date_label}, 3:00 PM ET"
                    date_label = f"{start.day} {month_it[start.month - 1]}"
                    return f"IT: Nessuna partita in diretta • Prossima: {game} • {date_label}, 3:00 PM ET"
            return ("UK/IE: No live match • Next match not announced" if territory == "uk"
                    else "IT: Nessuna partita in diretta • Prossima partita non ancora annunciata")

        shows = []
        cursor = datetime.combine(datetime.now(et_tz).date(), datetime.min.time(), tzinfo=et_tz)
        for show in scheduled:
            start, stop, _title, _source = show
            if start > cursor:
                shows.append((cursor, start, next_territory(cursor), "Agenda territorial Prime Video"))
            shows.append(show)
            cursor = max(cursor, stop)
        return shows
    uk_shows = build_territory("uk")
    it_shows = build_territory("it")
    return {
        **{channel: list(uk_shows) for channel in PRIME_UCL_UK_CHANNELS},
        **{channel: list(it_shows) for channel in PRIME_UCL_IT_CHANNELS},
    }

def scrape_tyc_sports_argentina():
    """Obtiene la parrilla argentina de TyC Sports directamente de mi.tv."""
    name = "TyC Sports Argentina"
    tz = ZoneInfo("America/Argentina/Buenos_Aires")
    today = datetime.now(tz).date()
    shows = []
    try:
        for day_offset in range(5):
            guide_day = today + timedelta(days=day_offset)
            url = f"{TYC_SPORTS_AR}/{guide_day.isoformat()}/-180"
            soup = BeautifulSoup(get(url), "html.parser")
            day_shows = []
            for item in soup.select("ul.broadcasts li"):
                time_node = item.select_one("span.time")
                title_node = item.select_one("h2")
                if not time_node or not title_node:
                    continue
                title = clean(title_node.get_text(" "))
                subtitle_node = item.select_one("span.sub-title")
                subtitle = clean(subtitle_node.get_text(" ")) if subtitle_node else ""
                if subtitle and subtitle.casefold() != title.casefold():
                    title = f"{subtitle}: {title}"
                try:
                    start = parse_clock(time_node.get_text(), guide_day, tz)
                except ValueError:
                    continue
                day_shows.append([start, None, title, "mi.tv Argentina"])
            day_shows.sort(key=lambda item: item[0])
            for index, show in enumerate(day_shows):
                if index + 1 < len(day_shows):
                    show[1] = day_shows[index + 1][0]
                else:
                    show[1] = datetime.combine(
                        guide_day + timedelta(days=1), datetime.min.time(), tzinfo=tz
                    )
                if show[1] > show[0]:
                    shows.append(tuple(show))
        if not shows:
            raise ValueError("la parrilla llegó vacía")
        return {name: shows}
    except Exception as e:
        print(f"TyC Sports Argentina omitido sin inventar datos: {e}", file=sys.stderr)
        return {}


def scrape_espn_premium_argentina():
    """Parrilla continua enriquecida con los partidos confirmados y sus equipos."""
    name = "ESPN Premium Argentina"
    tz = ZoneInfo("America/Argentina/Buenos_Aires")
    today = datetime.now(tz).date()
    try:
        starts = []
        try:
            soup = BeautifulSoup(get(ESPN_PREMIUM_AR), "html.parser")
            # Los enlaces codifican día, hora y minuto: /280910/... = día 28, 09:10.
            for a in soup.select('a[href*="/es/ar/c/espn-premium/"]'):
                match = re.search(r"/espn-premium/(\d{2})(\d{2})(\d{2})/", a.get("href", ""))
                if not match:
                    continue
                day_num, hour, minute = map(int, match.groups())
                day = next((today + timedelta(days=delta) for delta in range(-2, 4)
                            if (today + timedelta(days=delta)).day == day_num), None)
                if day is None:
                    continue
                title = clean((a.get("title") or a.get_text(" "))[5:])
                if title:
                    starts.append((datetime.combine(day, datetime.min.time(), tzinfo=tz).replace(
                        hour=hour, minute=minute), title))
        except Exception as e:
            # Esta fuente a veces bloquea las IP de GitHub. La agenda exacta
            # de partidos que se procesa debajo sigue siendo suficiente para
            # publicar la señal sin inventar ni perder los eventos en vivo.
            print(f"Parrilla genérica ESPN Premium no disponible: {e}", file=sys.stderr)
        starts = sorted(set(starts), key=lambda item: item[0])
        shows = []
        for index, (start, title) in enumerate(starts):
            stop = starts[index + 1][0] if index + 1 < len(starts) else start + timedelta(hours=2)
            if stop > start:
                shows.append([start, stop, title, "AmericaTVGuide"])

        # La agenda de fútbol proporciona equipo local, visitante, fecha y hora.
        games_soup = BeautifulSoup(get(ESPN_PREMIUM_GAMES), "html.parser")
        month_names = {
            "enero": 1, "febrero": 2, "marzo": 3, "abril": 4,
            "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
            "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
        }
        games = []
        for event in games_soup.select('div[itemtype="https://schema.org/Event"]'):
            title_node = event.select_one('meta[itemprop="name"]')
            desc_node = event.select_one('meta[itemprop="description"]')
            duration_node = event.select_one('meta[itemprop="duration"]')
            if not title_node or not desc_node:
                continue
            game_title = clean(title_node.get("content", "")).replace(" - ", " vs. ")
            description = desc_node.get("content", "")
            match = re.search(
                r",\s*(\d{1,2}) de ([a-záéíóú]+) de (\d{4}) a las (\d{2}):(\d{2})",
                description, re.I,
            )
            if not game_title or re.search(r"\b(?:TBD|por confirmar)\b", game_title, re.I) or not match:
                continue
            day_num, month_text, year, hour, minute = match.groups()
            month = month_names.get(month_text.casefold())
            if not month:
                continue
            start = datetime(int(year), month, int(day_num), int(hour), int(minute), tzinfo=tz)
            duration_text = duration_node.get("content", "") if duration_node else ""
            duration_match = re.fullmatch(r"T(?:(\d+)H)?(?:(\d+)M)?", duration_text)
            duration = timedelta(hours=int(duration_match.group(1) or 0),
                                 minutes=int(duration_match.group(2) or 0)) if duration_match else timedelta(hours=2)
            games.append((start, start + max(duration, timedelta(minutes=90)), game_title))

        for game_start, game_stop, game_title in games:
            covering = next((show for show in shows if show[0] <= game_start < show[1]), None)
            if covering:
                covering[2] = game_title
                covering[3] = "Agenda ESPN Premium Argentina"
            else:
                shows.append([game_start, game_stop, game_title, "Agenda ESPN Premium Argentina"])
        if not starts:
            # Si la parrilla genérica bloquea a GitHub, cubrimos siete días
            # con un rótulo honesto. No afirmamos que el canal esté apagado:
            # únicamente que la agenda no registra un partido en directo.
            window_start = datetime.combine(today, datetime.min.time(), tzinfo=tz)
            window_stop = window_start + timedelta(days=7)
            scheduled = sorted(
                (show for show in shows if show[1] > window_start and show[0] < window_stop),
                key=lambda item: item[0],
            )
            fillers = []
            cursor = window_start
            for show in scheduled:
                if show[0] > cursor:
                    next_miami = show[0].astimezone(ZoneInfo("America/New_York"))
                    next_time = next_miami.strftime("%I:%M %p").lstrip("0")
                    next_title = (
                        f"Sin partido en vivo • Próximo: {next_miami.strftime('%d/%m')} "
                        f"{next_time} ET — {show[2]}"
                    )
                    fillers.append([cursor, show[0], next_title, "Agenda ESPN Premium Argentina"])
                cursor = max(cursor, show[1])
            if cursor < window_stop:
                fillers.append([cursor, window_stop, "ESPN Premium Argentina — Sin partidos en vivo", "Agenda ESPN Premium Argentina"])
            shows.extend(fillers)
        if not shows:
            raise ValueError("la parrilla llegó vacía")
        return {name: [tuple(show) for show in sorted(shows, key=lambda item: item[0])]}
    except Exception as e:
        print(f"ESPN Premium Argentina omitido sin inventar datos: {e}", file=sys.stderr)
        return {}

def load_manual_channels(path=MANUAL_CHANNELS):
    """Carga emisiones recibidas por captura y mantiene visibles sus canales."""
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        result = {}
        for name, items in payload.get("channels", {}).items():
            shows = []
            for item in items:
                title = clean(item.get("title"))
                if not title:
                    continue
                try:
                    if not isinstance(item.get("start"), str) or not isinstance(item.get("stop"), str):
                        raise ValueError("inicio o fin ausente/no válido")
                    start = datetime.fromisoformat(item["start"].replace("Z", "+00:00"))
                    stop = datetime.fromisoformat(item["stop"].replace("Z", "+00:00"))
                    if start.tzinfo is None or stop.tzinfo is None or stop <= start:
                        raise ValueError("intervalo inválido")
                except (KeyError, TypeError, ValueError) as exc:
                    print(f"Captura omitida en {name}: {title}: {exc}", file=sys.stderr)
                    continue
                shows.append((start, stop, title, "Captura manual verificada"))
            shows.sort(key=lambda item: item[0])
            # No inventar una parrilla 'sin eventos' a partir de capturas
            # ausentes o antiguas. manual_overlay conserva inicios verificados
            # sin hora final, sin inferir su duración.
            result[name] = shows
        return result
    except Exception as e:
        print(f"Programación manual omitida: {e}", file=sys.stderr)
        return {}

def fmt(dt): return dt.strftime("%Y%m%d%H%M%S %z")


def format_guide_slot(name, start, stop):
    # GatoTV puede servir ESPN Sur en distintos husos. Emitir ET explícito
    # evita depender del desfase de la fuente, sin alterar el instante.
    if name == "ESPN Sur":
        et = ZoneInfo("America/New_York")
        start, stop = start.astimezone(et), stop.astimezone(et)
    return fmt(start), fmt(stop)

def parse_xmltv_datetime(value):
    return datetime.strptime(value, "%Y%m%d%H%M%S %z")

def load_previous_guide(path="epg.xml"):
    """Recupera programas aún vigentes del último XML publicado.

    Solo se usa para señales que desaparecieron de la extracción actual. Los
    cuatro grupos críticos se validan antes, de modo que una caída importante
    detiene la publicación y conserva íntegramente el XML anterior.
    """
    previous = {}
    xml_path = Path(path)
    if not xml_path.exists():
        return previous
    try:
        root = ET.parse(xml_path).getroot()
        names = {}
        for channel in root.findall("channel"):
            cid = channel.get("id", "")
            display = channel.findtext("display-name")
            if cid.endswith(".latam") and display:
                names[cid] = display
        now = datetime.now(timezone.utc)
        for programme in root.findall("programme"):
            name = names.get(programme.get("channel", ""))
            title = clean(programme.findtext("title"))
            if not name or not title:
                continue
            start_raw = programme.get("start", "")
            stop_raw = programme.get("stop", "")
            if not start_raw or not stop_raw:
                continue
            try:
                start = parse_xmltv_datetime(start_raw)
                stop = parse_xmltv_datetime(stop_raw)
            except (TypeError, ValueError):
                continue
            if stop > now and stop > start:
                previous.setdefault(name, []).append(
                    (start, stop, title, "Última guía válida")
                )
    except Exception as e:
        print(f"No se pudo recuperar la guía anterior: {e}", file=sys.stderr)
        return {}
    return previous

def validate_fresh_guide(channels):
    """Impide publicar una extracción incompleta o degradada."""
    programme_count = sum(len(shows) for shows in channels.values())
    errors = []
    if len(channels) < 80:
        errors.append(f"solo {len(channels)} canales frescos (mínimo 80)")
    if programme_count < 1500:
        errors.append(f"solo {programme_count} programas frescos (mínimo 1500)")

    critical = {
        "DSPORTS": lambda name: name == "DSPORTS",
        "ESPN Argentina/Sur": lambda name: name == "ESPN Sur",
        "DAZN": lambda name: name.startswith("DAZN ") or name == "DAZN (España)",
        "M+ LALIGA": lambda name: name == "M+ LALIGA (España)",
    }
    for label, predicate in critical.items():
        matches = [name for name, shows in channels.items() if predicate(name) and shows]
        if not matches:
            errors.append(f"faltó el grupo crítico {label}")

    # ESPN Sur y ESPN 2 Sur son señales continuas. Un hueco interno superior
    # a 30 minutos suele indicar que cambió el HTML de GatoTV.
    for name in ("ESPN Sur", "ESPN 2 Sur"):
        shows = sorted(channels.get(name, []), key=lambda item: item[0])
        coverage_end = None
        largest_gap = timedelta(0)
        for start, stop, _title, _source in shows:
            if coverage_end is not None and start > coverage_end:
                largest_gap = max(largest_gap, start - coverage_end)
            coverage_end = max(coverage_end, stop) if coverage_end else stop
        if shows and largest_gap > timedelta(minutes=30):
            errors.append(f"{name} tiene un hueco de {largest_gap}")

    if errors:
        raise SystemExit("Control de calidad rechazó la actualización: " + "; ".join(errors))
    print(f"Control de calidad aprobado: {len(channels)} canales y {programme_count} programas frescos")

def main():
    channels = {}
    try:
        discovered = discover_gato_channels()
    except Exception as e:
        print(f"GatoTV falló: {e}", file=sys.stderr); discovered = []
    for i, (url, name) in enumerate(discovered, 1):
        try:
            shows = scrape_gato_channel(url, name)
            if shows: channels[name] = shows
        except Exception as e:
            print(f"{name} omitido: {e}", file=sys.stderr)
        time.sleep(0.12)
    for name, shows in scrape_dsports().items():
        channels[name] = shows
    for name, shows in scrape_movistar_sports().items():
        channels[name] = shows
    for name, shows in scrape_telemundo_sports().items():
        channels[name] = shows
    venezuela = scrape_venezuela_epg()
    televen = venezuela.get("Televen (Venezuela)", [])
    if (len(televen) < 8 or
            max((show[1] for show in televen), default=datetime.min.replace(tzinfo=timezone.utc))
            < datetime.now(timezone.utc) + timedelta(hours=6)):
        # Independent, dated guide for the same Venezuelan feed. Never use
        # stale official data to overwrite a verified current alternative.
        from televen_fallback import fetch as scrape_televen
        venezuela.update(scrape_televen())
    for name, shows in venezuela.items():
        channels[name] = shows
    for name, shows in scrape_fox_one_mexico().items():
        channels[name] = shows
    for name, shows in scrape_dazn_1_italia().items():
        channels[name] = shows
    for name, shows in scrape_dazn_2_italia().items():
        channels[name] = shows
    for name, shows in scrape_sky_sport_italia().items():
        channels[name] = shows
    for name, shows in scrape_prime_ucl().items():
        channels[name] = shows
    for name, shows in scrape_tyc_sports_argentina().items():
        channels[name] = shows
    for name, shows in load_manual_channels().items():
        channels[name] = shows
    for name, shows in scrape_espn_premium_argentina().items():
        channels[name] = shows

    validate_fresh_guide(channels)

    previous = load_previous_guide()
    restored = 0
    for name, shows in previous.items():
        # Retirados al separar las agendas de Prime UK/IE e Italia. No deben
        # reaparecer desde el XML anterior porque incluían también Alemania.
        if name.startswith("UCL on Prime Video "):
            continue
        if name not in channels and shows:
            channels[name] = shows
            restored += 1
            print(f"Restaurado desde la última guía válida: {name}", file=sys.stderr)
    print(f"Canales restaurados desde el XML anterior: {restored}")

    tv = ET.Element("tv", {"generator-info-name":"latam-sports-epg", "generator-info-url":"https://github.com/siulemorales-arch/latam-sports-epg"})
    ids = {}
    for name in sorted(channels, key=str.casefold):
        cid = slug(name); ids[name] = cid
        ch = ET.SubElement(tv, "channel", {"id":cid})
        ET.SubElement(ch, "display-name", {"lang":"es"}).text = name
        for alias in DISPLAY_ALIASES.get(name, []):
            ET.SubElement(ch, "display-name", {"lang":"es"}).text = alias
        for alias in spanish_provider_aliases(name):
            ET.SubElement(ch, "display-name", {"lang":"es"}).text = alias
        for provider_id in PROVIDER_CHANNEL_IDS.get(name, []):
            provider_ch = ET.SubElement(tv, "channel", {"id":provider_id})
            ET.SubElement(provider_ch, "display-name", {"lang":"es"}).text = provider_id
    seen = set()
    for name in sorted(channels, key=str.casefold):
        for start, stop, title, source in sorted(channels[name], key=lambda x:x[0]):
            start_xml, stop_xml = format_guide_slot(name, start, stop)
            for target_id in [ids[name], *PROVIDER_CHANNEL_IDS.get(name, [])]:
                key = (target_id, start_xml, stop_xml, title.casefold())
                if key in seen: continue
                seen.add(key)
                pr = ET.SubElement(tv, "programme", {"start":start_xml, "stop":stop_xml, "channel":target_id})
                ET.SubElement(pr, "title", {"lang":"es"}).text = title
                ET.SubElement(pr, "category", {"lang":"es"}).text = "Deportes"
    ET.indent(tv, space="  ")
    output = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(tv, encoding="utf-8")
    Path("epg.xml.tmp").write_bytes(output)
    Path("epg.xml.tmp").replace("epg.xml")
    print(f"Generados {len(channels)} canales y {len(seen)} programas")
    if not channels or not seen: raise SystemExit("No se obtuvo programación real; no se publicará un XML vacío")

if __name__ == "__main__": main()
