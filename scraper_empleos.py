#!/usr/bin/env python3
"""
scraper_empleos.py — Scraper V1.4 de empleo audiovisual en España (3 ciudades curadas).
Perfil objetivo: candidato de nivel junior con español nativo e inglés intermedio.

Solo 3 ciudades: Valencia, Málaga y A Coruña (ciudad exacta + área de la provincia).
CERO remoto: toda oferta remota se descarta, siempre.
Reglas duras: sin becas/prácticas, sin requisito de carnet de conducir.

Fuentes por defecto V1.4:
  - infojobs   (por ciudad: /ofertas-trabajo/{keyword}/en/{valencia|malaga|a-coruna})
  - trabajos   (por ciudad: /ofertas-empleo-{valencia|malaga-ciudad|a-coruna} + paginación)
  - domestika  (área producción audiovisual, España, filtrado por ciudad)
Otras fuentes registradas (reactivables con --sources): remotive, arbeitnow, filmd,
filmindustryjobs, adzuna (API, requiere ADZUNA_APP_ID/ADZUNA_APP_KEY).

Enriquecimiento (--enrichir, por defecto ON):
  Para cada oferta sin descripción completa intenta, en orden:
    1) GET directo de la página de detalle + bs4 (domestika, infojobs, trabajos, ...)
    2) fallback https://r.jina.ai/<url> (sin clave)
  Guarda el resultado en 'descripcion_completa' (tope configurable con --max-desc).

Salida (en outdir, por defecto ./output):
  - ofertas_filtradas.json   (registros normalizados + descripcion_completa)
  - ofertas_filtradas.csv    (incluye descripción completa y ciudad_objetivo)
  - resumen_ofertas.md       (agrupado por ciudad, links + descripción completa)
  - estado_seen.json         (memoria de dedup; borrar para re-scrapear todo)
  - scraper.log

Uso:
  python3 scraper_empleos.py                     # solo las 3 ciudades, con enriquecimiento
  python3 scraper_empleos.py --ubicacion todo    # sin filtro de ciudad/remoto (escape)
  python3 scraper_empleos.py --sources infojobs,trabajos,domestika,remotive
  python3 scraper_empleos.py --max-por-fuente 30 --no-enrichir --verbose
  python3 scraper_empleos.py --keywords-file keywords_scraping.txt --no-dedup
  ADZUNA_APP_ID=... ADZUNA_APP_KEY=... python3 scraper_empleos.py --sources adzuna
"""

import argparse
import csv
import hashlib
import json
import logging
import os
import random
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import parse_qs, quote, urljoin, urlparse

from base import (  # noqa: E402
    new_session, normalize, USER_AGENTS, TARGET_CITIES,
    CITY_LABELS, CITY_BY_SLUG, FILTROS, normalize_match, palabra_clave_re,
)
from scoring import score_offer, SALARIO_MIN_DEFAULT, salario_mensual, salario_min_mensual  # noqa: E402

# Fuentes y módulos extraídos (composition root — todo se registra aquí)
from adapters_intl import (  # noqa: E402
    RemotiveAdapter, ArbeitnowAdapter, DomestikaAdapter,
    FilmIndustryJobsAdapter, FilmdAdapter, AdzunaAdapter,
)
from adapters_es import InfojobsAdapter, TrabajosAdapter  # noqa: E402
from ats_empresas import (  # noqa: E402
    LeverAdapter, GreenhouseAdapter, WorkableAdapter, TeamtailorAdapter,
)
from enriquecimiento import enrich_offers, DEFAULT_MAX_DESC  # noqa: E402
from salidas import write_outputs  # noqa: E402

ADAPTERS = {
    a.id: a for a in (
        RemotiveAdapter, ArbeitnowAdapter, DomestikaAdapter, FilmIndustryJobsAdapter,
        FilmdAdapter, AdzunaAdapter, InfojobsAdapter, TrabajosAdapter,
        LeverAdapter, GreenhouseAdapter, WorkableAdapter, TeamtailorAdapter,
    )
}

# ----------------------------------------------------------------------------- config
VERSION = "1.6.0"
OUTDIR_DEFAULT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")

# Fuentes por defecto: solo las que pueden filtrar por las 3 ciudades curadas.
# remotive/filmd/arbeitnow NO pasan el filtro de 3 ciudades → fuera del default (reactivables con --sources).
# Default: infojobs vuelve porque es la única fuente con volumen real en las 3 ciudades
# (los filtros anti-masa ya aplican: ghost -10, inscritos_max, salario_min_abs).
# lever/greenhouse (ATS, baja competencia) aportan cuando se complete ats_empresas.json
# con agencias locales de Valencia/Málaga/A Coruña.
DEFAULT_SOURCES = ["infojobs", "trabajos", "domestika", "lever", "greenhouse", "workable", "teamtailor"]

DEFAULT_KEYWORDS = [
    "fotografo", "fotografa", "fotografia", "fotografía", "photographer", "photography",
    "photograph", "photo", "foto fija", "stills", "still photographer", "set photographer",
    "camara", "cámara", "camera", "cinematographer", "cinematografia", "cinematografía",
    "director de fotografia", "directora de fotografia", "director of photography", "dop",
    "film", "filmmaker", "filmmaking", "cine", "cineasta", "rodaje", "shooting",
    "grabacion", "grabación", "recording", "video", "vídeo", "videographer", "video editor",
    "editor de video", "editora de video", "editor audiovisual", "video producer", "video content",
    "edicion", "edición", "editing", "post-produccion", "post-producción", "postproduccion",
    "post production", "montaje", "motion graphics", "after effects", "premiere",
    "produccion audiovisual", "producción audiovisual", "production assistant",
    "ayudante de produccion", "ayudante de producción", "production coordinator", "productor",
    "productora", "producer", "set", "plató", "broadcast",
    "streaming", "iluminacion", "iluminación", "lighting", "tecnico audiovisual",
    "técnico audiovisual", "audio visual", "audiovisual", "content", "contenido",
    "content creator", "creador de contenido", "creadora de contenido", "content manager",
    "content producer", "social media", "community manager", "community", "marketing digital",
    "multimedia", "diseñador", "disenador", "diseñadora", "graphic design", "graphic designer",
    "diseño grafico", "diseño gráfico", "designer", "media manager", "creativo", "creative",
    # cine y audiovisual (additivo)
    "fotografo rodaje", "fotógrafo rodaje", "operador camara", "operador cámara",
    "ayudante camara", "ayudante cámara", "editor documental", "colorista",
    "festival de cine", "audiovisual documental",
]

NEGATIVE_KEYWORDS = [
    "engineer", "developer", "software", "devops", "backend", "frontend", "fullstack",
    "data scientist", "data analyst", "qa engineer", "repartidor", "delivery", "cajero",
    "cashier", "limpiador", "cleaner", "warehouse", "almacén", "conductor", "driver",
    "recepcionista", "receptionist", "nurse", "enfermer", "accountant", "contable",
    "lawyer", "abogad", "cocinero", "chef", "waiter", "camarero", "bartender", "janitor",
    "mechanic", "electrician", "plumber", "security guard", "vigilante", "telemarketing",
    "cinema", "cinema host", "cinema experience", "reviewer", "content reviewer",
    "office assistant", "virtual assistant", "administrative assistant", "executive assistant",
    "data labeling", "sales", "product sales", "sales specialist", "pet health",
    "customer service", "call center", "teleoperador", "atencion al cliente", "comercial de publicidad",
    # ruido de InfoJobs/Trabajos (falsos positivos de "cámara"/"cine"/"contenido")
    "mozo", "transpaleta", "apilador", "carretillero", "vendedor", "sustituci",
    "acomodador", "mantenimiento", "operativo", "moderación", "moderacion", "moderation",
    "pintura", "reparto", "restaurante", "farmacia", "comercial",
    # ruido de seguridad/vigilancia (matchea "camara"/"video" por CCTV)
    "cctv", "vigilancia", "seguridad", "alarma", "control de accesos", "accesos",
    # gestión de salas/venta (matchea "cine" por "cinema"/empresas de cine)
    "jefe de sala", "jefa de sala", "sala", "taquill",
    # producción industrial/alimentaria (matchea "produccion"/"camara")
    "alimentaria", "alimentario", "expediciones", "logistica", "logística", "supermercado",
    "operario", "ensamblaje", "encargado", "limpieza", "repartidor", "enfermer",
    "conservera", "cocina", "cajero", "dependiente", "tienda",
    # diseño industrial (diseño de producto, no gráfico: no es perfil de el candidato)
    "disenador industrial", "diseñador industrial", "diseño industrial", "diseno industrial",
    "ingeniero", "ingeniera", "autocad", "cad", "industrial",
    "mecanico", "electricista", "fontanero", "montador", "instalador",
    # becas/prácticas: no pagan lo que el candidato necesita
    "beca", "becario", "practica", "práctica", "prácticas", "internship", "trainee",
]

LOG = logging.getLogger("scraper_empleos")


def configure_logging(verbose: bool, logfile: str):
    level = logging.DEBUG if verbose else logging.INFO
    handlers = [logging.StreamHandler(sys.stdout)]
    try:
        handlers.append(logging.FileHandler(logfile, encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=level, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    LOG.setLevel(level)


def fingerprint(record: dict) -> str:
    # B2: si la URL trae ID de oferta (/of-... o /job/...), dedup por ID (robusto a params de tracking)
    url = normalize(record.get("url", ""))
    m = re.search(r"/of-([a-z0-9]+)", url, re.I) or re.search(r"/jobs?/(\d+)", url, re.I)
    if m:
        base = f"id:{m.group(1).lower()}"
    else:
        base = (normalize(record.get("titulo", "")) + "|" +
                normalize(record.get("empresa", "")).lower() + "|" +
                url.lower())
    return hashlib.sha1(base.encode("utf-8")).hexdigest()


def ciudad_desde_url(rec: dict) -> str | None:
    """Ciudad objetivo real desde la URL del detalle (InfoJobs: /ciudad/.../of-)."""
    url = normalize(rec.get("url", ""))
    m = re.search(r"/([a-z0-9-]+)/[^/]+/of-", url, re.I)
    if not m:
        return None
    slug = normalize_match(m.group(1).replace("-", " "))
    for c in TARGET_CITIES:
        if any(p in slug for p in c["pueblos"]):
            return c["slug"]
    return None


def ciudad_objetivo_de(rec: dict) -> str | None:
    """Slug de la ciudad objetivo o None.

    Precedencia:
    1) URL del detalle (InfoJobs /ciudad/.../of-) — ground truth del puesto real.
    2) Token en la ubicación (p.ej. Domestika "Valencia, España").
    3) Etiqueta del adapter (solo como último recurso).
    """
    # A1: si el slug de la URL es un pueblo no-objetivo, descartar
    url = normalize(rec.get("url", ""))
    m = re.search(r"/([a-z0-9-]+)/[^/]+/of-", url, re.I)
    if m:
        slug = normalize_match(m.group(1).replace("-", " "))
        no_obj = {normalize_match(x) for x in FILTROS.get("no_objetivo", [])}
        if slug in no_obj:
            return None
    by_url = ciudad_desde_url(rec)
    if by_url:
        return by_url
    loc = normalize_match(rec.get("ubicacion", ""))
    for c in TARGET_CITIES:
        tokens = [normalize_match(t) for t in c["tokens"]]
        if any(t in loc for t in tokens):
            return c["slug"]
    return rec.get("ciudad_objetivo")  # último recurso: etiqueta del adapter


# ----------------------------------------------------------------------------- distancia (haversine)
def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    import math
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return R * 2 * math.asin(math.sqrt(a))


def pueblo_de_rec(rec: dict) -> str | None:
    """Pueblo de la oferta (normalizado) para calcular distancia. Prioriza el slug de la URL."""
    ciudad = rec.get("ciudad_objetivo")
    cfg = CITY_BY_SLUG.get(ciudad)
    if not cfg:
        return None
    coords = cfg["pueblos"]
    url = normalize(rec.get("url", ""))
    m = re.search(r"/([a-z0-9-]+)/[^/]+/of-", url, re.I)
    if m:
        slug = normalize_match(m.group(1).replace("-", " "))
        if slug in coords:
            return slug
    loc = normalize_match(rec.get("ubicacion", ""))
    for pueblo in coords:
        if pueblo in loc:
            return pueblo
    return None


def distancia_ok(rec: dict) -> bool:
    """True si la oferta queda dentro de la distancia máxima de su nodo regional.
    Pueblo sin coordenadas conocidas -> se conserva (log); nunca mata en silencio."""
    ciudad = rec.get("ciudad_objetivo")
    cfg = CITY_BY_SLUG.get(ciudad)
    if not cfg or not cfg["coords"]:
        return True
    limite = cfg["dist_max_km"]
    coords = cfg["pueblos"]
    pueblo = pueblo_de_rec(rec)
    if not pueblo or pueblo not in coords:
        LOG.info("  pueblo sin coordenadas, se conserva: %s (%s)", pueblo or "?", rec.get("titulo", "")[:40])
        return True
    d = haversine_km(*cfg["coords"], *coords[pueblo])
    if d > limite:
        LOG.info("  descartada por distancia: %s (%.0f km > %d km)", rec.get("titulo", "")[:40], d, limite)
        return False
    return True


def keyword_hit(record: dict, keywords: list[str]) -> str | None:
    # Solo titulo + empresa: los tags de los portales inyectan falsos positivos (p.ej. "video" en un puesto de ventas).
    blob = normalize_match(" ".join([
        normalize(record.get("titulo", "")),
        normalize(record.get("empresa", "")),
    ]))
    for kw in keywords:
        if re.search(palabra_clave_re(kw), blob):
            return kw
    return None


def negative_hit(record: dict, negatives: list[str]) -> bool:
    blob = normalize_match(" ".join([
        normalize(record.get("titulo", "")),
        normalize(record.get("empresa", "")),
    ]))
    return any(re.search(palabra_clave_re(n), blob) for n in negatives)


# ----------------------------------------------------------------------------- pipeline
def load_keywords(path: str | None) -> tuple[list[str], list[str]]:
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            pos = [ln.strip().lower() for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
        return pos, NEGATIVE_KEYWORDS
    return DEFAULT_KEYWORDS, NEGATIVE_KEYWORDS


def load_seen(path: str) -> dict[str, str]:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


def save_seen(path: str, seen: dict[str, str]):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(seen, fh, ensure_ascii=False, indent=2)


def run(args) -> tuple[list[dict], dict]:
    keywords, negatives = load_keywords(args.keywords_file)
    # A3: fusionar negativos de filtros.json (roles equivocados, etc.)
    for n in FILTROS.get("negativos", []):
        if n not in negatives:
            negatives.append(n)
    seen = {} if args.no_dedup else load_seen(os.path.join(args.outdir, "estado_seen.json"))
    session = new_session()

    sources = args.sources.split(",") if args.sources else DEFAULT_SOURCES
    sources = [s.strip() for s in sources if s.strip() in ADAPTERS]
    if not sources:
        LOG.error("No hay fuentes válidas. Válidas: %s", ",".join(ADAPTERS))
        return [], seen

    ciudades_arg = [c.strip() for c in args.ciudades.split(",")] if args.ciudades else None
    if ciudades_arg:
        validas = {c["slug"] for c in TARGET_CITIES}
        ciudades_arg = [c for c in ciudades_arg if c in validas]
        if not ciudades_arg:
            LOG.error("Ninguna ciudad válida en --ciudades. Válidas: %s", ",".join(validas))
            return [], seen

    def _fetch_source(sid: str):
        adapter = ADAPTERS[sid](session, args.max_por_fuente, ciudades=ciudades_arg)
        LOG.info("Consultando fuente: %s (%s)%s", adapter.nombre, sid,
                 f" — ciudades: {','.join(ciudades_arg)}" if ciudades_arg else "")
        try:
            return adapter.fetch()
        except Exception as exc:
            LOG.error("Fuente %s falló y se omite (no detiene el resto): %s", sid, exc)
            return []

    # Fuentes en paralelo (el RateLimiter por host ya evita atropellar un mismo dominio).
    raw = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for batch in pool.map(_fetch_source, sources):
            raw.extend(batch)
    LOG.info("Registros crudos: %d", len(raw))
    filtradas: list[dict] = []
    descartadas = {"negativo": 0, "keyword": 0, "ubicacion": 0, "dedup": 0, "remoto": 0,
                   "salario_bajo": 0, "distancia": 0}

    for rec in raw:
        if not rec.get("titulo"):
            continue
        kw = keyword_hit(rec, keywords)
        if not kw:
            descartadas["keyword"] += 1
            continue
        if negative_hit(rec, negatives):
            descartadas["negativo"] += 1
            continue
        if args.ubicacion != "todo":
            # cero remoto: cualquier oferta remota se descarta, siempre
            if rec.get("remoto"):
                descartadas["remoto"] += 1
                continue
            # solo las 3 ciudades curadas (ciudad exacta o área de su provincia)
            slug = ciudad_objetivo_de(rec)
            if not slug:
                descartadas["ubicacion"] += 1
                continue
            rec["ciudad_objetivo"] = slug
            # distancia del pueblo al nodo regional (Oliva -> fuera de Valencia, Marbella -> dentro de Málaga)
            if not distancia_ok(rec):
                descartadas["distancia"] += 1
                continue
        # A2: trampa salarial — el MÍNIMO del rango publicado por debajo del mínimo absoluto
        if rec.get("salario"):
            minimo = salario_min_mensual(rec.get("salario", ""))
            if minimo is not None and minimo < args.salario_min_abs:
                descartadas["salario_bajo"] += 1
                LOG.info("  descartada por salario bajo: %s (%s)", rec.get("titulo", "")[:50], rec.get("salario"))
                continue
        fp = fingerprint(rec)
        if not args.no_dedup:
            if fp in seen:
                descartadas["dedup"] += 1
                continue
        rec["id"] = fp[:12]
        rec["keyword_matched"] = kw
        filtradas.append(rec)

    LOG.info("Filtradas: %d | descartadas: %s", len(filtradas), descartadas)
    return filtradas, seen


def main(argv=None):
    p = argparse.ArgumentParser(description="Scraper V1 de empleo audiovisual UE (foto/cine/contenido)")
    p.add_argument("--sources", help="Fuentes separadas por coma (def: infojobs,trabajos,domestika). Remotive/filmd/arbeitnow: reactivables aquí.")
    p.add_argument("--max-por-fuente", type=int, default=50, help="Máx registros crudos por ciudad y fuente (def: 50)")
    p.add_argument("--ciudades", default=None,
                   help="Subconjunto de ciudades separadas por coma: valencia,malaga,a-coruna,alicante,murcia,sevilla,zaragoza (def: todas)")
    p.add_argument("--salario-min-mes", type=float, default=SALARIO_MIN_DEFAULT,
                   help=f"Bruto/mes mín. para score salarial máximo (def: {SALARIO_MIN_DEFAULT})")
    p.add_argument("--salario-min-abs", type=float, default=FILTROS.get("salario_min_abs", 1100),
                   help=f"Bruto/mes mín. absoluto; por debajo se descarta (trampa salarial) (def: {FILTROS.get('salario_min_abs', 1100)})")
    p.add_argument("--ubicacion", choices=["auto", "todo"], default="auto",
                   help="auto=solo Valencia/Málaga/A Coruña + cero remoto, todo=sin filtro (def: auto)")
    p.add_argument("--keywords-file", default=None, help="Archivo de keywords (una por línea)")
    p.add_argument("--outdir", default=OUTDIR_DEFAULT, help="Directorio de salida (def: ./output)")
    p.add_argument("--no-dedup", action="store_true", help="No usar memoria de ofertas ya vistas")
    p.add_argument("--no-enrichir", action="store_true", help="No obtener descripciones completas (solo links)")
    p.add_argument("--max-desc", type=int, default=DEFAULT_MAX_DESC, help=f"Tope de chars por descripción (def: {DEFAULT_MAX_DESC})")
    p.add_argument("--verbose", action="store_true", help="Log detallado")
    args = p.parse_args(argv)

    os.makedirs(args.outdir, exist_ok=True)
    configure_logging(args.verbose, os.path.join(args.outdir, "scraper.log"))
    LOG.info("Scraper el candidato V%s — fuentes=%s", VERSION, args.sources or "todas")

    keywords, _ = load_keywords(args.keywords_file)
    filtradas, seen = run(args)
    if filtradas and not args.no_enrichir:
        LOG.info("Enriqueciendo descripciones (max %d chars/oferta)...", args.max_desc)
        enrich_offers(filtradas, new_session(), args.max_desc)
    elif args.no_enrichir and FILTROS.get("inscritos_max"):
        # B5: sin enriquecer no se parsean inscritos -> el filtro de competencia queda inactivo
        LOG.warning("--no-enrichir: no se parsean inscritos; el filtro de competencia (>= %d) está inactivo.",
                    FILTROS["inscritos_max"])
    if filtradas:
        LOG.info("Puntuando ofertas (score 0-100, salario mín %s €/mes bruto)...", int(args.salario_min_mes))
        for rec in filtradas:
            score_offer(rec, args.salario_min_mes)
        filtradas.sort(key=lambda r: r.get("score", 0), reverse=True)
    # Solo se marcan como vistas las ofertas que SOBREVIVEN al enriquecimiento
    # (si el proceso muere a mitad, las pendientes se reintentan el próximo run).
    if not args.no_dedup:
        for rec in filtradas:
            seen[fingerprint(rec)] = rec.get("url") or rec.get("titulo", "")
    write_outputs(filtradas, args.outdir, keywords)
    save_seen(os.path.join(args.outdir, "estado_seen.json"), seen)
    LOG.info("Listo. %d ofertas en %s", len(filtradas), args.outdir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
