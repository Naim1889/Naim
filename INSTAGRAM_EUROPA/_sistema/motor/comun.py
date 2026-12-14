"""Utilidades compartidas: rutas, carga con gestión de color, exportación y tipografía."""
from __future__ import annotations

import hashlib
import io
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageDraw, ImageFont, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # HEIC no disponible: se avisa al ingerir
    pillow_heif = None

RAIZ = Path(__file__).resolve().parents[2]  # INSTAGRAM_EUROPA/
SISTEMA = RAIZ / "_sistema"
FUENTES = SISTEMA / "fuentes"
TRABAJO = RAIZ / "_trabajo"  # previsualizaciones internas (no se versiona)

ORIGINALES = RAIZ / "00_ORIGINALES"
EDITADAS = RAIZ / "01_FOTOGRAFIAS_EDITADAS"
HISTORIAS = RAIZ / "02_HISTORIAS"
COLLAGES = RAIZ / "03_COLLAGES"
PUBLICACIONES = RAIZ / "04_PUBLICACIONES"
CAPTIONS = RAIZ / "05_CAPTIONS"
EXPORTACIONES = RAIZ / "06_EXPORTACIONES"

EXTENSIONES = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp", ".avif"}

# Lienzo de historia y zonas seguras de Instagram
W, H = 1080, 1920
SEGURA_SUP, SEGURA_INF, SEGURA_LAT = 250, 1580, 64

# Paleta de marca
PAPEL = (244, 241, 234)
TINTA = (20, 20, 20)
PIEDRA = (184, 175, 162)

SRGB_PERFIL = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
SRGB_BYTES = SRGB_PERFIL.tobytes()

# Display P3 (D65) -> sRGB lineal, matriz exacta
_P3_A_SRGB = np.array(
    [
        [1.2249401, -0.2249404, 0.0],
        [-0.0420569, 1.0420571, 0.0],
        [-0.0196376, -0.0786361, 1.0982735],
    ],
    dtype=np.float32,
)


# ---------------------------------------------------------------- color
def a_lineal(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, None)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def a_gamma(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, None)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def luminancia(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def _descripcion_perfil(icc: bytes | None) -> str:
    if not icc:
        return ""
    try:
        return ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc))).strip()
    except Exception:
        return "desconocido"


def cargar(ruta: Path) -> tuple[np.ndarray, dict]:
    """Abre una foto (solo lectura), aplica orientación EXIF y la lleva a sRGB float32 [0,1]."""
    with Image.open(ruta) as im:
        meta = leer_exif(im)
        im = ImageOps.exif_transpose(im)
        icc = im.info.get("icc_profile")
        perfil = _descripcion_perfil(icc)
        meta["perfil_color"] = perfil or "sin perfil (se asume sRGB)"
        if im.mode not in ("RGB", "RGBA", "I;16", "I;16B", "RGB;16"):
            im = im.convert("RGB")
        if im.mode == "RGBA":
            im = im.convert("RGB")
        arr = np.asarray(im).astype(np.float32)
        arr = arr / (65535.0 if arr.max() > 255 else 255.0)

    if "P3" in perfil:
        lin = a_lineal(arr) @ _P3_A_SRGB.T
        arr = a_gamma(lin)
    elif icc and "sRGB" not in perfil:
        # Cualquier otro perfil (Adobe RGB, etc.): conversión con LittleCMS
        with Image.open(ruta) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            im = ImageCms.profileToProfile(im, src, SRGB_PERFIL, outputMode="RGB")
            arr = np.asarray(im).astype(np.float32) / 255.0
    return np.clip(arr, 0, 1).astype(np.float32), meta


def leer_exif(im: Image.Image) -> dict:
    exif = im.getexif()
    meta: dict = {"ancho": im.width, "alto": im.height}
    base = {k: exif.get(k) for k in (271, 272, 306)}  # marca, modelo, fecha
    sub = exif.get_ifd(0x8769)
    fecha = sub.get(36867) or base.get(306)
    if fecha:
        try:
            meta["fecha"] = datetime.strptime(str(fecha).strip(), "%Y:%m:%d %H:%M:%S").isoformat()
        except ValueError:
            meta["fecha_raw"] = str(fecha)
    camara = " ".join(str(x).strip() for x in (base.get(271), base.get(272)) if x)
    if camara:
        meta["camara"] = camara
    for clave, tag in (("focal_mm", 37386), ("focal_35mm", 41989), ("iso", 34855), ("exposicion", 33434), ("f", 33437)):
        v = sub.get(tag)
        if v is not None:
            try:
                meta[clave] = round(float(v), 4)
            except (TypeError, ValueError):
                pass
    gps = exif.get_ifd(0x8825)
    if gps and 2 in gps and 4 in gps:
        try:
            def dms(v):
                d, m, s = (float(x) for x in v)
                return d + m / 60 + s / 3600

            lat = dms(gps[2]) * (-1 if gps.get(1) == "S" else 1)
            lon = dms(gps[4]) * (-1 if gps.get(3) == "W" else 1)
            meta["gps"] = (round(lat, 6), round(lon, 6))
        except Exception:
            pass
    return meta


def a_imagen(arr: np.ndarray) -> Image.Image:
    a = np.clip(arr, 0, 1)
    # Dither mínimo para evitar banding al cuantizar a 8 bits
    ruido = (np.random.default_rng(7).random(a.shape, dtype=np.float32) - 0.5) / 255.0
    return Image.fromarray(np.clip((a + ruido) * 255.0 + 0.5, 0, 255).astype(np.uint8), "RGB")


def guardar_jpeg(im: Image.Image, ruta: Path, calidad: int = 92) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    if ruta.exists() and ruta.resolve().is_relative_to(ORIGINALES.resolve()):
        raise PermissionError(f"Prohibido escribir en originales: {ruta}")
    im.convert("RGB").save(ruta, "JPEG", quality=calidad, subsampling=0, optimize=True, icc_profile=SRGB_BYTES)
    return ruta


# ---------------------------------------------------------------- tipografía
_FUENTES = {
    "serif": ("CormorantGaramond-VF.ttf", None),
    "serif-italica": ("CormorantGaramond-Italic-VF.ttf", None),
    "display": ("PlayfairDisplay-VF.ttf", None),
    "display-italica": ("PlayfairDisplay-Italic-VF.ttf", None),
    "sans": ("Inter-Regular.otf", None),
    "sans-light": ("Inter-Light.otf", None),
    "sans-medium": ("Inter-Medium.otf", None),
    "sans-semibold": ("Inter-SemiBold.otf", None),
}
_PESOS = {"light": 300, "regular": 400, "medium": 500, "semibold": 600, "bold": 700}


def fuente(nombre: str, tam: int, peso: str | int | None = None) -> ImageFont.FreeTypeFont:
    archivo, _ = _FUENTES[nombre]
    f = ImageFont.truetype(str(FUENTES / archivo), tam, layout_engine=ImageFont.Layout.RAQM)
    if archivo.endswith("-VF.ttf"):
        w = _PESOS.get(peso, peso) if peso is not None else 400
        lo, hi = f.get_variation_axes()[0]["minimum"], f.get_variation_axes()[0]["maximum"]
        f.set_variation_by_axes([max(lo, min(hi, int(w)))])
    return f


def medir(texto: str, f: ImageFont.FreeTypeFont, tracking: float = 0.0) -> tuple[int, int, int]:
    """Devuelve (ancho, alto de mayúscula aprox, offset superior) con tracking en em."""
    extra = tracking * f.size
    ancho = sum(f.getlength(c) for c in texto) + extra * max(len(texto) - 1, 0) if tracking else f.getlength(texto)
    x0, y0, x1, y1 = f.getbbox(texto)
    return int(round(ancho)), y1 - y0, y0


def escribir(dibujo: ImageDraw.ImageDraw, xy, texto, f, color, tracking=0.0, ancla="l") -> tuple[int, int, int, int]:
    """Dibuja texto con tracking. xy = punto superior de la caja de tinta. ancla: l, c, r.
    Devuelve la caja real ocupada (x0, y0, x1, y1) para el control de zonas seguras."""
    ancho, alto, off = medir(texto, f, tracking)
    x, y = xy
    if ancla == "c":
        x -= ancho / 2
    elif ancla == "r":
        x -= ancho
    y_dibujo = y - off
    if not tracking:
        dibujo.text((x, y_dibujo), texto, font=f, fill=color)
    else:
        extra = tracking * f.size
        cx = x
        for c in texto:
            dibujo.text((cx, y_dibujo), c, font=f, fill=color)
            cx += f.getlength(c) + extra
    return int(x), int(y), int(x + ancho), int(y + alto)
