"""Ingesta y análisis de un lote nuevo.

Uso:  python3 ingesta.py <carpeta_o_archivos...> --ciudad Barcelona

1. Copia cada foto a 00_ORIGINALES/<Ciudad>/ (nunca sobrescribe; si ya existe idéntica, la omite).
2. Registra checksum SHA-256 y EXIF en 00_ORIGINALES/<Ciudad>/_registro.json.
3. Calcula métricas técnicas y genera una hoja de contacto numerada en _trabajo/<Ciudad>/
   para la selección (que hace el director creativo mirando las fotos, no un algoritmo).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from comun import EXTENSIONES, ORIGINALES, TRABAJO, a_imagen, cargar, fuente, luminancia, sha256
from perspectiva import analizar as analizar_geometria


def metricas(img: np.ndarray) -> dict:
    h, w = img.shape[:2]
    esc = 1200 / max(h, w)
    peq = cv2.resize(img, (int(w * esc), int(h * esc)), interpolation=cv2.INTER_AREA)
    L = luminancia(peq)
    gris = (L * 255).astype(np.uint8)
    lab = cv2.cvtColor(peq, cv2.COLOR_RGB2LAB)
    return {
        "luminancia_media": round(float(L.mean()), 3),
        "percentiles_L": [round(float(x), 3) for x in np.percentile(L, [1, 50, 99])],
        "altas_quemadas_%": round(float((peq.max(-1) > 0.985).mean() * 100), 2),
        "sombras_empastadas_%": round(float((peq.max(-1) < 0.02).mean() * 100), 2),
        "dominante_ab": [round(float(np.median(lab[..., 1])), 1), round(float(np.median(lab[..., 2])), 1)],
        "nitidez": round(float(cv2.Laplacian(gris, cv2.CV_32F).var()), 1),
        "huella": cv2.resize(gris, (16, 16), interpolation=cv2.INTER_AREA).flatten().tolist(),
        **analizar_geometria(img),
    }


def casi_iguales(registros: dict, umbral: float = 6.0) -> list:
    nombres = list(registros)
    grupos = []
    for i, a in enumerate(nombres):
        for b in nombres[i + 1 :]:
            ha, hb = np.array(registros[a]["metricas"]["huella"]), np.array(registros[b]["metricas"]["huella"])
            if np.abs(ha - hb).mean() < umbral:
                grupos.append((a, b))
    return grupos


def hoja_contacto(entradas: list[tuple[str, np.ndarray]], destino: Path, columnas: int = 4, lado: int = 420):
    filas = (len(entradas) + columnas - 1) // columnas
    pad, rotulo = 16, 34
    hoja = Image.new("RGB", (columnas * (lado + pad) + pad, filas * (lado + rotulo + pad) + pad), (236, 233, 226))
    d = ImageDraw.Draw(hoja)
    f = fuente("sans-medium", 18)
    for i, (nombre, img) in enumerate(entradas):
        h, w = img.shape[:2]
        esc = lado / max(h, w)
        mini = a_imagen(cv2.resize(img, (max(1, int(w * esc)), max(1, int(h * esc))), interpolation=cv2.INTER_AREA))
        x = pad + (i % columnas) * (lado + pad)
        y = pad + (i // columnas) * (lado + rotulo + pad)
        hoja.paste(mini, (x + (lado - mini.width) // 2, y + (lado - mini.height) // 2))
        d.text((x, y + lado + 6), f"{i + 1:02d}  {nombre[:34]}", font=f, fill=(40, 40, 40))
    destino.parent.mkdir(parents=True, exist_ok=True)
    hoja.save(destino, quality=88)
    return destino


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("entradas", nargs="+")
    ap.add_argument("--ciudad", required=True)
    a = ap.parse_args(argv)

    carpeta = ORIGINALES / a.ciudad
    carpeta.mkdir(parents=True, exist_ok=True)
    reg_ruta = carpeta / "_registro.json"
    registro = json.loads(reg_ruta.read_text()) if reg_ruta.exists() else {}

    archivos = []
    for e in a.entradas:
        p = Path(e)
        archivos += sorted(x for x in p.rglob("*") if x.suffix.lower() in EXTENSIONES) if p.is_dir() else [p]

    nuevos = []
    for src in archivos:
        if src.resolve().parent == carpeta.resolve():
            dst = src  # ya está en originales
        else:
            dst = carpeta / src.name
            if dst.exists() and sha256(dst) != sha256(src):
                dst = carpeta / f"{src.stem}_{sha256(src)[:6]}{src.suffix}"
            if not dst.exists():
                shutil.copy2(src, dst)
        if dst.name in registro:
            continue
        try:
            img, meta = cargar(dst)
        except Exception as ex:  # noqa: BLE001
            print(f"!! No se pudo abrir {dst.name}: {ex}", file=sys.stderr)
            continue
        registro[dst.name] = {"sha256": sha256(dst), "exif": meta, "metricas": metricas(img)}
        nuevos.append(dst.name)
        print(f"ok  {dst.name}  {meta.get('fecha', 's/fecha')}  {meta['ancho']}x{meta['alto']}  {meta['perfil_color']}")

    reg_ruta.write_text(json.dumps(registro, indent=1, ensure_ascii=False))
    # hoja de contacto de todo lo registrado en la ciudad, en orden cronológico
    orden = sorted(registro, key=lambda n: registro[n]["exif"].get("fecha", n))
    entradas = []
    for n in orden:
        img, _ = cargar(carpeta / n)
        entradas.append((n, img))
    hoja = hoja_contacto(entradas, TRABAJO / a.ciudad / "hoja_originales.jpg")
    indice = {f"{i + 1:02d}": n for i, n in enumerate(orden)}
    (TRABAJO / a.ciudad / "indice.json").write_text(json.dumps(indice, indent=1, ensure_ascii=False))
    print(f"\n{len(nuevos)} nuevas · {len(registro)} en total · hoja: {hoja}")
    for x, y in casi_iguales(registro):
        print(f"   casi iguales: {x} ~ {y}")


if __name__ == "__main__":
    main()
