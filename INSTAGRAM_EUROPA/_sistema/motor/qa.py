"""Control de calidad automático de cada historia exportada."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms

from comun import H, SEGURA_INF, SEGURA_LAT, SEGURA_SUP, W


def revisar(ruta: Path, cajas_texto: list, informe_texto: list) -> dict:
    problemas = []
    with Image.open(ruta) as im:
        if im.size != (W, H):
            problemas.append(f"tamaño {im.size} ≠ {W}x{H}")
        if im.mode != "RGB":
            problemas.append(f"modo {im.mode}")
        icc = im.info.get("icc_profile")
        desc = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc))) if icc else ""
        if "sRGB" not in desc:
            problemas.append("sin perfil sRGB")
        arr = np.asarray(im).astype(np.int16)
    for x0, y0, x1, y1 in cajas_texto:
        if y0 < SEGURA_SUP or y1 > SEGURA_INF or x0 < SEGURA_LAT or x1 > W - SEGURA_LAT:
            problemas.append(f"texto fuera de zona segura {x0, y0, x1, y1}")
    for t in informe_texto:
        if t["contraste"] < 4.5:
            problemas.append(f"contraste bajo {t['contraste']} en «{t['texto']}»")
    # banding: niveles de gris muy escasos en zonas lisas grandes
    if len(np.unique(arr[::8, ::8].reshape(-1, 3), axis=0)) < 200:
        problemas.append("posible posterización")
    peso = ruta.stat().st_size / 1e6
    if peso > 8:
        problemas.append(f"archivo pesado {peso:.1f} MB")
    return {"ok": not problemas, "problemas": problemas, "mb": round(peso, 2)}
