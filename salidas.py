#!/usr/bin/env python3
"""
salidas.py — Escritura de resultados (JSON/CSV/Markdown) para scraper_empleos.py.
"""

import csv
import json
import logging
import os
from datetime import datetime, timezone

from base import TARGET_CITIES

LOG = logging.getLogger("scraper_empleos")


def _clase_oferta(r: dict) -> str:
    """Destilación: A postular · B plan B · C riesgo/respaldo."""
    score = r.get("score", 0)
    avisos = r.get("avisos") or []
    if score >= 70 and not avisos:
        return "A"
    if score >= 55 and len(avisos) <= 1:
        return "B"
    return "C"


def write_outputs(filtradas: list[dict], outdir: str, keywords: list[str]):
    os.makedirs(outdir, exist_ok=True)
    for r in filtradas:
        r["clase"] = _clase_oferta(r)
    json_path = os.path.join(outdir, "ofertas_filtradas.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump({"generado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "total": len(filtradas), "ofertas": filtradas}, fh, ensure_ascii=False, indent=2)

    csv_path = os.path.join(outdir, "ofertas_filtradas.csv")
    cols = ["id", "score", "clase", "ciudad_objetivo", "fuente", "titulo", "empresa", "ubicacion", "remoto", "salario", "url",
            "keyword_matched", "publicado", "fecha_obtencion", "tags", "avisos", "descripcion_completa"]
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for r in sorted(filtradas, key=lambda x: x.get("fecha_obtencion", ""), reverse=True):
            writer.writerow(r)

    md_path = os.path.join(outdir, "resumen_ofertas.md")
    con_ciudad = [r for r in filtradas if r.get("ciudad_objetivo")]
    solo_todo = not con_ciudad and bool(filtradas)
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(f"# Resumen ofertas — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n\n")
        fh.write(f"Total filtradas: **{len(filtradas)}** · ordenadas por score (0-100)\n\n")
        if not filtradas:
            fh.write("Sin resultados. Revisar keywords o `--ubicacion todo`.\n")
        else:
            por_fuente: dict[str, int] = {}
            for r in filtradas:
                por_fuente[r["fuente"]] = por_fuente.get(r["fuente"], 0) + 1
            fh.write("Por fuente:\n\n")
            for src, n in sorted(por_fuente.items(), key=lambda x: -x[1]):
                fh.write(f"- **{src}**: {n}\n")

            if solo_todo:
                fh.write(f"\n- Modo `--ubicacion todo`: sin agrupar por ciudad.\n")
            else:
                fh.write("\n---\n\n## Resumen por ciudad\n\n")
                for c in TARGET_CITIES:
                    n = sum(1 for r in con_ciudad if r.get("ciudad_objetivo") == c["slug"])
                    if n:
                        fh.write(f"- **{c['label']}**: {n} ofertas\n")
                    else:
                        fh.write(f"- **{c['label']}**: ⚠️ sin ofertas en esta pasada\n")
            fh.write("\n---\n\n")

            def _emit(fh, lista):
                for i, r in enumerate(lista, 1):
                    clase = _clase_oferta(r)
                    badge = f"[{clase}] "
                    avisos = r.get("avisos") or []
                    fh.write(f"### {i}. {badge}[**{r.get('score', 0)}/100**] {r['titulo']}\n")
                    if r.get("empresa"):
                        fh.write(f"- Empresa: {r['empresa']}\n")
                    if r.get("ubicacion"):
                        fh.write(f"- Ubicación: {r['ubicacion']}{' · REMOTO' if r.get('remoto') else ''}\n")
                    if r.get("salario"):
                        fh.write(f"- Salario: {r['salario']}\n")
                    if avisos:
                        fh.write(f"- ⚠️ Avisos: {', '.join(avisos)}\n")
                    fh.write(f"- Fuente: {r['fuente']} · keyword: `{r.get('keyword_matched')}`\n")
                    razones = r.get("score_razones") or []
                    if razones:
                        fh.write(f"- Motivos: {', '.join(razones)}\n")
                    fh.write(f"- Link: {r['url']}\n")
                    desc = r.get("descripcion_completa") or r.get("descripcion", "")
                    if desc:
                        fh.write(f"\n{desc}\n")
                    fh.write("\n---\n\n")

            if solo_todo:
                fh.write("## Ofertas\n\n")
                _emit(fh, filtradas)
            else:
                for c in TARGET_CITIES:
                    grupo = sorted(
                        [r for r in con_ciudad if r.get("ciudad_objetivo") == c["slug"]],
                        key=lambda x: x.get("score", 0), reverse=True)
                    if not grupo:
                        continue
                    fh.write(f"## {c['label']} ({len(grupo)})\n\n")
                    _emit(fh, grupo)
    LOG.info("Salidas escritas en %s", outdir)

