# DJ Claudio

Sistema de playlists Spotify auto-curadas con contexto físico (ubicación, clima, hora) + aprendizaje de escuchas. Corre cada 4h vía launchd. La playlist persistente se llama **DJ Claudio** en Spotify (creada MANUALMENTE — Spotify Dev Mode bloquea la creación por API).

## Estructura

- `dj_claudio.py` — entry point. Flujo: auth Spotify → ingest history → detectar contexto → elegir mood → curaduría → publicar.
- `mood.py` — detección de contexto (IP/clima/hora vía ipapi.co + Open-Meteo), inferencia de mood entre 13 definidos, matching de tags Last.fm post-normalización, cache de tags por artista.
- `learning.py` — SQLite `.history.db`. Ingesta de `recently_played`, clasificación skip/complete/partial inferida por delta de `played_at` consecutivos vs `duration_ms`, sistema híbrido de bans (por artista y por track).
- `.env` — credenciales (Spotify + Last.fm) + override opcional `DJ_CLAUDIO_LOCATION`. Ignorado por git.
- `.spotify_cache` — token OAuth con refresh_token automático. Ignorado por git.
- `.tags_cache.json` — cache de top tags Last.fm por artista.
- `.history.db` — SQLite con eventos de escucha y tracks generados.
- `.logs/refresh.{out,err}.log` — logs del daemon.

## Comandos

**Correr manualmente** (siempre con el venv del proyecto — el python de Anaconda NO tiene spotipy/pylast):

```bash
.venv/bin/python -u dj_claudio.py
```

**Gestionar el daemon** (corre cada 4 horas):

```bash
launchctl kickstart -k gui/$(id -u)/com.djclaudio.refresh    # forzar corrida ahora
launchctl print gui/$(id -u)/com.djclaudio.refresh           # estado, exit code, etc.
launchctl bootout gui/$(id -u)/com.djclaudio.refresh         # desinstalar
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.djclaudio.refresh.plist  # reinstalar
```

**Ver logs**:

```bash
tail -f .logs/refresh.out.log
tail -f .logs/refresh.err.log
```

## Restricciones críticas de Spotify (Feb-Mar 2026)

NO perder tiempo intentando resolver estos — son políticas, no bugs nuestros:

- **Crear playlists vía API: BLOQUEADO** en Development Mode. Devuelve 403. Por eso la playlist `DJ Claudio` se crea a mano una sola vez y el script solo la MODIFICA — busca por nombre, no por ID hardcodeado.
- **Endpoints `/playlists/{id}/tracks` deprecados** → spotipy 2.26+ usa `/items` automáticamente.
- **Endpoint `/recommendations` deprecado** → por eso el descubrimiento va por Last.fm (`tag.getTopTracks`), no Spotify.
- **Endpoint `/audio-features` deprecado** → no se puede ordenar por tempo/energy.
- **User Management** del dashboard requiere tener al usuario agregado con el email exacto de su cuenta Spotify. Si sale 403 al modificar la playlist, verificar que el email del dashboard coincida.
- **Extended Quota Mode** (para destrabar creación) exige empresa registrada + 250k MAU. Inviable para uso personal — NO sugerir aplicar.

## Dónde tocar para ajustar cosas comunes

- **Moods nuevos / editar tags**: `MOODS = [...]` en `mood.py`. Tags deben ser ESPECÍFICOS — evitar "rock", "pop", "alternative", "indie", "latin" porque matchean con todo. Usar "shoegaze", "slowcore", "post-punk revival", "neo-soul", etc.
- **Lógica de elegir mood según contexto**: función `pick_mood()` en `mood.py`.
- **Umbrales de skip/learning**: constantes al inicio de `learning.py` (`SKIP_THRESHOLD`, `ARTIST_SKIP_RATE`, `TRACK_SKIP_RATE`, `MIN_PLAYS_FOR_*_PENALTY`, `NO_REPEAT_DAYS`).
- **Tamaño/composición de la playlist**: `TARGET_TOTAL`, `TARGET_DISCOVERY`, `TARGET_LIBRARY` en `dj_claudio.py`.
- **Intervalo del daemon**: `StartInterval` (segundos) en `~/Library/LaunchAgents/com.djclaudio.refresh.plist`. Tras editar: `launchctl bootout` + `launchctl bootstrap` para tomar el cambio.
- **Ubicación forzada**: `DJ_CLAUDIO_LOCATION=Ciudad` en `.env`. Sin esto, IP detecta vía ipapi.co (puede rutear lejos de la ubicación real).

## Quirks conocidos

- El daemon NO puede abrir browser. Si `.spotify_cache` se invalida, OAuth no completa desde launchd. Solución: correr manualmente una vez para re-autorizar.
- Los tags por artista en `.tags_cache.json` no se invalidan solos. Si cambias tags de un mood, el cache sigue válido (los tags del artista no cambiaron), lo que cambia es el matching.
- `recently_played` de Spotify trae máximo 50 entradas. Si entre corridas se escuchan más de 50 tracks, se pierde historial. Para uso normal (corrida cada 4h) basta.
