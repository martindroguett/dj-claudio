"""Contexto físico (ubicación + clima + hora) e inferencia de mood para DJ Claudio."""
from __future__ import annotations

import json
import os
import random
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pylast
import requests

CACHE_PATH = Path(__file__).parent / ".tags_cache.json"


def normalize_tag(tag: str) -> str:
    return tag.lower().replace("-", "").replace("_", "").replace(" ", "").strip()


@dataclass
class Context:
    city: str
    country: str
    lat: float
    lon: float
    hour: int
    temp_c: float
    weather_code: int
    weather_desc: str

    def summary(self) -> str:
        return (
            f"{self.city}, {self.country} · {self.hour:02d}h · "
            f"{self.weather_desc} · {self.temp_c:.1f}°C"
        )


@dataclass
class Mood:
    name: str
    tags: list[str]
    blurb: str


WEATHER_CODE_MAP = {
    0: "despejado", 1: "mayormente despejado", 2: "parcialmente nublado",
    3: "nublado", 45: "neblina", 48: "neblina con escarcha",
    51: "llovizna débil", 53: "llovizna moderada", 55: "llovizna intensa",
    61: "lluvia débil", 63: "lluvia moderada", 65: "lluvia intensa",
    71: "nieve débil", 73: "nieve moderada", 75: "nieve intensa",
    80: "chubascos débiles", 81: "chubascos moderados", 82: "chubascos intensos",
    95: "tormenta", 96: "tormenta con granizo", 99: "tormenta con granizo intenso",
}

RAINY_CODES = {51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99}
CLEAR_CODES = {0, 1}
CLOUDY_CODES = {2, 3, 45, 48}


def _resolve_location() -> dict[str, Any]:
    """Override por env var DJ_CLAUDIO_LOCATION='Ciudad' (o 'Ciudad, País'); fallback a IP."""
    forced = os.environ.get("DJ_CLAUDIO_LOCATION", "").strip()
    if forced:
        city = forced.split(",")[0].strip()
        resp = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": city, "count": 1, "language": "es", "format": "json"},
            timeout=10,
        ).json()
        results = resp.get("results") or []
        if results:
            r = results[0]
            return {
                "city": r["name"],
                "country_name": r.get("country", ""),
                "latitude": r["latitude"],
                "longitude": r["longitude"],
            }
        print(f"  ⚠️  No pude geocodificar «{forced}» — uso IP.")
    return requests.get("https://ipapi.co/json/", timeout=10).json()


def get_context() -> Context:
    loc = _resolve_location()
    weather = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": loc["latitude"],
            "longitude": loc["longitude"],
            "current": "temperature_2m,weather_code",
            "timezone": "auto",
        },
        timeout=10,
    ).json()
    cur = weather["current"]
    return Context(
        city=loc.get("city", "Desconocido"),
        country=loc.get("country_name", "Desconocido"),
        lat=loc["latitude"],
        lon=loc["longitude"],
        hour=datetime.now().hour,
        temp_c=cur["temperature_2m"],
        weather_code=cur["weather_code"],
        weather_desc=WEATHER_CODE_MAP.get(cur["weather_code"], "desconocido"),
    )


MOODS = [
    Mood("amanecer despejado", ["indie folk", "folk pop", "singer-songwriter", "acoustic"],
         "Empezar el día sin saturar"),
    Mood("amanecer lluvioso", ["ambient", "downtempo", "modern classical", "post-rock"],
         "Mañana de quedarse en casa"),
    Mood("mañana energética", ["indie rock", "garage rock", "post-punk revival", "funk"],
         "Para arrancar el día con pulso"),
    Mood("tarde despejada", ["classic rock", "psychedelic rock", "art rock", "garage rock"],
         "Tarde con energía media"),
    Mood("tarde nublada", ["shoegaze", "dream pop", "post-punk", "slowcore"],
         "Atmósfera densa, sin estridencia"),
    Mood("atardecer", ["neo-soul", "soul", "jazz vocals", "bossa nova"],
         "Bajada lenta hacia la noche"),
    Mood("noche tranquila", ["synthwave", "darkwave", "dream pop", "post-punk"],
         "Para acompañar la noche"),
    Mood("noche cálida latina", ["rock en español", "rock argentino", "rock chileno", "cumbia"],
         "Calor, terraza y rock latino"),
    Mood("madrugada profunda", ["ambient", "trip hop", "lofi hip hop", "chillhop"],
         "Lo más bajo y reflexivo"),
    Mood("lluvia densa", ["jazz", "trip hop", "neoclassical", "post-rock"],
         "Llueve fuerte, baja todo"),
    Mood("calor pleno", ["reggae", "ska", "salsa", "afrobeat"],
         "Hace calor, suelta tensión"),
    Mood("frío", ["indie folk", "americana", "chamber pop", "folk"],
         "Algo abrigador y cercano"),
    Mood("hip-hop instrumental", ["instrumental hip hop", "jazz hop", "lofi hip hop", "trip hop"],
         "Beats de fondo, baja exigencia"),
]


def pick_mood(ctx: Context, user_top_tags: set[str] | None = None) -> Mood:
    is_morning = 6 <= ctx.hour < 12
    is_afternoon = 12 <= ctx.hour < 18
    is_evening = 18 <= ctx.hour < 22
    is_night_late = 22 <= ctx.hour or ctx.hour < 3
    is_dawn = 3 <= ctx.hour < 6
    is_rainy = ctx.weather_code in RAINY_CODES
    is_heavy_rain = ctx.weather_code in {63, 65, 81, 82, 95, 96, 99}
    is_cold = ctx.temp_c < 12
    is_hot = ctx.temp_c > 24
    is_clear = ctx.weather_code in CLEAR_CODES
    is_cloudy = ctx.weather_code in CLOUDY_CODES

    candidates: list[Mood] = []
    if is_morning and is_clear: candidates.append(MOODS[0])
    if is_morning and is_rainy: candidates.append(MOODS[1])
    if is_morning and not is_rainy: candidates.append(MOODS[2])
    if is_afternoon and is_clear: candidates.append(MOODS[3])
    if is_afternoon and is_cloudy: candidates.append(MOODS[4])
    if 17 <= ctx.hour < 20: candidates.append(MOODS[5])
    if is_evening and not is_hot: candidates.append(MOODS[6])
    if is_evening and is_hot: candidates.append(MOODS[7])
    if is_night_late or is_dawn: candidates.append(MOODS[8])
    if is_heavy_rain: candidates.append(MOODS[9])
    if is_hot: candidates.append(MOODS[10])
    if is_cold: candidates.append(MOODS[11])

    if not candidates:
        candidates = [MOODS[3]]

    if user_top_tags:
        scored = [
            (m, sum(1 for t in m.tags if any(t in ut or ut in t for ut in user_top_tags)))
            for m in candidates
        ]
        max_score = max(s for _, s in scored)
        if max_score > 0:
            top = [m for m, s in scored if s == max_score]
            return random.choice(top)

    return random.choice(candidates)


class TagCache:
    def __init__(self) -> None:
        self.data: dict[str, list[str]] = {}
        if CACHE_PATH.exists():
            self.data = json.loads(CACHE_PATH.read_text())
        self.dirty = False

    def save(self) -> None:
        if self.dirty:
            CACHE_PATH.write_text(json.dumps(self.data, ensure_ascii=False, indent=2))
            self.dirty = False

    def tags_for_artist(self, lastfm: pylast.LastFMNetwork, artist: str) -> list[str]:
        key = artist.lower().strip()
        if key in self.data:
            return self.data[key]
        try:
            top = lastfm.get_artist(artist).get_top_tags(limit=10)
            tags = [str(t.item.name).lower() for t in top]
        except pylast.WSError:
            tags = []
        except Exception:
            tags = []
        self.data[key] = tags
        self.dirty = True
        return tags


def matches_mood(artist_tags: list[str], mood_tags: list[str]) -> bool:
    if not artist_tags:
        return False
    norm_artist = {normalize_tag(t) for t in artist_tags}
    norm_mood = {normalize_tag(t) for t in mood_tags}
    return bool(norm_artist & norm_mood)


def user_top_tags(lastfm: pylast.LastFMNetwork, username: str, limit: int = 30) -> set[str]:
    """Top tags del user en Last.fm (necesita scrobbling). Vacío si no scrobblea."""
    try:
        user = lastfm.get_user(username)
        tags = user.get_top_tags(limit=limit)
        return {str(t.item.name).lower() for t in tags}
    except Exception:
        return set()
