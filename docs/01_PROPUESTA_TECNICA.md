# AI YouTube Production System — Propuesta técnica y plan de implementación

> Estado: **PROPUESTA — pendiente de aprobación.** No se instaló nada, no se contrató nada y no se hizo ninguna solicitud a APIs pagas.
> Fecha: 2026-11-24

---

## 1. Auditoría técnica del entorno

### 1.1 Dónde estamos ejecutando

Este análisis se hizo en un **contenedor en la nube de Claude Code**, no en tu computadora. No había ninguna computadora tuya conectada a la sesión, así que **no pude auditar tu hardware personal**. Esa es la primera pregunta abierta (ver §10).

| Recurso | Valor medido | Conclusión |
|---|---|---|
| SO | Ubuntu 24.04.5 LTS, x86_64 | OK para todo el stack |
| CPU | 4 vCPU | Sirve para orquestación, FFmpeg, Remotion (lento pero viable), Whisper en CPU |
| RAM | 15 GB, sin swap | Suficiente para el pipeline; justa para modelos de IA locales |
| GPU | **Ninguna** | No hay generación de imagen/video/voz con IA local en este entorno |
| Disco | ~61 GB disponibles | Alcanza para 1–2 proyectos (un documental de 20 min con assets ≈ 5–15 GB) |
| Persistencia | **Efímera** | El contenedor se borra tras inactividad. Hace falta almacenamiento externo para assets |
| Python | 3.13.18 + pip | OK |
| Node.js | 22.23 + npm 10.9 | OK para Remotion |
| FFmpeg | 6.1.1 (libx264, libx265, AAC, Opus) | OK, ya instalado |
| ImageMagick | 6.9 | OK para utilidades de miniaturas |
| Docker | 29.9 | Disponible (útil para aislar servicios) |
| Blender, SoX, PyTorch | No instalados | Instalables si se aprueban |

### 1.2 Red (hallazgo crítico)

| Destino | Resultado |
|---|---|
| PyPI / npm (registros de paquetes) | Accesible |
| API de Anthropic (Claude) | Accesible |
| ElevenLabs, fal.ai, Replicate, OpenAI | **Bloqueado** por la política de red del entorno |
| Wikipedia, YouTube | **Bloqueado** |

**Implicancia:** para usar proveedores externos de imagen/video/voz desde este entorno hay que **agregar esos hosts a la lista permitida del entorno** (cambio de configuración que vos aprobás; no tiene costo). La investigación web sí puede funcionar ya mismo mediante las herramientas de búsqueda/lectura web de la API de Claude, que corren del lado de Anthropic.

### 1.3 Credenciales disponibles

No hay claves de API de ningún proveedor de IA configuradas. Hay que crear cuentas/claves (ver §7). Las claves se guardarán como secretos del entorno o variables de entorno, **nunca en el repositorio**.

### 1.4 Qué conviene procesar localmente vs. en servicios externos

| Proceso | Local (este entorno) | Externo |
|---|---|---|
| Orquestación, estado, costos, QC | ✅ | — |
| Composición y render de video (Remotion + FFmpeg) | ✅ (CPU; ~1–3 h de render para 20 min) | Opcional: Remotion Lambda para acelerar |
| Mezcla de audio, loudness, ducking | ✅ FFmpeg | — |
| Transcripción / alineación de subtítulos | ✅ faster-whisper en CPU | — |
| Profundidad para parallax 2.5D | ✅ CPU (lento) / GPU si tu PC tiene | — |
| Investigación y guion (LLM) | — | ✅ Claude API |
| Imágenes IA | ❌ sin GPU | ✅ fal.ai / Replicate / BFL |
| Clips de video IA | ❌ | ✅ fal.ai (Kling, etc.) |
| Voz sintética de alta calidad | ⚠️ Kokoro corre en CPU (voces prediseñadas) | ✅ ElevenLabs |
| Clonación de tu voz | ⚠️ F5-TTS / Voxtral requieren GPU | ✅ ElevenLabs |
| Almacenamiento de assets | ❌ efímero | ✅ Google Drive (ya conectado a esta sesión) o Cloudflare R2/S3 |

**Si tu PC tiene una GPU NVIDIA con ≥12 GB de VRAM**, muchas de las columnas "externo" pasan a ser gratuitas (Flux/SDXL vía ComfyUI, video Wan/LTX local, TTS open source con clonación). La arquitectura está pensada para que eso sea un cambio de proveedor, no una reescritura.

---

## 2. Principio de calidad: "no es un slideshow"

La diferencia entre un canal de IA genérico y uno competitivo no está en el modelo de imagen, sino en **la gramática visual**. Cada escena se resuelve con uno de estos tipos de plano, elegidos por el Storyboard Engine según la función narrativa:

| Tipo de plano | Técnica | Costo |
|---|---|---|
| **Parallax 2.5D** | Imagen IA → mapa de profundidad (Depth Anything) → capas con movimiento de cámara | Bajo |
| **Clip cinemático IA** | Imagen IA → image-to-video (Kling/Wan/Veo) 5–10 s, sólo para "momentos héroe" | Alto |
| **Mapa animado** | Remotion + d3-geo + GeoJSON (Natural Earth, dominio público): zoom, rutas, fronteras | Gratis |
| **Infografía dinámica** | Remotion: gráficos que se construyen, contadores, líneas de tiempo, diagramas | Gratis |
| **3D ligero** | @remotion/three (Three.js): globo, cerebro, moléculas, órbitas, estructuras | Gratis |
| **Tipografía cinética** | Remotion: citas, cifras clave, títulos de capítulo | Gratis |
| **Material de archivo** | Wikimedia Commons, NASA, Library of Congress (dominio público), Pexels/Pixabay | Gratis |
| **Ken Burns avanzado** | Zoom/paneo con easing, máscaras, overlays de grano/luz | Gratis |

Más: transiciones motivadas (match cut, whip, luma fade), color grading consistente (LUT por proyecto), grano de película y overlays sutiles, y una **"Style Bible" por documental** (paleta, estilo de ilustración, prompt base, semilla, tipografías) que todo generador recibe para mantener coherencia visual de principio a fin.

Regla de ritmo objetivo: cambio visual significativo cada **4–8 s**; ningún plano estático > 10 s; un "momento héroe" (clip IA o 3D) cada ~60–90 s.

---

## 3. Arquitectura

### 3.1 Vista general

```
                         ┌──────────────────────────┐
  TEMA  ───────────────▶ │   Orchestrator (Python)  │ ◀── CLI / UI web (fase posterior)
                         │ pipeline por etapas,     │
                         │ reanudable e idempotente │
                         └────────────┬─────────────┘
         ┌──────────────┬─────────────┼──────────────┬────────────────┐
         ▼              ▼             ▼              ▼                ▼
   A Research ──▶ B Script ──▶ C Storyboard ──▶ E Voice ──▶ (timings reales)
   (fuentes,      (guion +      (escenas JSON)   (TTS / tu voz,         │
    claims)        verificación)                  alineación)           ▼
                                      │                         D Visual Engine
                                      │                         (imágenes, clips,
                                      ▼                          stock, parallax)
                                F Audio Engine                         │
                               (música, SFX, mezcla)                   │
                                      └──────────────┬─────────────────┘
                                                     ▼
                                           G Video Engine (Remotion + FFmpeg)
                                                     ▼
                                           H Quality Control ──▶ reintentos dirigidos
                                                     ▼
                                           I Thumbnail + metadata ──▶ EXPORT

  Transversales: Provider Registry · Cost Ledger · Project Store · Config (.env) · Logs
```

### 3.2 Decisiones clave

1. **Python orquesta, Remotion compone, FFmpeg masteriza.**
   - *Python*: mejor ecosistema de IA/audio; controla todo el pipeline.
   - *Remotion* (React/TypeScript): la única opción realista para animaciones 2D/3D, mapas, infografías y tipografía cinética de calidad profesional generadas por código. Es gratuito para individuos y empresas de hasta 3 empleados.
   - *FFmpeg*: mezcla de audio, normalización de loudness, concatenación, encoding final. MoviePy queda descartado (lento y limitado para este nivel).
2. **Audio primero.** Las duraciones de cada escena salen de la narración real generada (con timestamps por palabra), no de estimaciones. Así la sincronización es exacta por construcción.
3. **Todo es un dato.** Guion, storyboard, Style Bible y timeline son archivos JSON validados con esquemas (Pydantic). Remotion recibe el timeline JSON y renderiza. Editar el JSON = editar el video.
4. **Proveedores intercambiables.** Cada motor define una interfaz (`ImageProvider`, `VideoProvider`, `TTSProvider`, `LLMProvider`, `MusicProvider`). Cambiar de fal.ai a ComfyUI local o de ElevenLabs a tu voz es un cambio en `config`, no en el código.
5. **Reanudable.** Cada etapa escribe sus artefactos + un manifiesto con hash de entradas. Si se interrumpe, al reanudar se saltan las etapas cuyo hash no cambió. Regenerar una escena invalida sólo lo que depende de ella.
6. **Presupuesto con freno.** Ninguna llamada paga se ejecuta sin pasar por el Cost Ledger, que estima el costo antes de llamar y respeta un tope por proyecto (`BUDGET_USD`). En modo `dry-run` se calcula el costo total sin gastar nada.

### 3.3 Módulos

#### A. Research Engine
- Claude con herramientas server-side de búsqueda y lectura web + APIs abiertas (PubMed, Semantic Scholar, arXiv, Wikipedia, Crossref).
- Salida: `research/sources.json` (fuente, URL, tipo, fiabilidad) y `research/claims.json` (afirmación → cita textual → fuente).
- Política de fuentes por nicho (p. ej. salud: priorizar meta-análisis y revisiones; historia: fuentes académicas y primarias).

#### B. Script Engine
- Estructura narrativa profesional: hook (0–30 s) → promesa → actos con "open loops" → giros → payoff → cierre. Plantillas por formato (explicativo, misterio, biografía, "qué pasaría si").
- Guion en inglés, ~150 palabras/min (20 min ≈ 3 000 palabras).
- **Verificación**: segunda pasada que extrae cada afirmación factual del guion y la cruza contra `claims.json`; las no respaldadas se marcan para corregir o eliminar. Informe de verificación legible por humanos.
- Puntos de aprobación humana: outline y guion final.

#### C. Storyboard Engine
Convierte el guion en escenas (`storyboard.json`). Cada escena:
```json
{
  "id": "s014",
  "chapter": 2,
  "narration": "Within 24 hours, your prefrontal cortex ...",
  "visual_description": "Cross-section of a glowing brain, frontal lobe dimming",
  "shot_type": "3d_model | parallax | ai_clip | map | infographic | kinetic_text | archive",
  "camera": "slow push-in, slight orbit",
  "est_duration_s": 7.5,
  "assets": [{"kind": "image", "prompt": "...", "provider_hint": "flux"}],
  "transition_in": "luma_fade",
  "sfx": ["low_drone_swell"],
  "music_cue": "tension_build",
  "on_screen_text": "24 HOURS",
  "status": "draft | approved | regenerate"
}
```

#### D. Visual Engine
- Adaptadores: fal.ai (Flux, Kling, etc.), Replicate, Black Forest Labs, ComfyUI local (si hay GPU), Pexels/Pixabay, Wikimedia Commons.
- Style Bible aplicada a todos los prompts; semillas fijas; imágenes de referencia para consistencia de personajes/estilo.
- Generación de variantes (2–3) y selección automática por QC + aprobación humana opcional.
- Pipeline parallax: profundidad → capas → animación en Remotion.

#### E. Voice Engine
- Modos: (1) **tu voz grabada** (limpieza: reducción de ruido, de-esser, compresión, normalización), (2) **clon de tu voz** (ElevenLabs o modelo open source con GPU), (3) voces sintéticas (ElevenLabs / Kokoro).
- Generación por párrafo con control de pausas y pronunciación (diccionario de términos).
- Alineación con faster-whisper → timestamps por palabra → timings de escena y subtítulos.

#### F. Audio Engine
- Música: biblioteca libre de derechos (YouTube Audio Library gratuita, Pixabay Music) o generada (ElevenLabs Music). Cues por capítulo según `music_cue`.
- SFX: Freesound (CC0) / biblioteca propia / generados.
- Mezcla con FFmpeg: ducking automático de la música bajo la voz, normalización a **−14 LUFS** (estándar de YouTube), true peak −1 dBTP.

#### G. Video Engine
- Proyecto Remotion con biblioteca de componentes de escena (uno por `shot_type`) y transiciones.
- Render por capítulos en paralelo (mejor reanudación) → concatenación con FFmpeg → mux con audio master.
- Export: 1080p o 4K, H.264/H.265, más `.srt`, capítulos de YouTube y archivo de proyecto.

#### H. Quality Control
| Chequeo | Método |
|---|---|
| Sincronización | Re-transcripción del audio final vs. guion (WER), deriva de timestamps |
| Audio | Loudness (ebur128), clipping, silencios largos, picos |
| Subtítulos | Caracteres/segundo, largo de línea, solapamientos, cobertura |
| Escenas incorrectas | Revisión de keyframes con Claude (visión): ¿la imagen corresponde a la narración? ¿artefactos, manos, texto ilegible? |
| Repeticiones visuales | Hash perceptual entre escenas |
| Continuidad | Paleta/estilo vs. Style Bible; cuadros negros/congelados (FFmpeg blackdetect/freezedetect) |
| Ritmo | Planos > 10 s, densidad de cambios visuales por minuto |
Salida: `qc/report.html` con problemas por escena y botón/flag de regeneración dirigida.

#### I. Thumbnail Engine
- 3–5 conceptos (Claude) → imagen base IA → composición con texto grande/contraste (Pillow/Remotion still) → variantes para test A/B.
- También: título, descripción con fuentes, tags, capítulos, declaración de contenido sintético.

#### Transversales
- **Project Store**: `projects/<slug>/` con subcarpetas por etapa; sincronización a Drive/R2.
- **Cost Ledger**: SQLite con cada llamada (proveedor, modelo, unidades, costo estimado y real, duración, escena). Reporte por documental.
- **Config**: `.env` (nunca commiteado) + `config.yaml` por proyecto.

### 3.4 Estructura de un proyecto
```
projects/how-the-brain-changes-without-sleep/
  project.yaml          # tema, nicho, estado, presupuesto, proveedores
  style_bible.json
  research/  sources.json  claims.json  notes.md
  script/    outline.md  script.md  verification_report.md
  storyboard/storyboard.json
  voice/     raw/  clean/  narration.wav  alignment.json
  visuals/   s001/ s002/ ...   (variantes + elegida)
  audio/     music/  sfx/  mix.wav
  render/    chapters/  final.mp4
  subtitles/ en.srt
  thumbnail/ concepts/  final.png
  qc/        report.html
  ledger.sqlite
  state.json            # qué etapas terminaron y con qué hash
```

---

## 4. Herramientas y alternativas (precios a nov-2026; verificar antes de contratar)

### 4.1 LLM (investigación, guion, verificación, storyboard, QC visual)
| Opción | Precio | Uso propuesto |
|---|---|---|
| Claude Opus 5.5 | $4 / $20 por M tokens (entrada/salida) | Guion, verificación, storyboard |
| Claude Sonnet 5.5 | $2 / $10 | Tareas de volumen (extracción de claims, prompts) |
| Claude Haiku 5.5 | $0.10 / $0.50 | Clasificación, QC masivo de keyframes |
| Búsqueda web (Claude) | ≈ $10 / 1 000 búsquedas + tokens | Research |
| Batch API | −50 % | Etapas no urgentes |

### 4.2 Voz
| Opción | Precio | Calidad | Nota |
|---|---|---|---|
| **Tu propia voz** | $0 | Máxima autenticidad | Requiere ~2–3 h de grabación por video |
| ElevenLabs Multilingual v2/v3 | ≈ $0.10 / 1 000 caracteres (≈ $0.09/min) | Referencia del mercado | Clonación de tu voz incluida en planes |
| ElevenLabs Flash/Turbo | ≈ $0.05 / 1 000 caracteres | Algo menor | |
| Kokoro (open source, Apache 2.0) | $0 | Muy buena, voces prediseñadas | Corre en CPU |
| F5-TTS / Voxtral TTS (open weights) | $0 | Buena, con clonación | Necesita GPU; verificar licencia |

### 4.3 Imágenes
| Opción | Precio aprox. | Nota |
|---|---|---|
| FLUX schnell (fal/Replicate) | ≈ $0.003 / imagen | Borradores, previsualización |
| FLUX dev | ≈ $0.025 / imagen | Calidad media-alta |
| FLUX pro / Kontext pro | ≈ $0.04 / imagen | Calidad final, edición consistente |
| ComfyUI local | $0 | Sólo con GPU propia |

### 4.4 Video IA (image-to-video)
| Opción | Precio aprox. | Nota |
|---|---|---|
| Kling 2.5 Turbo / 2.6 Pro (fal) | ≈ $0.07 / s (sin audio) | Mejor relación calidad/precio |
| Kling 3.x (fal) | ≈ $0.10–0.14 / s | Mayor calidad |
| Wan / LTX local | $0 | Sólo con GPU (≥ 16–24 GB) |

### 4.5 Música y efectos
| Opción | Precio |
|---|---|
| YouTube Audio Library, Pixabay Music, Freesound CC0 | $0 |
| ElevenLabs Music / SFX | ≈ $0.30 / min música; ≈ $0.12 / SFX |
| Epidemic Sound / Artlist | ≈ $10–20 / mes (licencia de canal) |

### 4.6 Composición y render
| Opción | Precio | Veredicto |
|---|---|---|
| **Remotion** | $0 (individuo/≤3 empleados) | **Elegido** para gráficos, mapas, 3D, transiciones |
| **FFmpeg** | $0 | **Elegido** para audio, encoding, concatenación |
| MoviePy | $0 | Descartado: lento, limitado |
| Blender | $0 | Opcional, fase posterior para 3D complejo |

### 4.7 Almacenamiento
| Opción | Precio |
|---|---|
| Google Drive (ya conectado a esta sesión) | Según tu plan |
| Cloudflare R2 | ≈ $0.015/GB-mes, sin costo de salida |

---

## 5. Qué se automatiza y qué queda humano

| Paso | Automatización | Punto de control humano |
|---|---|---|
| 1–2 Investigar y recopilar fuentes | Total | Revisión rápida de fuentes |
| 3 Guion | Total | **Aprobar outline y guion** |
| 4 Verificar afirmaciones | Total (informe) | Resolver marcados |
| 5–6 Escenas y storyboard | Total | Aprobar/editar escenas (opcional) |
| 7 Recursos visuales | Total con variantes | Revisar escenas que QC marca |
| 8 Narración | Total (TTS) o grabación tuya | Escuchar |
| 9–12 Sincronizar, música, subtítulos, ensamblar | Total | Ver previsualización |
| 13 Miniatura | Total con variantes | **Elegir** |
| 14 Exportar | Total | **Aprobar publicación** |

---

## 6. Estimación de costo — documental de 20 minutos

Supuestos: ~3 000 palabras (~18 000 caracteres), ~180 planos, imágenes con 2–3 variantes, factor de reintento 1,5×.

| Rubro | Económico | **Estándar (recomendado piloto)** | Premium |
|---|---|---|---|
| LLM (research, guion, verificación, storyboard, QC) | $3 | $8–15 | $20–30 |
| Búsquedas web | $0.5 | $1 | $2 |
| Narración | $0 (Kokoro o tu voz) | $3 (ElevenLabs) | $5 |
| Imágenes (~300 generadas) | $1 (schnell) | $10–15 (dev/pro) | $20 |
| Clips de video IA | $0 (sin clips) | $20–40 (~30–40 clips de 5 s) | $80–150 |
| Música y SFX | $0 | $0–5 | $10 |
| Miniatura | $0.5 | $1 | $2 |
| Render | $0 (local) | $0 | $0–5 (Lambda) |
| **Total por video** | **≈ $5–10** | **≈ $45–80** | **≈ $140–220** |

Costos fijos posibles (no obligatorios): ElevenLabs plan mensual (~$5–22), licencia de música (~$10–20/mes), almacenamiento (~$1–5/mes).

El **piloto** costará más que un video normal por las pruebas A/B de voces y estilos: presupuesto sugerido **tope de $100 USD**, con aprobación tuya por etapa.

## 7. Estimación de tiempo

| Fase | Piloto (primer video) | Régimen (video 10+) |
|---|---|---|
| Cómputo automático (research → render) | 3–6 h | 2–4 h |
| Revisión humana (guion, escenas, QC, miniatura) | 6–10 h | 2–4 h |
| Si narrás con tu voz | +2–3 h | +2–3 h |
| **Total por video** | **1–2 días** | **medio día** |

Desarrollo del sistema hasta el piloto: ver §9 (≈ 9 etapas; cada una se entrega probada).

---

## 8. Riesgos y cómo los mitigamos

| Riesgo | Mitigación |
|---|---|
| **Política de YouTube sobre contenido "inauténtico"/producido en masa** (riesgo de no monetizar) | Guiones originales con investigación real, voz propia o con identidad propia, edición con criterio, formato de canal distintivo. No producimos en serie contenido repetitivo. Declarar contenido sintético realista cuando corresponda. |
| Errores factuales (alucinaciones) | Ledger de afirmaciones con cita textual + informe de verificación + revisión humana |
| Incoherencia visual | Style Bible, semillas, referencias, QC de continuidad |
| Derechos de autor | Sólo assets generados, dominio público o licencias explícitas; registro de licencia por asset |
| Costos que se disparan | Ledger con estimación previa, tope por proyecto, dry-run, borradores baratos antes de finales |
| Entorno efímero | Sincronización de assets a almacenamiento externo; código en git |
| Red bloqueada | Lista de hosts permitidos (§10) |
| Cambios de precios/modelos de proveedores | Capa de adaptadores; tabla de precios en configuración |

---

## 9. Plan de implementación por etapas

Cada etapa termina con algo **funcionando y probado**, y con tu aprobación antes de pasar a la siguiente.

| Etapa | Entregable | Gasto en APIs |
|---|---|---|
| **0. Decisiones y setup** | Respuestas a §10; hosts permitidos; claves cargadas como secretos; almacenamiento | $0 |
| **1. Núcleo** | Estructura del repo, CLI `aiyt`, esquemas Pydantic, Project Store reanudable, Cost Ledger con tope y dry-run, interfaces de proveedores, tests | $0 |
| **2. Research + Script + Verificación** | `aiyt new "<tema>"` produce fuentes, claims, outline, guion e informe de verificación. **Primer guion del piloto para tu revisión** | ≈ $5–15 |
| **3. Voice Engine** | TTS (ElevenLabs + Kokoro), modo "mi voz" con limpieza, alineación por palabra, subtítulos. **Muestras A/B de 3–4 voces para que elijas** | ≈ $2–5 |
| **4. Storyboard Engine + Style Bible** | Guion → escenas con tipos de plano, timings reales desde el audio | ≈ $2–5 |
| **5. Remotion: biblioteca de escenas** | Componentes parallax, mapa, infografía, 3D, tipografía, transiciones. **Reel de demostración de 60–90 s** | $0–5 |
| **6. Visual Engine** | Adaptadores fal/Replicate/stock/Wikimedia, variantes, parallax automático. **Prueba de estilo: 1 capítulo** | ≈ $5–15 |
| **7. Audio Engine + Video Engine** | Música, SFX, ducking, −14 LUFS; render por capítulos y master final | $0–5 |
| **8. Quality Control + Thumbnail** | Reporte QC con regeneración dirigida; miniaturas y metadatos | ≈ $2–5 |
| **9. Piloto completo** | Documental de 15–20 min + reporte de costo y tiempo reales + retro de calidad | ≈ $30–50 |
| **10. Interfaz web** | Panel: crear proyecto, estado, editar guion, aprobar escenas, regenerar, escuchar, previsualizar, exportar | $0 |

Stack de dependencias mínimo (a instalar sólo con aprobación): Python — `pydantic`, `typer`, `httpx`, `anthropic`, `faster-whisper`, `pillow`, `imagehash`; Node — `remotion`, `@remotion/three`, `d3-geo`. Nada más hasta que haga falta.

---

## 10. Decisiones que necesito de vos

1. **Tu computadora**: ¿qué hardware tenés (GPU y VRAM, RAM, disco, sistema operativo)? Si hay una GPU NVIDIA ≥ 12 GB, conviene conectarla para generación local gratuita.
2. **Voz**: ¿narrás vos, clonamos tu voz, o voz sintética? (Para el piloto propongo comparar las tres en la etapa 3.)
3. **Presupuesto del piloto**: propongo tope de **$100 USD**, aprobado etapa por etapa.
4. **Proveedores a habilitar** (cuentas a tu nombre): Anthropic API (obligatorio), fal.ai (imágenes + video), ElevenLabs (voz). Opcionales: Pexels/Pixabay (gratis).
5. **Red del entorno**: autorizar hosts de esos proveedores y de fuentes abiertas (Wikipedia/Wikimedia, PubMed, Semantic Scholar, Pexels).
6. **Almacenamiento de assets**: Google Drive (ya conectado) o Cloudflare R2.
7. **Tema del piloto**: el de ejemplo ("How the Human Brain Changes When You Stop Sleeping Properly") funciona bien para probar 3D, infografías y rigor científico. ¿Lo confirmamos?
