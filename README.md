# DJ Claudio

Sistema de playlists Spotify auto-curadas con contexto físico (ubicación, clima, hora) y aprendizaje basado en escuchas. Corre cada 4 horas vía `launchd` en macOS y mantiene una playlist persistente actualizada.

## Cómo funciona

1. **Autentica** contra Spotify (OAuth) y Last.fm.
2. **Ingesta** las últimas escuchas y las clasifica como skip / partial / complete según el delta entre `played_at` consecutivos vs `duration_ms`.
3. **Detecta contexto**: ubicación (IP vía ipapi.co, override por `.env`), clima (Open-Meteo) y hora local.
4. **Elige un mood** entre 13 definidos en `mood.py` según el contexto.
5. **Curaduría**: mezcla biblioteca propia + descubrimiento (Last.fm `tag.getTopTracks`) filtrando por tags del mood (matching exacto post-normalización).
6. **Aplica bans**: artistas con ≥3 plays y ≥60 % skip rate, o tracks específicos con ≥3 plays y ≥70 % skip rate, quedan excluidos. Tracks generados en los últimos 2 días no se repiten.
7. **Publica** reemplazando el contenido de la playlist persistente en Spotify.

## Estructura

```
dj_claudio.py        # Entry point — flujo completo
mood.py              # Detección de contexto + moods + matching de tags
learning.py          # SQLite con historial y sistema de bans
requirements.txt     # spotipy, python-dotenv, pylast
.env.example         # Template de variables (copiar a .env)
```

## Setup

```bash
git clone <repo-url> dj-claudio
cd dj-claudio
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Editar .env con credenciales reales de Spotify y Last.fm
```

### Crear la playlist en Spotify

Por restricciones de Spotify Developer (Dev Mode bloquea `POST /users/{id}/playlists` desde Feb-Mar 2026), la playlist persistente **debe crearse manualmente** en Spotify. El script la busca por nombre (`DJ Claudio`) y reemplaza su contenido — no intenta crear playlists nuevas.

### Correr manualmente

```bash
.venv/bin/python -u dj_claudio.py
```

La primera vez se abre el navegador para autorizar Spotify; queda guardado en `.spotify_cache` (token con refresh automático).

## Daemon (macOS)

`com.djclaudio.refresh.plist` corre el script cada 4 horas vía `launchd`. Para instalarlo:

```bash
cp com.djclaudio.refresh.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.djclaudio.refresh.plist
```

Comandos útiles:

```bash
launchctl kickstart -k gui/$(id -u)/com.djclaudio.refresh   # forzar corrida
launchctl print     gui/$(id -u)/com.djclaudio.refresh      # estado
launchctl bootout   gui/$(id -u)/com.djclaudio.refresh      # desinstalar
```

Logs en `.logs/refresh.{out,err}.log`.

## Restricciones conocidas de Spotify (2026)

- **Crear playlists vía API: BLOQUEADO** en Development Mode (403 incluso al dueño de la app).
- `/recommendations` y `/audio-features` están deprecados — por eso el descubrimiento va por Last.fm y no se ordena por tempo/energy.
- `/playlists/{id}/tracks` deprecado → `spotipy >= 2.26` ya usa `/items`.

Modificar playlists existentes sí funciona, por eso el proyecto opera sobre una sola playlist persistente.

## Lección de diseño: matching de tags

Substring matching (`"pop" in "dream pop"`) genera falsos positivos brutales: cualquier artista pop matcheaba un mood shoegaze. Solución: matching **exacto** post-normalización (`normalize_tag` quita espacios, guiones y case). Y los tags del mood deben ser específicos — `"rock"`, `"alternative"`, `"latin"` matchean con todo y arruinan la curaduría.

## Licencia

Personal. No usar credenciales ajenas.
