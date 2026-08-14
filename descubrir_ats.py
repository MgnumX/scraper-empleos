#!/usr/bin/env python3
"""
descubrir_ats.py — Descubrimiento automático de cuentas ATS de agencias locales.

Proceso:
1. Seed de agencias de las 3 regiones (ComunitAD · APECOM Málaga · Clúster de Comunicación de Galicia).
2. Para cada agencia, genera 3 variantes de slug (mentadigital, menta-digital, menta).
3. Prueba cada variante contra Workable (API widget) y Teamtailor (subdominio).
4. Las que respondan 200 se registran en ats_empresas.json (persistente).

Uso:
  python3 descubrir_ats.py                 # probar el seed por defecto
  python3 descubrir_ats.py --archivo agencias_seed.json --salida ats_empresas.json

Formato de agencias_seed.json (por ciudad, cada entrada es un slug o nombre):
  {"valencia": ["mentadigital", "thetroop", ...],
   "malaga":   [...],
   "a-coruna": [...]}
"""

import argparse
import json
import os
import sys
import unicodedata

from base import new_session

SEED = [
    # Valencia (ComunitAD)
    {"nombre": "Menta Digital", "ciudad": "valencia", "slug_base": "mentadigital"},
    {"nombre": "The Troop", "ciudad": "valencia", "slug_base": "thetroop"},
    {"nombre": "Esparta Digital", "ciudad": "valencia", "slug_base": "espartadigital"},
    {"nombre": "Roashunter", "ciudad": "valencia", "slug_base": "roashunter"},
    {"nombre": "Digital Menta", "ciudad": "valencia", "slug_base": "digitalmenta"},
    {"nombre": "Capside", "ciudad": "valencia", "slug_base": "capside"},
    {"nombre": "Sino Agency", "ciudad": "valencia", "slug_base": "sino"},
    {"nombre": "Best Relations", "ciudad": "valencia", "slug_base": "bestrelations"},
    {"nombre": "Dos Agencia", "ciudad": "valencia", "slug_base": "dos"},
    {"nombre": "Arroba Comunicación", "ciudad": "valencia", "slug_base": "arroba"},
    # Málaga (APECOM / Málaga TechPark)
    {"nombre": "Coonic", "ciudad": "malaga", "slug_base": "coonic"},
    {"nombre": "Cuatrocento", "ciudad": "malaga", "slug_base": "cuatrocento"},
    {"nombre": "Narita Estudio", "ciudad": "malaga", "slug_base": "narita"},
    {"nombre": "Doctor Watson", "ciudad": "malaga", "slug_base": "doctorwatson"},
    {"nombre": "Ideanto", "ciudad": "malaga", "slug_base": "ideanto"},
    {"nombre": "Making Science", "ciudad": "malaga", "slug_base": "makingscience"},
    {"nombre": "Transmedia Comunicación", "ciudad": "malaga", "slug_base": "transmedia"},
    {"nombre": "Madia", "ciudad": "malaga", "slug_base": "madia"},
    {"nombre": "Fresh People", "ciudad": "malaga", "slug_base": "freshpeople"},
    {"nombre": "Netthink", "ciudad": "malaga", "slug_base": "netthink"},
    # A Coruña (Clúster de Comunicación de Galicia)
    {"nombre": "Bapho", "ciudad": "a-coruna", "slug_base": "bapho"},
    {"nombre": "Pim Pam", "ciudad": "a-coruna", "slug_base": "pimpam"},
    {"nombre": "Pixelarte", "ciudad": "a-coruna", "slug_base": "pixelarte"},
    {"nombre": "Año Cero", "ciudad": "a-coruna", "slug_base": "anoceero"},
    {"nombre": "Galega de Comunicación", "ciudad": "a-coruna", "slug_base": "galegacomunicacion"},
    {"nombre": "Imagina Marketing", "ciudad": "a-coruna", "slug_base": "imagina"},
    {"nombre": "Dinamo Comunicación", "ciudad": "a-coruna", "slug_base": "dinamo"},
    {"nombre": "KM Cero", "ciudad": "a-coruna", "slug_base": "kmcero"},
]


def slug_variantes(nombre: str, slug_base: str) -> list[str]:
    """3 variantes de slug: pegada, con guión y el nombre normalizado."""
    s = unicodedata.normalize("NFKD", slug_base or nombre)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = "".join(c for c in s if c.isalnum() or c in "-_ ")
    pegada = "".join(c for c in s if c.isalnum())
    guion = "-".join(c for c in s.split() if c.isalnum()) or "-".join(pegada)
    return list(dict.fromkeys([pegada, guion, s.replace(" ", "")]))


def probar_workable(session, slug: str) -> bool:
    url = f"https://apply.workable.com/api/v1/widget/accounts/{slug}"
    try:
        r = session.get(url, timeout=12)
        return r.status_code == 200
    except Exception:
        return False


def probar_teamtailor(session, slug: str) -> bool:
    url = f"https://{slug}.teamtailor.com/jobs"
    try:
        r = session.get(url, timeout=12)
        return r.status_code == 200
    except Exception:
        return False


def main(argv=None):
    p = argparse.ArgumentParser(description="Descubre cuentas ATS de agencias locales")
    p.add_argument("--archivo", default=None, help="JSON con seed: {\"valencia\": [\"slug\",...], \"malaga\": [...], \"a-coruna\": [...]} (o lista [{\"nombre\",\"ciudad\",\"slug_base\"}])")
    p.add_argument("--salida", default=None, help="Archivo de salida para las cuentas (def: ats_empresas.json)")
    p.add_argument("--solo-workable", action="store_true")
    p.add_argument("--solo-teamtailor", action="store_true")
    args = p.parse_args(argv)

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from ats_empresas import _registrar_cuenta

    seed = SEED
    # Default: agencias_seed.json (137 entradas curadas) cuando no se pasa --archivo
    default_seed = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agencias_seed.json")
    if args.archivo is None and os.path.exists(default_seed):
        with open(default_seed, encoding="utf-8") as fh:
            seed = json.load(fh)
    elif args.archivo and os.path.exists(args.archivo):
        with open(args.archivo, encoding="utf-8") as fh:
            seed = json.load(fh)

    # normalizar seed: dict por ciudad -> lista de {nombre, ciudad, slug_base}
    if isinstance(seed, dict):
        normalizado = []
        for ciudad, slugs in seed.items():
            for s in slugs:
                normalizado.append({"nombre": s, "ciudad": ciudad, "slug_base": s})
        seed = normalizado

    session = new_session()
    encontradas = 0
    for ag in seed:
        variantes = slug_variantes(ag.get("nombre", ""), ag.get("slug_base", ""))
        for v in variantes:
            if not args.solo_teamtailor and probar_workable(session, v):
                _registrar_cuenta("workable", v, archivo=args.salida)
                print(f"  ✓ WORKABLE  {v}  ({ag['nombre']})")
                encontradas += 1
                break
            if not args.solo_workable and probar_teamtailor(session, v):
                _registrar_cuenta("teamtailor", v, dominio=f"{v}.teamtailor.com", archivo=args.salida)
                print(f"  ✓ TEAMTAILOR  {v}  ({ag['nombre']})")
                encontradas += 1
                break
        else:
            print(f"  ✗ {ag['nombre']}: ninguna variante responde ({variantes})")
    print(f"\nTotal cuentas encontradas: {encontradas}")


if __name__ == "__main__":
    sys.exit(main())
