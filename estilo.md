# Hoja de Estilo Oficial — ShortsStudio (`Psicología Práctica y Comunicación Estratégica`)

Regla visual, sonora y narrativa heredada por todos los Shorts y vídeos largos de `ShortsStudio`.
Destilada a partir de los formatos de mayor retención (animación cinética limpia, contraste alto y cierre interactivo).

## 1. Gancho y Ritmo (primeros 2 segundos)
- **Gancho verbal (`0.0s – 1.8s`):** abre con una pregunta incómoda, un dato concreto con número (*"en 7 segundos"*, *"3 palabras del FBI"*) o una ruptura de creencia. Cero saludos ("hola amigos").
- **Gancho visual (`0.0s – 0.6s`):** la tarjeta principal entra con física *spring* (`easeOutBack` sin rebote excesivo), la barra dorada se despliega de izquierda a derecha y el titular aparece con alto contraste inmediato.
- **Ritmo de escenas:** cambia de tarjeta/escena cada **6 a 12 segundos** (3 a 4 tarjetas en un Short de 35–48s).

## 2. Tipografía, Color y Zona Segura
- **Paleta oficial:** Fondo obsidiana profundo `#090D16` + tintes emocionales sutiles + acento dorado `#FFD60A` + texto principal `#F6F8FC` + secundario `#BAC6D8`.
- **Zona segura vertical (`1080×1920`):**
  - Tarjeta editorial animada: `Y = 220..760 px` (mitad superior despejada de los controles de YouTube Shorts).
  - Subtítulos karaoke ASS: tercio inferior seguro (`Y ≈ 1320..1520 px`), máximo **3 palabras por bloque**, fuente negrita con contorno limpio.
  - Margen derecho reservado (`>= 96 px`) para los botones de like/comentarios de YouTube Shorts.

## 3. Animación y Transiciones (`motion_renderer.py`)
- **Entrada de tarjeta:** deslizamiento vertical suave (`+52 px → 0`) + opacidad (`0 → 1`) en `0.42s` con curva spring amortiguada.
- **Entrada de texto escalonada:** `kicker` (`+0.08s`) → `headline` (`+0.18s`) → `subline` (`+0.30s`) + barra de progreso dorada continua en el borde inferior de la tarjeta.
- **Fondo vivo:** parallax lento y viñeta sutil (sin parpadeos ni zoom agresivo).
- **Transiciones entre escenas:** `xfade` limpio de `0.30s` (corte ágil justo al inicio de frase nueva).

## 4. Audio y Música Original (`bgm_composer.py`)
- **Voz:** Supertonic/Piper local en español, velocidad `1.06–1.09x`, normalizada a **`-14 LUFS`** (sin clipping).
- **Música de fondo (`assets/bgm/`):** loops originales 100% libres de copyright mezclados a **`0.09–0.11`** con *fade-in* (`0.5s`) y *fade-out* (`1.0s`):
  - `psico_tension.mp3` → sesgos cognitivos, manipulación, alertas mentales.
  - `psico_reflexion.mp3` → ansiedad, calma, salud mental, claridad.
  - `psico_revelacion.mp3` → negociación, técnicas del FBI, persuasión ética.
  - `psico_nocturno.mp3` → sueño, efecto Zeigarnik, vídeos largos 16:9.

## 5. Cierre y Comentario Fijado
- Termina siempre con **una pregunta breve y fácil de responder en 3 palabras** (dispara comentarios y retención en bucle).
- Publica automáticamente `pinned_comment` reforzando esa misma pregunta.
