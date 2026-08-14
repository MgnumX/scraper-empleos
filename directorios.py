#!/usr/bin/env python3
"""
directorios.py — Extrae el listado de agencias de los gremios regionales (coste $0).

Fuentes:
  - Clúster de Comunicación de Galicia: API REST de WordPress (/gl/wp-json/wp/v2/directorio)
  - ComunitAD (Valencia): por localizar URL del listado
  - APECOM (Málaga): dominio por confirmar; sustituto Málaga TechPark

Salida: cluster_galicia_agencias.json (ya guardado) o --salida.
Uso:
  python3 directorios.py --salida agencias_galicia.json
"""

import argparse
import html
import json
import re
import sys
import urllib.request

CLUSTER_API = "https://www.clustercomunicacion.gal/gl/wp-json/wp/v2/directorio"


def get_json(url: str) -> list:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return json.load(urllib.request.urlopen(req, timeout=20))


def cluster_galicia() -> list[dict]:
    out, page = [], 1
    while page <= 5:
        d = get_json(f"{CLUSTER_API}?per_page=100&page={page}")
        if not d:
            break
        for a in d:
            nombre = a["title"]["rendered"]
            content = html.unescape(a.get("content", {}).get("rendered") or "")
            m = re.search(r'href="(https?://[^"]+)"', content)
            out.append({"nombre": nombre, "web": m.group(1) if m else "", "fuente": "cluster-galicia"})
        if len(d) < 100:
            break
        page += 1
    return out


COMUNITAD_URL = "https://www.comunitad.com/asociados/empresas"


def comunitad_valencia() -> list[dict]:
    """Extrae las agencias de ComunitAD (Valencia) del HTML de su listado."""
    req = urllib.request.Request(COMUNITAD_URL, headers={"User-Agent": "Mozilla/5.0"})
    h = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
    out = []
    for b in re.split(r"gdlr-core-portfolio-modern", h)[1:]:
        title = re.search(r"gdlr-core-portfolio-title[^>]*>(.*?)<", b, re.S)
        link = re.search(r'href="([^"]+)"', b)
        nombre = html.unescape(re.sub(r"<[^>]+>", "", title.group(1))).strip() if title else ""
        if nombre:
            out.append({"nombre": nombre, "web": link.group(1) if link else "", "fuente": "comunitad-valencia"})
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description="Extrae agencias de los gremios regionales (gratis)")
    p.add_argument("--salida", default="agencias_galicia.json")
    args = p.parse_args(argv)

    gal = cluster_galicia()
    val = comunitad_valencia()
    todas = gal + val
    with open(args.salida, "w", encoding="utf-8") as fh:
        json.dump(todas, fh, ensure_ascii=False, indent=2)
    print(f"Clúster de Galicia: {len(gal)} + ComunitAD Valencia: {len(val)} -> {args.salida}")


if __name__ == "__main__":
    sys.exit(main())
