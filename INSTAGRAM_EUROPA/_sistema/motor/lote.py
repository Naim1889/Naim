"""Produce un lote completo a partir de su guion JSON (_sistema/lotes/<lote>.json).

Uso:  python3 lote.py ../lotes/20261214_Barcelona.json

Guion:
{
  "lote": "20261214_Barcelona", "ciudad": "Barcelona", "look": "mediterraneo",
  "fotos": { "a": {"archivo": "IMG_0001.HEIC", "ajustes": {...}}, ... },
  "historias": [ {"layout": "portada", "fotos": ["a"], "texto": {...}, "params": {...}}, ... ],
  "publicaciones": [ {"foto": "a", "foco": [0.5, 0.5]} ]
}
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from comun import (EDITADAS, EXPORTACIONES, HISTORIAS, ORIGINALES, PUBLICACIONES, a_imagen, cargar, fuente,
                   guardar_jpeg, sha256)
from layouts import LAYOUTS, componer
from qa import revisar
from revelado import acabado, cargar_look, encuadrar, fusionar, redimensionar, revelar


def ejecutar(guion_ruta: Path):
    g = json.loads(guion_ruta.read_text(encoding="utf-8"))
    lote, ciudad = g["lote"], g["ciudad"]
    salida = EXPORTACIONES / lote
    looks = {}

    # 1. Revelado
    reveladas, parametros = {}, {}
    for clave, f in g["fotos"].items():
        carpeta = ORIGINALES / f.get("ciudad", ciudad)
        ruta = carpeta / f["archivo"]
        reg_path = carpeta / "_registro.json"
        registro = json.loads(reg_path.read_text()) if reg_path.exists() else {}
        antes = sha256(ruta)
        img, _ = cargar(ruta)
        nombre_look = f.get("look", g.get("look"))
        if nombre_look not in looks:
            looks[nombre_look] = cargar_look(nombre_look)
        p = fusionar(looks[nombre_look], f.get("ajustes", {}))
        img, info = revelar(img, p)
        reveladas[clave] = img
        parametros[clave] = {"archivo": f["archivo"], "parametros": p, "geometria": info}
        assert sha256(ruta) == antes, "El original cambió: abortando"
        if registro.get(f["archivo"], {}).get("sha256") not in (None, antes):
            raise RuntimeError(f"Checksum distinto al registrado: {f['archivo']}")
        # foto editada a resolución completa (lado largo máx. 4096)
        h, w = img.shape[:2]
        esc = min(1.0, 4096 / max(h, w))
        final = redimensionar(img, int(w * esc), int(h * esc)) if esc < 1 else img
        final = acabado(final, {**p, "nitidez": p.get("nitidez", 0.35) * 0.6})
        nombre = f"{lote}_{clave}_{Path(f['archivo']).stem}.jpg"
        guardar_jpeg(a_imagen(final), EDITADAS / lote / nombre, 94)
        guardar_jpeg(a_imagen(final), salida / "editadas" / nombre, 94)

    # 2. Historias
    rutas, informes = [], []
    for i, hst in enumerate(g["historias"], 1):
        fotos = [reveladas[k] for k in hst["fotos"]]
        canvas, bloques = LAYOUTS[hst["layout"]](fotos, hst.get("texto"), hst.get("params", {}))
        grano_f = max(parametros[k]["parametros"].get("grano", 0) for k in hst["fotos"])
        canvas = acabado(canvas, {"nitidez": hst.get("params", {}).get("nitidez", 0.4), "grano": grano_f})
        im, cajas, inf = componer(canvas, bloques)
        nombre = f"{i:02d}_{hst['layout']}.jpg"
        ruta = guardar_jpeg(im, salida / "historias" / nombre)
        guardar_jpeg(im, HISTORIAS / ciudad / lote / nombre)
        qa = revisar(ruta, cajas, inf)
        informes.append({"n": i, "layout": hst["layout"], "fotos": hst["fotos"], "texto": inf, "qa": qa})
        rutas.append(ruta)
        print(f"{nombre}: {'OK' if qa['ok'] else 'REVISAR'}  {qa['problemas'] or ''}")

    # 3. Publicaciones de feed 4:5
    for pub in g.get("publicaciones", []):
        img = encuadrar(reveladas[pub["foto"]], 1080, 1350, pub.get("foco", (0.5, 0.5)), pub.get("zoom", 1.0))
        img = acabado(img, {"nitidez": 0.4, "grano": parametros[pub["foto"]]["parametros"].get("grano", 0)})
        nombre = f"{lote}_feed_{pub['foto']}.jpg"
        guardar_jpeg(a_imagen(img), PUBLICACIONES / lote / nombre)
        guardar_jpeg(a_imagen(img), salida / "feed" / nombre)

    # 4. Hoja de secuencia y registro
    secuencia(rutas, salida / "00_secuencia.jpg")
    (salida / "parametros.json").write_text(json.dumps({"parametros": parametros, "historias": informes},
                                                       indent=1, ensure_ascii=False, default=str))
    print(f"\nListo: {salida}")
    return salida


def secuencia(rutas, destino, por_fila=4):
    tw, th, pad = 360, 640, 24
    filas = (len(rutas) + por_fila - 1) // por_fila
    hoja = Image.new("RGB", (por_fila * (tw + pad) + pad, filas * (th + 60 + pad) + pad), (236, 233, 226))
    d = ImageDraw.Draw(hoja)
    f = fuente("sans-medium", 22)
    for i, r in enumerate(rutas):
        x, y = pad + (i % por_fila) * (tw + pad), pad + (i // por_fila) * (th + 60 + pad)
        with Image.open(r) as im:
            hoja.paste(im.resize((tw, th), Image.LANCZOS), (x, y))
        d.text((x, y + th + 14), f"{i + 1:02d}", font=f, fill=(30, 30, 30))
    guardar_jpeg(hoja, destino, 88)


if __name__ == "__main__":
    ejecutar(Path(sys.argv[1]).resolve())
