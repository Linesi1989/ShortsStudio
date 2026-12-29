# ShortsStudio — Fábrica Local Gratuita de YouTube Shorts (0 €/mes)

Arquitectura modular (`<= 250` líneas/archivo) corriendo 100% en tu LeoraOS:
- **`src/tts_engine.py`** — Voz neuronal local Supertonic (`es`/`en`, `M1–M5`, `F1–F5`) + fallback Piper + masterización `-14 LUFS`.
- **`src/subtitle_sync.py`** — Alineación palabra por palabra con `faster-whisper` local + subtítulos virales ASS tipo karaoke.
- **`src/visual_composer.py`** — Composición vertical `1080×1920` (30 fps), movimiento Ken Burns alternado, transiciones `xfade`, música de fondo atenuada y quemado de subtítulos.
- **`src/youtube_uploader.py`** — Subida directa oficial vía **YouTube Data API v3** (`OAuth2` sin dependencias externas; soporta `private`, `unlisted`, `public` y programación `--publish-at`).
- **`src/shorts_cli.py`** — CLI `shorts-studio` con auto-exportación a `~/Vídeos/YouTube-Shorts/`.

## Uso rápido
```bash
shorts-studio list
shorts-studio build short_01_psicologia
shorts-studio build short_02_mitologia
shorts-studio build short_03_espanol_preply
```

## Subida automática por YouTube Data API v3 (1 sola configuración)
1. Abre [Google Cloud Console — YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com), crea o elige un proyecto gratis y pulsa **Habilitar**.
2. En **APIs y servicios → Pantalla de consentimiento OAuth**: elige **Externo**, pon un nombre (ej. `ShortsStudio`), añade tu correo en **Usuarios de prueba** y guarda.
3. En **Credenciales → Crear credenciales → ID de cliente OAuth**: tipo **Aplicación de escritorio**, descarga el JSON y guárdalo en:
   `~/.config/shorts-studio/client_secrets.json`
4. Autoriza tu canal una sola vez:
   ```bash
   shorts-studio auth
   ```
5. Sube cualquier Short directamente (por defecto en privado para revisar antes de publicar, o añade `--privacy public`):
   ```bash
   shorts-studio upload short_01_psicologia --privacy private
   shorts-studio upload short_02_mitologia --privacy public
   shorts-studio upload short_03_espanol_preply --publish-at 2026-12-24T17:00:00Z
   ```
