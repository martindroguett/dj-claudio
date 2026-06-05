"""DJ Claudio — generador de playlist contextual.

Detecta ubicación (IP), clima, hora y tags Last.fm del usuario; elige un mood;
arma una playlist coherente de ~30 tracks mezclando biblioteca propia +
descubrimientos vía Last.fm. Reemplaza el contenido de la playlist persistente
«DJ Claudio» (creada manualmente — Spotify Development Mode no permite crear).
"""
from __future__ import annotations

import os
import random
from collections import defaultdict
from datetime import date
from pathlib import Path

import pylast
import spotipy
from dotenv import load_dotenv
from spotipy.oauth2 import SpotifyOAuth

from mood import (
    Context,
    Mood,
    TagCache,
    get_context,
    matches_mood,
    pick_mood,
    user_top_tags,
)
import learning

PROJECT_DIR = Path(__file__).parent
load_dotenv(PROJECT_DIR / ".env")

SCOPES = " ".join([
    "user-library-read",
    "user-top-read",
    "user-read-recently-played",
    "playlist-modify-private",
    "playlist-modify-public",
    "playlist-read-private",
])

TARGET_TOTAL = 30
TARGET_DISCOVERY = 15
TARGET_LIBRARY = TARGET_TOTAL - TARGET_DISCOVERY
TOP_PER_TAG = 40  # tracks por tag al consultar Last.fm
LIBRARY_MAX_LOOKUPS = 400
PLAYLIST_NAME = "DJ Claudio"


def get_spotify() -> spotipy.Spotify:
    auth = SpotifyOAuth(
        client_id=os.environ["SPOTIFY_CLIENT_ID"],
        client_secret=os.environ["SPOTIFY_CLIENT_SECRET"],
        redirect_uri=os.environ["SPOTIFY_REDIRECT_URI"],
        scope=SCOPES,
        cache_path=str(PROJECT_DIR / ".spotify_cache"),
        open_browser=True,
    )
    return spotipy.Spotify(auth_manager=auth)


def get_lastfm() -> pylast.LastFMNetwork:
    return pylast.LastFMNetwork(
        api_key=os.environ["LASTFM_API_KEY"],
        api_secret=os.environ.get("LASTFM_API_SECRET") or None,
    )


def all_saved_tracks(sp: spotipy.Spotify) -> list[dict]:
    items: list[dict] = []
    results = sp.current_user_saved_tracks(limit=50)
    while results:
        items.extend(results["items"])
        results = sp.next(results) if results.get("next") else None
    return items


def recently_played_ids(sp: spotipy.Spotify, limit: int = 50) -> set[str]:
    data = sp.current_user_recently_played(limit=limit)
    return {item["track"]["id"] for item in data["items"] if item["track"].get("id")}


def discover_via_mood_tags(
    lastfm: pylast.LastFMNetwork,
    sp: spotipy.Spotify,
    owned_ids: set[str],
    mood: Mood,
    target: int,
    avoid_artists: set[str],
    no_repeat_ids: set[str],
) -> list[dict]:
    """Descubre tracks pidiendo top tracks de cada tag del mood directamente a Last.fm."""
    candidates: list[dict] = []
    seen_keys: set[str] = set()
    for tag_name in mood.tags:
        try:
            top = lastfm.get_tag(tag_name).get_top_tracks(limit=TOP_PER_TAG)
        except pylast.WSError as exc:
            print(f"  · Last.fm sin tracks para tag «{tag_name}» — {exc}")
            continue
        for entry in top:
            artist = entry.item.artist.get_name()
            title = entry.item.title
            key = f"{artist.lower()}|||{title.lower()}"
            if key in seen_keys:
                continue
            if artist.lower() in avoid_artists:
                continue
            seen_keys.add(key)
            candidates.append({"artist": artist, "title": title, "tag": tag_name})

    random.shuffle(candidates)

    resolved: list[dict] = []
    seen_artists: dict[str, int] = defaultdict(int)
    for cand in candidates:
        if len(resolved) >= target:
            break
        if seen_artists[cand["artist"].lower()] >= 2:
            continue
        query = f"artist:\"{cand['artist']}\" track:\"{cand['title']}\""
        try:
            result = sp.search(q=query, type="track", limit=1)
        except spotipy.SpotifyException:
            continue
        tracks = result.get("tracks", {}).get("items", [])
        if not tracks:
            continue
        track = tracks[0]
        if track["id"] in owned_ids:
            continue
        if track["id"] in no_repeat_ids:
            continue
        resolved.append(track)
        seen_artists[cand["artist"].lower()] += 1

    return resolved


def pick_library_tracks(
    lastfm: pylast.LastFMNetwork,
    saved: list[dict],
    exclude_ids: set[str],
    mood: Mood,
    tag_cache: TagCache,
    target: int,
    avoid_artists: set[str],
) -> list[dict]:
    pool = [
        item["track"]
        for item in saved
        if item["track"].get("id")
        and item["track"]["id"] not in exclude_ids
        and item["track"]["artists"][0]["name"].lower() not in avoid_artists
    ]
    random.shuffle(pool)

    on_mood: list[dict] = []
    off_mood: list[dict] = []
    seen_artists: dict[str, int] = defaultdict(int)
    lookups = 0

    for track in pool:
        artist_key = track["artists"][0]["name"].lower()
        if seen_artists[artist_key] >= 2:
            continue
        if len(on_mood) >= target:
            break
        if lookups >= LIBRARY_MAX_LOOKUPS:
            if len(off_mood) < target:
                off_mood.append(track)
            continue
        artist_tags = tag_cache.tags_for_artist(lastfm, track["artists"][0]["name"])
        lookups += 1
        if matches_mood(artist_tags, mood.tags):
            on_mood.append(track)
            seen_artists[artist_key] += 1
        elif len(off_mood) < target:
            off_mood.append(track)

    if len(on_mood) < target:
        deficit = target - len(on_mood)
        on_mood.extend(off_mood[:deficit])
        if deficit:
            print(f"  ⚠️  Sólo {len(on_mood) - deficit} on-mood en biblioteca; relleno {deficit}.")
    return on_mood[:target]


def interleave(library: list[dict], discovery: list[dict]) -> list[dict]:
    out: list[dict] = []
    i = j = 0
    while i < len(library) or j < len(discovery):
        if i < len(library):
            out.append(library[i]); i += 1
        if j < len(discovery):
            out.append(discovery[j]); j += 1
    return out


def find_owned_playlist(sp: spotipy.Spotify, user_id: str, name: str) -> dict | None:
    offset = 0
    while True:
        page = sp.current_user_playlists(limit=50, offset=offset)
        for pl in page["items"]:
            if pl["name"] == name and pl["owner"]["id"] == user_id:
                return pl
        if not page["next"]:
            return None
        offset += 50


def main() -> None:
    print("\n=== DJ Claudio · generador contextual ===\n")
    sp = get_spotify()
    lastfm = get_lastfm()
    tag_cache = TagCache()

    me = sp.current_user()
    user_id = me["id"]
    print(f"✓ Spotify autenticado: {me['display_name']}")

    history_db = learning.open_db()
    dj_playlist = find_owned_playlist(sp, user_id, PLAYLIST_NAME)
    dj_uri = dj_playlist["uri"] if dj_playlist else None
    print("→ Ingiriendo escuchas recientes…")
    new_events = learning.ingest_recently_played(history_db, sp, dj_uri)
    print(f"  +{new_events} eventos nuevos · {learning.summary_line(history_db)}")

    print("→ Detectando contexto (IP, clima, hora)…")
    try:
        ctx = get_context()
        print(f"  {ctx.summary()}")
    except Exception as exc:
        print(f"  ⚠️  No pude detectar contexto: {exc} — uso default.")
        ctx = Context(
            city="Desconocido", country="Desconocido", lat=-33.45, lon=-70.66,
            hour=15, temp_c=18.0, weather_code=2, weather_desc="parcialmente nublado",
        )

    lastfm_username = os.environ.get("LASTFM_USERNAME", "")
    print("→ Obteniendo tags propios de Last.fm…")
    user_tags = user_top_tags(lastfm, lastfm_username) if lastfm_username else set()
    if user_tags:
        print(f"  tags activos: {', '.join(sorted(user_tags)[:8])}…")
    else:
        print("  (sin tags personales — eligiendo mood solo por contexto)")

    mood = pick_mood(ctx, user_top_tags=user_tags or None)
    print(f"\n🎚  Mood de hoy: «{mood.name}» — {mood.blurb}")
    print(f"   tags objetivo: {', '.join(mood.tags)}")

    print("\n→ Leyendo biblioteca…")
    saved = all_saved_tracks(sp)
    saved_ids = {item["track"]["id"] for item in saved if item["track"].get("id")}
    recent_ids = recently_played_ids(sp)
    print(f"  biblioteca: {len(saved_ids)}  ·  recientes: {len(recent_ids)}")

    avoid_artists_set = learning.artists_to_avoid(history_db)
    avoid_tracks_set = learning.tracks_to_avoid(history_db)
    no_repeat = learning.recently_generated_track_ids(history_db)
    if avoid_artists_set:
        print(f"  evitando {len(avoid_artists_set)} artistas por alto skip rate")
    if avoid_tracks_set:
        print(f"  evitando {len(avoid_tracks_set)} tracks específicos por skip rate")
    if no_repeat:
        print(f"  evitando {len(no_repeat)} tracks generados recientemente")

    print(f"\n→ Descubriendo vía tags del mood ({', '.join(mood.tags)})…")
    discovery = discover_via_mood_tags(
        lastfm, sp, owned_ids=saved_ids, mood=mood, target=TARGET_DISCOVERY,
        avoid_artists=avoid_artists_set,
        no_repeat_ids=no_repeat | avoid_tracks_set,
    )
    print(f"  descubrimientos: {len(discovery)}")

    print("\n→ Sampleando biblioteca (filtrado por mood)…")
    exclude = recent_ids | {t["id"] for t in discovery} | no_repeat | avoid_tracks_set
    library_pick = pick_library_tracks(
        lastfm, saved, exclude_ids=exclude,
        mood=mood, tag_cache=tag_cache, target=TARGET_LIBRARY,
        avoid_artists=avoid_artists_set,
    )
    print(f"  tracks de biblioteca: {len(library_pick)}")

    tag_cache.save()

    final = interleave(library_pick, discovery)
    if not final:
        print("\n⚠️  No se pudo armar la playlist. Sin tracks.")
        return

    print(f"\n→ Tracklist final ({len(final)} canciones):")
    for i, t in enumerate(final, 1):
        artists = ", ".join(a["name"] for a in t["artists"])
        tag = "  📚" if t["id"] in saved_ids else "  ✨"
        print(f"  {i:2d}.{tag} {t['name']} — {artists}")

    today = date.today().isoformat()
    description = (
        f"{today} · {ctx.city} · {ctx.weather_desc} {ctx.temp_c:.0f}°C · "
        f"mood: {mood.name}. Curada por Claudio."
    )
    if not dj_playlist:
        print(
            f"\n⚠️  No encontré una playlist tuya llamada «{PLAYLIST_NAME}».\n"
            f"   Crea manualmente una playlist privada con ese nombre exacto.\n"
        )
        return
    sp.playlist_replace_items(dj_playlist["id"], [t["uri"] for t in final])
    try:
        sp.playlist_change_details(dj_playlist["id"], description=description)
    except spotipy.SpotifyException as exc:
        print(f"  (no se pudo actualizar la descripción: {exc})")
    learning.save_generated(history_db, [t["id"] for t in final], mood.name)
    history_db.close()
    print(f"\n✓ Playlist actualizada con {len(final)} tracks.")
    print(f"  URL: {dj_playlist['external_urls']['spotify']}")


if __name__ == "__main__":
    main()
