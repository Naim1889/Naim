"""Composiciones editoriales para historias 1080x1920.

Cada layout recibe fotos ya reveladas (float sRGB) y textos, y devuelve el lienzo
(float) más bloques de texto. `componer()` decide color del texto según la foto real,
añade un degradado discreto solo si hace falta para la legibilidad, y dibuja.

Layouts:
  completa  foto a sangre, texto opcional mínimo
  portada   foto a sangre + nombre de ciudad en serif + coordenadas
  editorial foto con passe-partout y pie de foto tipo revista
  diptico   dos fotos asimétricas + bloque de texto
  rejilla   3 o 4 detalles con aire entre ellas
  revista   foto pequeña con mucho espacio negativo
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import ImageDraw

from comun import (H, PAPEL, SEGURA_INF, SEGURA_LAT, SEGURA_SUP, TINTA, W, a_imagen, escribir, fuente,
                   luminancia, medir)
from revelado import encuadrar

M = SEGURA_LAT  # margen lateral


# ------------------------------------------------------------------ utilidades
def color_fondo(img: np.ndarray, modo: str = "claro") -> tuple[int, int, int]:
    """Fondo derivado de la foto: su tono medio, muy desaturado, claro u oscuro."""
    if modo in ("papel", None):
        return PAPEL
    if modo == "tinta":
        return TINTA
    peq = cv2.resize(img, (64, 64), interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(peq.astype(np.float32), cv2.COLOR_RGB2LAB).reshape(-1, 3)
    L, a, b = np.median(lab, 0)
    k = 0.10
    L = 93 if modo == "claro" else 11
    lab_px = np.float32([[[L, a * k, b * k]]])
    rgb = cv2.cvtColor(lab_px, cv2.COLOR_LAB2RGB)[0, 0]
    return tuple(int(round(np.clip(c, 0, 1) * 255)) for c in rgb)


def lienzo(color) -> np.ndarray:
    return np.ones((H, W, 3), np.float32) * (np.array(color, np.float32) / 255)


def pegar(canvas, img, x, y, w, h, foco=(0.5, 0.5), zoom=1.0):
    canvas[y : y + h, x : x + w] = encuadrar(img, w, h, foco, zoom)


def _rel_lum(rgb255):
    c = np.array(rgb255, np.float32) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return float(c @ np.array([0.2126, 0.7152, 0.0722]))


def contraste(l1, l2):
    a, b = max(l1, l2), min(l1, l2)
    return (a + 0.05) / (b + 0.05)


def bloque(lineas, x, y, ancla="l", sobre_foto=True, color=None):
    """lineas: lista de dicts {texto, f (nombre), tam, peso, tracking, espacio_antes}."""
    return {"lineas": lineas, "x": x, "y": y, "ancla": ancla, "sobre_foto": sobre_foto, "color": color}


def L(texto, f="sans-medium", tam=24, peso=None, tracking=0.0, antes=0):
    return {"texto": texto, "f": f, "tam": tam, "peso": peso, "tracking": tracking, "antes": antes}


def _medir_bloque(b):
    y = b["y"]
    cajas = []
    for ln in b["lineas"]:
        y += ln["antes"]
        f = fuente(ln["f"], ln["tam"], ln["peso"])
        ancho, alto, _ = medir(ln["texto"], f, ln["tracking"])
        x = b["x"] - (ancho / 2 if b["ancla"] == "c" else ancho if b["ancla"] == "r" else 0)
        cajas.append((int(x), int(y), int(x + ancho), int(y + alto)))
        y += alto
    x0 = min(c[0] for c in cajas); x1 = max(c[2] for c in cajas)
    return cajas, (x0, b["y"], x1, cajas[-1][3])


def _velo(canvas, caja, oscuro: bool, fuerza: float):
    """Degradado vertical suave a todo el ancho detrás del texto (no un recuadro)."""
    x0, y0, x1, y1 = caja
    pad = 220
    ys = np.arange(H, dtype=np.float32)
    centro0, centro1 = y0 - 40, y1 + 40
    d = np.where(ys < centro0, (centro0 - ys) / pad, np.where(ys > centro1, (ys - centro1) / pad, 0))
    alpha = (np.clip(1 - d, 0, 1) ** 2 * fuerza)[:, None, None]
    objetivo = 0.0 if oscuro else 1.0
    canvas[:] = canvas * (1 - alpha) + objetivo * alpha


def componer(canvas: np.ndarray, bloques: list, grano_fuerza: float = 0.0):
    """Elige color de texto, añade velo si es necesario, dibuja. Devuelve (PIL, cajas, informe)."""
    informe = []
    plan = []
    for b in bloques:
        cajas, total = _medir_bloque(b)
        x0, y0, x1, y1 = total
        region = canvas[max(y0 - 6, 0) : y1 + 6, max(x0 - 6, 0) : x1 + 6]
        Lr = a_lin(region)
        claro_peor, oscuro_peor = np.percentile(Lr, 88), np.percentile(Lr, 12)
        c_papel = contraste(_rel_lum(PAPEL), claro_peor)
        c_tinta = contraste(_rel_lum(TINTA), oscuro_peor)
        color = b["color"]
        if color is None:
            color = PAPEL if c_papel >= c_tinta else TINTA
        c = c_papel if color == PAPEL else c_tinta if color == TINTA else contraste(_rel_lum(color), claro_peor)
        velo = 0.0
        if b["sobre_foto"] and c < 4.5:
            for velo in np.arange(0.05, 0.56, 0.05):
                tmp = canvas.copy()
                _velo(tmp, total, color == PAPEL, velo)
                reg = a_lin(tmp[max(y0 - 6, 0) : y1 + 6, max(x0 - 6, 0) : x1 + 6])
                lum = np.percentile(reg, 88) if color == PAPEL else np.percentile(reg, 12)
                c = contraste(_rel_lum(color), lum)
                if c >= 4.5:
                    break
            _velo(canvas, total, color == PAPEL, velo)
        plan.append((b, cajas, color))
        informe.append({"texto": " / ".join(l["texto"] for l in b["lineas"]), "contraste": round(c, 2),
                        "velo": round(float(velo), 2), "caja": total})
    im = a_imagen(canvas)
    d = ImageDraw.Draw(im)
    todas = []
    for b, cajas, color in plan:
        for ln, caja in zip(b["lineas"], cajas):
            f = fuente(ln["f"], ln["tam"], ln["peso"])
            todas.append(escribir(d, (caja[0], caja[1]), ln["texto"], f, color, ln["tracking"], "l"))
    return im, todas, informe


def a_lin(region):
    return np.where(region <= 0.04045, region / 12.92, ((region + 0.055) / 1.055) ** 2.4) @ np.float32(
        [0.2126, 0.7152, 0.0722])


# ------------------------------------------------------------------ textos estándar
def _pie(t: dict, x, y, ancla="l", sobre_foto=True, escala=1.0, color=None):
    """Pie editorial: título en serif + línea pequeña en Inter mayúsculas."""
    lineas = []
    if t.get("titulo"):
        lineas.append(L(t["titulo"], t.get("fuente_titulo", "serif-italica"), int(58 * escala), "regular", 0.0))
    if t.get("sub"):
        lineas.append(L(t["sub"].upper(), "sans-medium", max(18, int(21 * escala)), None, 0.2, antes=int(26 * escala) if lineas else 0))
    return bloque(lineas, x, y, ancla, sobre_foto, color) if lineas else None


# ------------------------------------------------------------------ layouts
def completa(fotos, t, p):
    c = lienzo(PAPEL)
    pegar(c, fotos[0], 0, 0, W, H, p.get("foco", (0.5, 0.5)), p.get("zoom", 1.0))
    bloques = []
    if t:
        pos = p.get("texto_pos", "inferior")
        y = SEGURA_SUP + 60 if pos == "superior" else SEGURA_INF - 150
        b = _pie(t, M + 16, y, "l", True, 0.9)
        if b:
            bloques.append(b)
    return c, bloques


def portada(fotos, t, p):
    c = lienzo(PAPEL)
    pegar(c, fotos[0], 0, 0, W, H, p.get("foco", (0.5, 0.5)), p.get("zoom", 1.0))
    pos = p.get("texto_pos", "inferior")
    lineas = [L(t["ciudad"], "serif", t.get("tam", 150), "light", 0.01)]
    if t.get("sub"):
        lineas.append(L(t["sub"].upper(), "sans-medium", 21, None, 0.28, antes=34))
    alto_aprox = int(t.get("tam", 150) * 0.68) + (60 if t.get("sub") else 0)
    y = {"superior": SEGURA_SUP + 70, "centro": H // 2 - alto_aprox // 2}.get(pos, SEGURA_INF - 60 - alto_aprox)
    ancla = p.get("alinear", "c")
    x = {"c": W // 2, "r": W - M - 16}.get(ancla, M + 16)
    return c, [bloque(lineas, x, y, ancla, True)]


def editorial(fotos, t, p):
    fondo = color_fondo(fotos[0], p.get("fondo", "claro"))
    c = lienzo(fondo)
    aspecto = p.get("aspecto", 4 / 5)
    mx = p.get("margen", 96)
    w = W - 2 * mx
    h = int(w / aspecto)
    y = p.get("y", 300)
    pegar(c, fotos[0], mx, y, w, h, p.get("foco", (0.5, 0.5)), p.get("zoom", 1.0))
    bloques = []
    b = _pie(t or {}, mx, y + h + 56, "l", False, 0.85)
    if b:
        bloques.append(b)
    return c, bloques


def diptico(fotos, t, p):
    fondo = color_fondo(fotos[0], p.get("fondo", "claro"))
    c = lienzo(fondo)
    focos = p.get("focos", [(0.5, 0.5), (0.5, 0.5)])
    # A: grande arriba a la izquierda · B: abajo a la derecha · texto en el hueco
    pegar(c, fotos[0], M, 270, 660, 825, focos[0])
    pegar(c, fotos[1], W - M - 560, 1125, 560, 700, focos[1])
    bloques = []
    b = _pie(t or {}, M, 1170, "l", False, 0.75)
    if b:
        bloques.append(b)
    return c, bloques


def rejilla(fotos, t, p):
    fondo = color_fondo(fotos[0], p.get("fondo", "claro"))
    c = lienzo(fondo)
    g = p.get("separacion", 14)
    focos = p.get("focos", [(0.5, 0.5)] * len(fotos))
    ancho = W - 2 * M
    mitad = (ancho - g) // 2
    y0 = 330
    if len(fotos) == 3:
        pegar(c, fotos[0], M, y0, ancho, 640, focos[0])
        pegar(c, fotos[1], M, y0 + 640 + g, mitad, 600, focos[1])
        pegar(c, fotos[2], M + mitad + g, y0 + 640 + g, mitad, 600, focos[2])
    elif len(fotos) == 4:
        alto = 590
        for i, f in enumerate(fotos):
            pegar(c, f, M + (i % 2) * (mitad + g), y0 + (i // 2) * (alto + g), mitad, alto, focos[i])
    else:
        raise ValueError("rejilla admite 3 o 4 fotos")
    bloques = []
    if t and t.get("sub"):
        bloques.append(bloque([L(t["sub"].upper(), "sans-medium", 20, None, 0.24)], M, SEGURA_SUP + 22, "l", False))
    return c, bloques


def revista(fotos, t, p):
    fondo = color_fondo(fotos[0], p.get("fondo", "claro"))
    c = lienzo(fondo)
    aspecto = p.get("aspecto", 4 / 5)
    w = p.get("ancho", 600)
    h = int(w / aspecto)
    y = p.get("y", 470)
    pegar(c, fotos[0], (W - w) // 2, y, w, h, p.get("foco", (0.5, 0.5)), p.get("zoom", 1.0))
    bloques = []
    b = _pie(t or {}, W // 2, y + h + 64, "c", False, 0.8)
    if b:
        bloques.append(b)
    return c, bloques


LAYOUTS = {f.__name__: f for f in (completa, portada, editorial, diptico, rejilla, revista)}
