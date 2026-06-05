"""Aprendizaje por escuchas — ingesta de recently_played, inferencia skip/complete, stats."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

import spotipy

DB_PATH = Path(__file__).parent / ".history.db"

SKIP_THRESHOLD = 0.5      # listened/duration < 0.5 → skip
COMPLETE_THRESHOLD = 0.8  # listened/duration >= 0.8 → completed
MIN_PLAYS_FOR_ARTIST_PENALTY = 3
ARTIST_SKIP_RATE = 0.6
MIN_PLAYS_FOR_TRACK_PENALTY = 3
TRACK_SKIP_RATE = 0.7
NO_REPEAT_DAYS = 2


SCHEMA = """
CREATE TABLE IF NOT EXISTS play_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id TEXT NOT NULL,
    track_name TEXT,
    artist_name TEXT,
    duration_ms INTEGER,
    listened_ms INTEGER,
    classification TEXT,            -- 'skip' | 'complete' | 'partial' | 'unknown'
    played_at TEXT NOT NULL,
    from_dj_claudio INTEGER DEFAULT 0,
    UNIQUE(track_id, played_at)
);

CREATE INDEX IF NOT EXISTS idx_artist ON play_events(artist_name);

CREATE TABLE IF NOT EXISTS generated_tracks (
    track_id TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    mood TEXT,
    PRIMARY KEY (track_id, generated_at)
);
"""


def open_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    return conn


def _classify(listened_ms: int, duration_ms: int) -> str:
    if duration_ms <= 0:
        return "unknown"
    ratio = listened_ms / duration_ms
    if ratio < SKIP_THRESHOLD:
        return "skip"
    if ratio >= COMPLETE_THRESHOLD:
        return "complete"
    return "partial"


def ingest_recently_played(
    conn: sqlite3.Connection,
    sp: spotipy.Spotify,
    dj_playlist_uri: str | None,
) -> int:
    """Lee últimas 50 reproducciones e inserta nuevas en play_events. Retorna #insertadas."""
    data = sp.current_user_recently_played(limit=50)
    items = data.get("items", [])
    items.sort(key=lambda x: x["played_at"])

    inserted = 0
    for i, item in enumerate(items):
        track = item["track"]
        played_at = item["played_at"]
        duration_ms = track.get("duration_ms") or 0

        if i + 1 < len(items):
            next_at = items[i + 1]["played_at"]
            try:
                delta = (datetime.fromisoformat(next_at.replace("Z", "+00:00"))
                         - datetime.fromisoformat(played_at.replace("Z", "+00:00"))).total_seconds() * 1000
            except ValueError:
                delta = duration_ms
            listened_ms = min(int(delta), duration_ms) if duration_ms else int(delta)
            classification = _classify(listened_ms, duration_ms)
        else:
            listened_ms = 0
            classification = "unknown"

        context = item.get("context") or {}
        from_dj = 1 if (
            dj_playlist_uri
            and context.get("uri") == dj_playlist_uri
        ) else 0

        artist = track["artists"][0]["name"] if track.get("artists") else ""
        try:
            conn.execute(
                "INSERT INTO play_events "
                "(track_id, track_name, artist_name, duration_ms, listened_ms, "
                " classification, played_at, from_dj_claudio) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    track["id"], track["name"], artist,
                    duration_ms, listened_ms, classification,
                    played_at, from_dj,
                ),
            )
            inserted += 1
        except sqlite3.IntegrityError:
            pass
    conn.commit()
    return inserted


def artists_to_avoid(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT LOWER(artist_name), "
        "       SUM(CASE WHEN classification = 'skip' THEN 1 ELSE 0 END) AS skips, "
        "       SUM(CASE WHEN classification IN ('skip','complete','partial') THEN 1 ELSE 0 END) AS total "
        "FROM play_events "
        "WHERE artist_name IS NOT NULL AND artist_name != '' "
        "GROUP BY LOWER(artist_name)"
    ).fetchall()
    out: set[str] = set()
    for artist, skips, total in rows:
        if total >= MIN_PLAYS_FOR_ARTIST_PENALTY and skips / total >= ARTIST_SKIP_RATE:
            out.add(artist)
    return out


def tracks_to_avoid(conn: sqlite3.Connection) -> set[str]:
    """Tracks específicos con suficientes plays y alto skip rate. Más fino que por artista."""
    rows = conn.execute(
        "SELECT track_id, "
        "       SUM(CASE WHEN classification = 'skip' THEN 1 ELSE 0 END) AS skips, "
        "       SUM(CASE WHEN classification IN ('skip','complete','partial') THEN 1 ELSE 0 END) AS total "
        "FROM play_events "
        "WHERE track_id IS NOT NULL AND track_id != '' "
        "GROUP BY track_id"
    ).fetchall()
    out: set[str] = set()
    for track_id, skips, total in rows:
        if total >= MIN_PLAYS_FOR_TRACK_PENALTY and skips / total >= TRACK_SKIP_RATE:
            out.add(track_id)
    return out


def recently_generated_track_ids(conn: sqlite3.Connection, days: int = NO_REPEAT_DAYS) -> set[str]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = conn.execute(
        "SELECT DISTINCT track_id FROM generated_tracks WHERE generated_at >= ?",
        (cutoff,),
    ).fetchall()
    return {r[0] for r in rows}


def save_generated(conn: sqlite3.Connection, track_ids: Iterable[str], mood: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        "INSERT OR IGNORE INTO generated_tracks (track_id, generated_at, mood) VALUES (?, ?, ?)",
        [(tid, now, mood) for tid in track_ids],
    )
    conn.commit()


def summary_line(conn: sqlite3.Connection) -> str:
    total = conn.execute("SELECT COUNT(*) FROM play_events").fetchone()[0]
    skips = conn.execute(
        "SELECT COUNT(*) FROM play_events WHERE classification = 'skip'"
    ).fetchone()[0]
    from_dj = conn.execute(
        "SELECT COUNT(*) FROM play_events WHERE from_dj_claudio = 1"
    ).fetchone()[0]
    dj_skips = conn.execute(
        "SELECT COUNT(*) FROM play_events WHERE from_dj_claudio = 1 AND classification = 'skip'"
    ).fetchone()[0]
    if total == 0:
        return "histórico vacío — primera corrida"
    parts = [f"{total} eventos · {skips} skips ({skips * 100 // max(total, 1)}%)"]
    if from_dj:
        dj_skip_rate = dj_skips * 100 // from_dj
        parts.append(f"de DJ Claudio: {from_dj} ({dj_skip_rate}% skip)")
    return " · ".join(parts)
