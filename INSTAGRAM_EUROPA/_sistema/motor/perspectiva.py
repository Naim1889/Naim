"""Detección y corrección de verticales convergentes y horizonte inclinado (arquitectura).

Se detectan segmentos casi verticales, se estima su punto de fuga y se aplica una
homografía que los vuelve paralelos. La fuerza por defecto (~0.8) deja una mínima
convergencia, que es lo que hace un fotógrafo de arquitectura para que no parezca
artificial. Nunca se deforma el contenido más allá de la geometría de cámara.
"""
from __future__ import annotations

import cv2
import numpy as np


def _segmentos(img: np.ndarray, max_lado: int = 1400):
    h, w = img.shape[:2]
    esc = max_lado / max(h, w)
    peq = cv2.resize(img, (int(w * esc), int(h * esc)), interpolation=cv2.INTER_AREA)
    gris = cv2.cvtColor((np.clip(peq, 0, 1) * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)
    gris = cv2.GaussianBlur(gris, (3, 3), 0)
    bordes = cv2.Canny(gris, 60, 160)
    lsd = cv2.HoughLinesP(bordes, 1, np.pi / 720, threshold=60,
                          minLineLength=int(0.08 * max(peq.shape[:2])), maxLineGap=6)
    if lsd is None:
        return np.empty((0, 4)), esc
    return lsd.reshape(-1, 4).astype(np.float32) / esc, esc


def analizar(img: np.ndarray) -> dict:
    """Mide inclinación (grados) y convergencia de verticales. No modifica nada."""
    seg, _ = _segmentos(img)
    h, w = img.shape[:2]
    if len(seg) == 0:
        return {"lineas_verticales": 0}
    dx, dy = seg[:, 2] - seg[:, 0], seg[:, 3] - seg[:, 1]
    ang = np.degrees(np.arctan2(dx, dy))  # 0 = vertical
    ang = (ang + 90) % 180 - 90
    largo = np.hypot(dx, dy)
    vert = np.abs(ang) < 20
    info = {"lineas_verticales": int(vert.sum())}
    if vert.sum() < 6:
        return info
    s, a, l = seg[vert], ang[vert], largo[vert]
    xm = (s[:, 0] + s[:, 2]) / 2
    # inclinación global: líneas cercanas al centro horizontal
    centro = np.abs(xm - w / 2) < w * 0.25
    if centro.sum() >= 3:
        info["inclinacion"] = round(float(np.average(a[centro], weights=l[centro])), 2)
    # convergencia: pendiente ángulo vs posición x (grados de diferencia entre bordes)
    A = np.vstack([xm / w - 0.5, np.ones_like(xm)]).T
    coef, *_ = np.linalg.lstsq(A * l[:, None], a * l, rcond=None)
    info["convergencia"] = round(float(coef[0]), 2)
    return info


def _punto_fuga(seg: np.ndarray, pesos: np.ndarray):
    # Cada recta en forma a*x + b*y = c; mínimos cuadrados ponderados
    x1, y1, x2, y2 = seg.T
    a, b = y2 - y1, x1 - x2
    n = np.hypot(a, b)
    a, b = a / n, b / n
    c = a * x1 + b * y1
    A = np.vstack([a, b]).T * pesos[:, None]
    p, *_ = np.linalg.lstsq(A, c * pesos, rcond=None)
    return p


def corregir_verticales(img: np.ndarray, fuerza: float = 0.8):
    h, w = img.shape[:2]
    seg, _ = _segmentos(img)
    info = {"aplicado": False}
    if len(seg) < 6:
        info["motivo"] = "pocas líneas verticales"
        return img, info
    dx, dy = seg[:, 2] - seg[:, 0], seg[:, 3] - seg[:, 1]
    ang = (np.degrees(np.arctan2(dx, dy)) + 90) % 180 - 90
    vert = np.abs(ang) < 15
    if vert.sum() < 6:
        info["motivo"] = "pocas líneas verticales"
        return img, info
    s = seg[vert]
    largo = np.hypot(dx[vert], dy[vert])
    vx, vy = _punto_fuga(s, largo)
    # Si el punto de fuga está muy lejos, las líneas ya son paralelas
    if not np.isfinite(vy) or abs(vy - h / 2) > h * 30:
        info["motivo"] = "verticales ya paralelas"
        return img, info
    # Distancia efectiva atenuada por la fuerza (fuerza 1 = paralelas)
    d = vy - h / 2
    d_obj = d / max(1 - fuerza, 1e-3) if fuerza < 1 else np.inf

    def x_en(y, x_ref, y_ref, vx_, vy_):
        if not np.isfinite(vy_):
            return x_ref
        return x_ref + (vx_ - x_ref) * (y - y_ref) / (vy_ - y_ref)

    vy_obj = h / 2 + d_obj
    if vy < 0:  # cámara hacia arriba: arriba se estrecha
        xa0, xa1 = x_en(0, 0, h, vx, vy), x_en(0, w, h, vx, vy)
        xb0, xb1 = x_en(0, 0, h, vx, vy_obj), x_en(0, w, h, vx, vy_obj)
        src = np.float32([[xa0, 0], [xa1, 0], [w, h], [0, h]])
        dst = np.float32([[xb0, 0], [xb1, 0], [w, h], [0, h]])
    else:  # cámara hacia abajo: abajo se estrecha
        xa0, xa1 = x_en(h, 0, 0, vx, vy), x_en(h, w, 0, vx, vy)
        xb0, xb1 = x_en(h, 0, 0, vx, vy_obj), x_en(h, w, 0, vx, vy_obj)
        src = np.float32([[0, 0], [w, 0], [xa1, h], [xa0, h]])
        dst = np.float32([[0, 0], [w, 0], [xb1, h], [xb0, h]])
    borde = xa0
    angulo_corregido = float(np.degrees(np.arctan2(abs(borde), h)))
    if angulo_corregido > 12:
        info["motivo"] = f"convergencia excesiva ({angulo_corregido:.1f}°): corregir rompería la imagen"
        return img, info
    M = cv2.getPerspectiveTransform(src, dst)
    out = cv2.warpPerspective(img, M, (w, h), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    # Recortar la franja donde la homografía usaría borde replicado
    esquinas = cv2.perspectiveTransform(np.float32([[[0, 0]], [[w, 0]], [[w, h]], [[0, h]]]), M)[:, 0, :]
    x0 = int(np.ceil(max(0, esquinas[0, 0], esquinas[3, 0])))
    x1 = int(np.floor(min(w, esquinas[1, 0], esquinas[2, 0])))
    y0 = int(np.ceil(max(0, esquinas[0, 1], esquinas[1, 1])))
    y1 = int(np.floor(min(h, esquinas[2, 1], esquinas[3, 1])))
    out = out[y0:y1, x0:x1]
    # Compensación de altura: la corrección "achata" la imagen; estirar levemente en vertical
    compensacion = 1 + min(angulo_corregido, 12) * 0.004 * fuerza
    if compensacion > 1.001:
        hh, ww = out.shape[:2]
        out = cv2.resize(out, (ww, int(hh * compensacion)), interpolation=cv2.INTER_LANCZOS4)
    info.update(aplicado=True, fuerza=fuerza, convergencia_grados=round(angulo_corregido, 2),
                recorte_px=[x0, y0, w - x1, h - y1])
    return out, info
