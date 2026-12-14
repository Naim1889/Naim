"""Revelado no destructivo en coma flotante.

Cada foto se revela con un diccionario de parámetros (guardado junto al resultado).
Los "looks" de _sistema/looks/*.json aportan una base; cada foto ajusta encima.

Parámetros (todos opcionales, 0 = neutro):
  exposicion      EV (-2..+2)
  temperatura     -100 frío .. +100 cálido
  tinte           -100 verde .. +100 magenta
  wb_auto         0..1  mezcla hacia un balance neutro estimado en medios tonos
  contraste       -100..100 (curva en S suave alrededor de 0.45)
  luces           -100..100 (negativo recupera altas luces)
  sombras         -100..100 (positivo abre sombras)
  blancos/negros  -100..100 (puntos extremos)
  levantar_negros 0..0.08 (negro "película", sin lavar)
  vibrance        -100..100 (protege tonos de piel)
  saturacion      -100..100
  hsl             {"verdes": {"s": -20, "l": 0, "h": 0}, "azules": {...}, ...}
  split           {"sombras": [r,g,b], "luces": [r,g,b], "fuerza": 0..1}
  rotar           grados (positivo = antihorario)
  verticales      0..1 fuerza de corrección automática de líneas convergentes
  recorte         [x0, y0, x1, y1] normalizado, aplicado tras geometría
  claridad        -100..100 contraste local de medios tonos
  reducir_ruido   0..1
  grano           0..1
  nitidez         0..1 (nitidez de salida, se aplica al tamaño final)
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from comun import SISTEMA, a_gamma, a_lineal, luminancia
from perspectiva import corregir_verticales

LOOKS = SISTEMA / "looks"

BANDAS = {  # centro de tono en grados, ancho
    "rojos": (0, 30), "naranjas": (30, 25), "amarillos": (58, 25), "verdes": (115, 45),
    "aguas": (180, 30), "azules": (220, 35), "purpuras": (275, 35), "magentas": (320, 30),
}


def cargar_look(nombre: str | None) -> dict:
    if not nombre:
        return {}
    return json.loads((LOOKS / f"{nombre}.json").read_text(encoding="utf-8"))


def fusionar(look: dict, ajustes: dict) -> dict:
    p = dict(look)
    for k, v in ajustes.items():
        if k in ("hsl",) and k in p:
            hsl = {b: dict(x) for b, x in p["hsl"].items()}
            for banda, d in v.items():
                hsl.setdefault(banda, {}).update(d)
            p["hsl"] = hsl
        elif k in ("contraste", "vibrance", "saturacion", "luces", "sombras", "claridad", "temperatura", "tinte",
                   "blancos", "negros") and k in p and not k.startswith("_"):
            p[k] = p[k] + v  # los ajustes por foto se suman al look
        else:
            p[k] = v
    return p


# ------------------------------------------------------------------ operaciones
def _wb(img, temperatura, tinte, wb_auto):
    lin = a_lineal(img)
    mult = np.ones(3, np.float32)
    if wb_auto:
        L = luminancia(lin)
        m = (L > 0.05) & (L < 0.7)
        sat = img.max(-1) - img.min(-1)
        m &= sat < 0.35
        if m.sum() > 1000:
            medias = lin[m].mean(0)
            neutro = medias.mean() / np.maximum(medias, 1e-4)
            mult *= 1 + (neutro - 1) * wb_auto
    t, ti = temperatura / 100.0, tinte / 100.0
    mult *= np.array([1 + 0.12 * t, 1 - 0.06 * ti, 1 - 0.12 * t], np.float32)
    mult /= luminancia(mult[None, None, :])[0, 0]  # conservar luminancia
    return a_gamma(lin * mult)


def _exposicion(img, ev):
    return a_gamma(a_lineal(img) * (2.0 ** ev))


def _base_luminancia(L, sigma):
    return cv2.GaussianBlur(L, (0, 0), sigma)


def _tono(img, p):
    luces, sombras = p.get("luces", 0) / 100, p.get("sombras", 0) / 100
    blancos, negros = p.get("blancos", 0) / 100, p.get("negros", 0) / 100
    if not any((luces, sombras, blancos, negros)):
        return img
    L = luminancia(img)
    sigma = max(img.shape[:2]) / 120  # máscara suave: sin halos de HDR
    base = _base_luminancia(L, sigma)
    m_luces = np.clip((base - 0.5) / 0.5, 0, 1) ** 1.5
    m_sombras = np.clip((0.5 - base) / 0.5, 0, 1) ** 1.5
    delta = luces * 0.35 * m_luces + sombras * 0.35 * m_sombras
    nuevoL = L + delta * np.where(delta > 0, 1 - L, L)
    # puntos extremos
    nuevoL = nuevoL + blancos * 0.15 * np.clip((nuevoL - 0.7) / 0.3, 0, 1)
    nuevoL = nuevoL + negros * 0.12 * np.clip((0.3 - nuevoL) / 0.3, 0, 1)
    ratio = np.clip(nuevoL, 0, 1.2) / np.maximum(L, 1e-4)
    return img * ratio[..., None]


def _curva(img, contraste, levantar_negros):
    c = contraste / 100
    x = np.clip(img, 0, 1)
    if c:
        piv = 0.45
        # S suave tipo película: tangente hiperbólica normalizada
        k = 1 + 2.5 * abs(c)
        s = 0.5 * (np.tanh(k * (x - piv) * 2) / np.tanh(k) + 1)
        s0 = 0.5 * (np.tanh(k * (0 - piv) * 2) / np.tanh(k) + 1)
        s1 = 0.5 * (np.tanh(k * (1 - piv) * 2) / np.tanh(k) + 1)
        s = (s - s0) / (s1 - s0)
        x = x + (s - x) * (1 if c > 0 else -0.6) * min(abs(c) * 1.4, 1)
    if levantar_negros:
        x = levantar_negros + x * (1 - levantar_negros * 0.6)
    return x


def _claridad(img, cantidad):
    if not cantidad:
        return img
    L = luminancia(img)
    base = _base_luminancia(L, max(img.shape[:2]) / 200)
    detalle = L - base
    medios = 1 - np.abs(L - 0.5) * 2  # solo medios tonos
    nuevoL = L + detalle * (cantidad / 100) * 1.2 * np.clip(medios, 0, 1)
    return img * (np.clip(nuevoL, 0, 1.2) / np.maximum(L, 1e-4))[..., None]


def _color(img, p):
    vib, sat = p.get("vibrance", 0) / 100, p.get("saturacion", 0) / 100
    hsl = p.get("hsl") or {}
    if not (vib or sat or hsl):
        return img
    hsv = cv2.cvtColor(np.clip(img, 0, 1).astype(np.float32), cv2.COLOR_RGB2HSV)  # H 0..360
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    # protección de piel: tonos 5..45° con saturación moderada
    piel = np.exp(-(((h - 25) / 18) ** 2)) * np.clip(1 - np.abs(s - 0.35) / 0.35, 0, 1)
    if vib:
        s = s + vib * (1 - s) * s * 1.2 * (1 - 0.7 * piel)
    if sat:
        s = s * (1 + sat)
    dv = np.zeros_like(v)
    dh = np.zeros_like(h)
    for banda, ajuste in hsl.items():
        centro, ancho = BANDAS[banda]
        dist = np.abs(((h - centro + 180) % 360) - 180)
        peso = np.clip(1 - dist / ancho, 0, 1) ** 1.5 * np.clip(s * 3, 0, 1)
        s = s * (1 + ajuste.get("s", 0) / 100 * peso)
        dv += ajuste.get("l", 0) / 100 * 0.3 * peso
        dh += ajuste.get("h", 0) * peso
    hsv = np.stack([(h + dh) % 360, np.clip(s, 0, 1), np.clip(v * (1 + dv), 0, 1)], -1).astype(np.float32)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)


def _split(img, split):
    if not split:
        return img
    f = split.get("fuerza", 0.5)
    L = luminancia(img)[..., None]
    out = img
    if "sombras" in split:
        t = np.array(split["sombras"], np.float32) / 255 - 0.5
        out = out + t * 0.08 * f * np.clip(1 - L * 2, 0, 1)
    if "luces" in split:
        t = np.array(split["luces"], np.float32) / 255 - 0.5
        out = out + t * 0.08 * f * np.clip(L * 2 - 1, 0, 1)
    return out


def _ruido(img, fuerza):
    if not fuerza:
        return img
    u8 = (np.clip(img, 0, 1) * 255).astype(np.uint8)
    h = 3 + 7 * fuerza
    d = cv2.fastNlMeansDenoisingColored(u8, None, h * 0.6, h, 7, 21)
    return d.astype(np.float32) / 255


def _rotar(img, grados):
    if not grados:
        return img
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), grados, 1.0)
    rot = cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REFLECT)
    # recorte máximo sin bordes
    a = np.radians(abs(grados))
    lado_largo, lado_corto = max(w, h), min(w, h)
    if lado_corto <= 2 * np.sin(a) * np.cos(a) * lado_largo:
        x = 0.5 * lado_corto
        wr, hr = (x / np.sin(a), x / np.cos(a)) if w >= h else (x / np.cos(a), x / np.sin(a))
    else:
        c2 = np.cos(2 * a)
        wr, hr = (w * np.cos(a) - h * np.sin(a)) / c2, (h * np.cos(a) - w * np.sin(a)) / c2
    x0, y0 = int((w - wr) / 2) + 1, int((h - hr) / 2) + 1
    return rot[y0 : h - y0, x0 : w - x0]


def _recortar(img, rect):
    if not rect:
        return img
    h, w = img.shape[:2]
    x0, y0, x1, y1 = rect
    return img[int(y0 * h) : int(y1 * h), int(x0 * w) : int(x1 * w)]


def grano(img, fuerza, semilla=11):
    if not fuerza:
        return img
    h, w = img.shape[:2]
    rng = np.random.default_rng(semilla)
    g = rng.normal(0, 1, (h, w)).astype(np.float32)
    g = cv2.GaussianBlur(g, (0, 0), 0.7)
    L = luminancia(img)
    peso = 4 * L * (1 - L)  # más en medios tonos, como película
    return img + (g * 0.018 * fuerza * peso)[..., None]


def nitidez(img, cantidad, radio=0.8):
    if not cantidad:
        return img
    L = luminancia(img)
    base = cv2.GaussianBlur(L, (0, 0), radio)
    detalle = L - base
    detalle = np.clip(detalle, -0.08, 0.08)  # sin halos
    nuevoL = L + detalle * cantidad * 1.6
    return img * (np.clip(nuevoL, 0, 1.2) / np.maximum(L, 1e-4))[..., None]


# ------------------------------------------------------------------ revelado completo
def revelar(img: np.ndarray, p: dict) -> tuple[np.ndarray, dict]:
    """Aplica el revelado. Devuelve la imagen y un informe de lo aplicado (geometría incluida)."""
    informe = {}
    img = _ruido(img, p.get("reducir_ruido", 0))
    if p.get("verticales"):
        img, info = corregir_verticales(img, p["verticales"])
        informe["verticales"] = info
    img = _rotar(img, p.get("rotar", 0))
    img = _recortar(img, p.get("recorte"))
    img = _wb(img, p.get("temperatura", 0), p.get("tinte", 0), p.get("wb_auto", 0))
    if p.get("exposicion"):
        img = _exposicion(img, p["exposicion"])
    img = _tono(img, p)
    img = _claridad(img, p.get("claridad", 0))
    img = _curva(img, p.get("contraste", 0), p.get("levantar_negros", 0))
    img = _color(img, p)
    img = _split(img, p.get("split"))
    return np.clip(img, 0, 1).astype(np.float32), informe


def acabado(img: np.ndarray, p: dict) -> np.ndarray:
    """Pasos que dependen del tamaño final: nitidez de salida y grano."""
    img = nitidez(img, p.get("nitidez", 0.35))
    img = grano(img, p.get("grano", 0))
    return np.clip(img, 0, 1)


def redimensionar(img: np.ndarray, ancho: int, alto: int) -> np.ndarray:
    h, w = img.shape[:2]
    interp = cv2.INTER_AREA if ancho < w else cv2.INTER_LANCZOS4
    # reducción en luz lineal: evita oscurecer detalles finos
    lin = a_lineal(img)
    out = cv2.resize(lin, (ancho, alto), interpolation=interp)
    return a_gamma(np.clip(out, 0, None)).astype(np.float32)


def encuadrar(img: np.ndarray, ancho: int, alto: int, foco=(0.5, 0.5), zoom: float = 1.0) -> np.ndarray:
    """Recorta al aspecto pedido centrando en `foco` (x, y normalizados) y redimensiona."""
    h, w = img.shape[:2]
    objetivo = ancho / alto
    if w / h > objetivo:
        cw, ch = h * objetivo, h
    else:
        cw, ch = w, w / objetivo
    cw, ch = cw / zoom, ch / zoom
    cx = np.clip(foco[0] * w, cw / 2, w - cw / 2)
    cy = np.clip(foco[1] * h, ch / 2, h - ch / 2)
    x0, y0 = int(round(cx - cw / 2)), int(round(cy - ch / 2))
    recorte = img[y0 : y0 + int(round(ch)), x0 : x0 + int(round(cw))]
    return redimensionar(recorte, ancho, alto)
