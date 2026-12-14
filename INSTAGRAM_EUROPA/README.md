# INSTAGRAM_EUROPA — Arquitectura técnica y sistema de trabajo

> Estado: **sistema operativo y probado de punta a punta** (2026-12-14). Nada se publica en Instagram sin autorización.

---

## 1. Auditoría del entorno

Trabajo en un **contenedor en la nube** (no en tu computadora). Es **efímero**: lo que no se sube a GitHub o a Drive se pierde cuando la sesión se cierra.

| Recurso | Estado | Uso en el sistema |
|---|---|---|
| CPU / RAM / GPU | 4 vCPU · 15 GB · sin GPU | Suficiente para editar en alta resolución (sin IA generativa, que de todos modos no queremos) |
| Disco | ~61 GB libres | Sobra para varios lotes de fotos |
| Python 3.13 + **Pillow 13** | ✅ instalado | Motor principal: composición, tipografía, recortes, exportación |
| **NumPy 2.5** | ✅ instalado | Revelado en coma flotante: exposición, curvas, balance de blancos, luces/sombras |
| Pillow **ImageCms (LittleCMS 2.19)** | ✅ instalado | Gestión de color: conversión Display P3 → sRGB (crítico con fotos de iPhone) |
| Pillow: JPEG, WebP, AVIF, TIFF, FreeType + **Raqm** | ✅ | Kerning y tracking tipográfico de calidad |
| **ImageMagick 6.9** | ✅ instalado | Verificaciones (identify), utilidades puntuales |
| **FFmpeg 6.1** | ✅ instalado | Futuro: historias en video / animaciones sutiles |
| Fuente **Inter** (todas las variantes, incl. Inter Display) | ✅ instalada | Sans editorial principal |
| **OpenCV** | ❌ no instalado | Necesario para corrección automática de verticales |
| **pillow-heif** | ❌ no instalado | Necesario para leer **HEIC** (formato por defecto del iPhone) |
| Serif editorial (Playfair / Cormorant / Bodoni) | ❌ no instalada | Necesaria para la identidad "revista" |
| rawpy (RAW/DNG) | ❌ no instalado | Solo si disparás en RAW |
| Lightroom | ❌ sin integración | Reemplazado por un pipeline propio y reproducible (ver §3) |
| Red | Acceso a GitHub, PyPI, Google Fonts (vía GitHub) | Comprobé que los paquetes y las fuentes son descargables |

Conclusión: **el 80 % del sistema ya se puede construir con lo instalado.** Faltan tres piezas concretas (§6).

---

## 2. Estructura de carpetas

```
INSTAGRAM_EUROPA/
├── 00_ORIGINALES/            ← solo lectura. Nunca se modifican ni se borran.
│   ├── Barcelona/ Madrid/ Francia/ Italia/ Otros/
├── 01_FOTOGRAFIAS_EDITADAS/  ← revelado final, JPEG sRGB, resolución completa
├── 02_HISTORIAS/             ← 1080×1920 listas para subir, por ciudad
│   ├── Barcelona/ Madrid/ Otros/
├── 03_COLLAGES/              ← composiciones multi-foto (también se usan en historias)
├── 04_PUBLICACIONES/         ← feed 1080×1350 (4:5) y carruseles
├── 05_CAPTIONS/              ← copy por lote (.md)
├── 06_EXPORTACIONES/         ← paquete final por lote: historias numeradas + hoja de contacto + informe
└── _sistema/
    ├── fuentes/              ← tipografías del sistema (licencia OFL)
    ├── looks/                ← perfiles de revelado (JSON) por ciudad/luz
    └── plantillas/           ← layouts editoriales parametrizados
```

Convención de nombres:
`AAAAMMDD_Ciudad_NNN_tipo.jpg` → p. ej. `20261213_Barcelona_04_historia.jpg`. La fecha sale del **EXIF**, nunca se inventa.

Protección de originales: el pipeline abre `00_ORIGINALES` en modo lectura, escribe siempre en otra carpeta y guarda un checksum SHA-256 de cada original para verificar que nunca cambió.

---

## 3. Pipeline (cómo se procesa cada lote)

```
ingesta → análisis → selección → revelado → diseño → QA → exportación → propuesta
```

| Paso | Qué hace | Herramienta |
|---|---|---|
| **1. Ingesta** | Copia a `00_ORIGINALES/<Ciudad>/`, lee EXIF (fecha, cámara, GPS si existe), calcula checksum, convierte HEIC/P3 a un máster de trabajo sRGB en 16 bits/float | Pillow, pillow-heif, ImageCms |
| **2. Análisis** | Métricas por foto: histograma, exposición, clipping, dominante de color, nitidez (varianza Laplaciana), inclinación del horizonte, convergencia de verticales, detección de duplicados casi idénticos | NumPy, OpenCV |
| **3. Selección** | **La hago yo mirando cada foto**, con las métricas como apoyo. Clasifico: héroe / editorial / detalle / descartada, y anoto por qué | Criterio + hoja de contacto |
| **4. Revelado** | Ajustes por foto (no un filtro global): exposición, balance de blancos, luces/sombras con máscaras de luminancia, curva tonal cinematográfica suave, vibrance en lugar de saturación, protección de tonos de piel, corrección de verticales y horizonte, recorte, nitidez de salida | NumPy (float32), OpenCV, Pillow |
| **5. Diseño** | Historias 1080×1920 a partir de plantillas editoriales parametrizadas (no plantillas genéricas): cada una se ajusta al contenido | Pillow + Raqm |
| **6. QA automático** | Dimensiones exactas, sRGB, texto dentro de zona segura, contraste del texto (WCAG ≥ 4.5 sobre la zona real de la foto), sin banding, tamaño de archivo < 8 MB | Script de verificación |
| **7. Exportación** | JPEG calidad 92, 4:4:4, sRGB embebido; hoja de contacto del lote y `informe.md` | Pillow |
| **8. Propuesta** | Te entrego secuencia, dirección creativa, copy y contenido para feed. **Nada se publica sin tu autorización** | — |

Todo el revelado queda registrado como parámetros (JSON) junto a cada foto: es **no destructivo y reproducible**, igual que un catálogo de Lightroom.

### Sistema de "looks" (coherencia sin filtro único)

Un **look base de la marca** + variaciones por contexto, aplicadas con intensidad diferente en cada foto:

- **Base de la marca:** negros levemente levantados (no lavados), altas luces suaves, contraste medio, verdes y azules contenidos, piel natural, grano fino casi imperceptible.
- **Mediterráneo** (Barcelona, costa, Italia sur): luz cálida, piedra y ocres respetados, azules del mar sin saturar.
- **Ciudad continental** (Madrid, París, norte de Italia): neutro-frío en sombras, piedra caliza limpia, más contraste en arquitectura.
- **Noche / interiores:** control de fuentes mixtas, sombras profundas, sin ruido amplificado.
- **Gastronomía:** blancos neutros, textura, calidez moderada.

Prohibido por diseño: HDR, saturación global > +15, suavizado de piel, cielos reemplazados, cambios en monumentos o paisajes.

---

## 4. Sistema de diseño para historias

**Lienzo:** 1080 × 1920 px (9:16).

**Zonas seguras** (donde Instagram superpone su interfaz):

| Zona | Píxeles | Regla |
|---|---|---|
| Superior | 0–250 | Barra de progreso, avatar y nombre. Solo fotografía, nunca texto |
| Inferior | 1580–1920 | Barra de respuesta / stickers. Solo fotografía |
| Laterales | 64 px a cada lado | Margen mínimo de texto |
| **Área de texto útil** | 64–1016 × 250–1580 | Todo texto importante va aquí |

**Tipografía** (pareja definida, máximo dos familias por historia):
- **Serif display** (Cormorant Garamond o Playfair Display): nombres de ciudades, frases. Tamaño medio, nunca gritando.
- **Inter**: ubicaciones, coordenadas, fechas. 22–28 px, mayúsculas con tracking amplio (+12 % a +20 %).

**Paleta gráfica:** blanco roto `#F4F1EA`, negro tinta `#141414`, piedra `#B8AFA2`. Los marcos y fondos se toman de un tono de la propia foto, no de un color fijo.

**Familia de layouts** (adaptados a cada material, no todos en cada lote):
1. **Full bleed** — foto a sangre, texto mínimo o nada.
2. **Editorial con margen** — foto con passe-partout fino y pie de foto tipo revista.
3. **Díptico** — dos fotos complementarias (vertical + detalle), asimétrico.
4. **Tríptico / collage de detalles** — rejilla de 3–4 con aire entre fotos.
5. **Portada de ciudad** — nombre de ciudad en serif + coordenadas verificables.
6. **Foto pequeña sobre fondo de color** — tipo página de revista, mucho espacio negativo.

**Datos en pantalla:** coordenadas solo si vienen del GPS del EXIF o de un lugar identificable y verificado. Fechas solo del EXIF. Si no hay dato fiable, no hay texto.

---

## 5. Entregables por lote

En `06_EXPORTACIONES/<AAAAMMDD>_<Ciudad>/`:

- `historias/01.jpg … NN.jpg` — en el orden de publicación (**C. secuencia**)
- `editadas/` — fotos reveladas (**A**)
- `hoja_de_contacto.jpg` — todas las historias en una sola vista
- `informe.md` — **D.** dirección creativa · **E.** copy · **F.** fotos candidatas para feed y carruseles · fotos descartadas y por qué · resultados del QA

---

## 6. Dependencias y entrega de fotos

### 6.1 Instalaciones (aprobadas e instaladas; gratuitas y de código abierto)

| Paquete | Por qué | Sin él |
|---|---|---|
| `opencv-python-headless` | Corrección de verticales y horizonte, detección de nitidez y duplicados | La corrección de perspectiva sería manual y menos precisa |
| `pillow-heif` | Leer fotos HEIC del iPhone conservando el perfil P3 | Tendrías que exportar a JPEG antes de enviarlas |
| Fuentes **Cormorant Garamond** y **Playfair Display** (Google Fonts, licencia OFL, gratuitas) | La identidad editorial serif | Solo tendríamos Inter (correcto pero más "tech" que "revista") |

Opcional: `rawpy` solo si disparás en RAW/DNG.
**Helvetica Neue y Bodoni comercial no se pueden usar**: tienen licencia paga. Inter reemplaza a Helvetica y Bodoni Moda (OFL) a Bodoni, si la queremos.

### 6.2 Cómo me hacés llegar las fotos

El contenedor es efímero y GitHub no es buen lugar para gigas de originales. Recomiendo:

**Recomendado — Google Drive:** creás una carpeta `INSTAGRAM_EUROPA/00_ORIGINALES/<Ciudad>` en tu Drive, subís las fotos desde el teléfono y me decís "procesá Barcelona". Las descargo, trabajo y los originales siguen intactos en tu Drive. Al repositorio solo suben el código, los looks y las exportaciones finales (pocos MB por lote).

Alternativas: subirlas directamente a este chat (práctico para lotes chicos) o commitearlas al repositorio (sirve, pero el repo crece rápido).

**Importante:** enviá los archivos originales (o "tamaño real" desde Fotos), no capturas ni fotos reenviadas por WhatsApp, que pierden resolución y EXIF.

---

## 7. Uso del motor (`_sistema/motor/`)

| Módulo | Función |
|---|---|
| `comun.py` | Rutas, carga con gestión de color (HEIC, Display P3 → sRGB), exportación JPEG sRGB, tipografía con tracking |
| `revelado.py` | Revelado en coma flotante: exposición, balance de blancos, luces/sombras sin halos, curva, claridad, vibrance con protección de piel, HSL por bandas, split toning, grano, nitidez de salida |
| `perspectiva.py` | Detección y corrección de verticales convergentes (probada: 12,4° → 0°) |
| `layouts.py` | 6 composiciones: `portada`, `completa`, `editorial`, `diptico`, `rejilla`, `revista`. Color de texto y velo automáticos según legibilidad real |
| `qa.py` | Control de calidad: 1080×1920, sRGB, zonas seguras, contraste ≥ 4.5, posterización, peso |
| `ingesta.py` | Registro de originales (checksum + EXIF), métricas, hoja de contacto, detección de casi duplicados |
| `lote.py` | Ejecuta un guion de lote (`_sistema/lotes/*.json`) y genera todo el paquete de exportación |

```bash
./_sistema/instalar.sh                       # tras un reinicio del contenedor
cd _sistema/motor
python3 ingesta.py <fotos...> --ciudad Barcelona
python3 lote.py ../lotes/20261214_Barcelona.json
```

`_sistema/lotes/_ejemplo.json` muestra la sintaxis completa de un guion.
Looks disponibles: `base`, `mediterraneo`, `continental`, `noche`, `gastronomia`.

Los originales **no se suben al repositorio** (viven en tu teléfono / Drive); sí su registro de checksums.
