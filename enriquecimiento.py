#!/usr/bin/env python3
"""
enriquecimiento.py — Descripciones completas + filtros post-fetch para scraper_empleos.py.

Descarga el detalle de cada oferta (GET directo + fallback r.jina.ai), extrae
la descripción con bs4, y descarta lo que viola los requisitos duros
(conducir, rol operativo, exceso de inscritos). El fetch va en ThreadPool
(max_workers=8) con la cache HTTP de base.py.
"""

import logging
import re
from concurrent.futures import ThreadPoolExecutor

import requests
from bs4 import BeautifulSoup

from base import FILTROS, http_get, normalize, normalize_match, palabra_clave_re

LOG = logging.getLogger("scraper_empleos")

DETAIL_SELECTORS = {
    # por fuente: selectores CSS del contenedor de la descripción en la página de detalle
    "domestika": [".paper", ".job-description", ".description"],
    "infojobs": ["article.ij-Box", "[class*='OfferDetailDescription']", ".ij-OfferDetailPage-mainContent"],
    "trabajos": [".subtitulo", ".descripcion", "#descripcion"],
    "filmd": ["[class*='description']", "[class*='description'] article", "main"],
    "filmindustryjobs": ["[class*='job-description']", ".fij-job-details", "[class*='description']", "main"],
}

JINA_URL = "https://r.jina.ai/{url}"
DEFAULT_MAX_DESC = 20000
DETAIL_MIN_CHARS = 300  # si tras extracción hay menos, se intenta con Jina


def clean_text(el) -> str:
    for tag in el(["script", "style", "noscript", "svg"]):
        tag.decompose()
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()


def html_to_text(html_or_text: str) -> str:
    """Convierte HTML crudo (p.ej. API de remotive/arbeitnow) a texto plano."""
    if "<" not in html_or_text:
        return re.sub(r"\s+", " ", html_or_text).strip()
    return clean_text(BeautifulSoup(html_or_text, "lxml"))


def extract_detail_bs4(html: str, selectors: list[str]) -> str:
    soup = BeautifulSoup(html, "lxml")
    # Fuente-específico: InfoJobs — prioriza el <article> cuyo encabezado es "Descripción"
    for art in soup.select("article"):
        h = art.find(["h2", "h3"])
        if h and normalize(h.get_text(" ", strip=True)).lower() == "descripción":
            txt = clean_text(art)
            if len(txt) >= DETAIL_MIN_CHARS:
                return re.sub(r"^Descripción\s*", "", txt, flags=re.I)
    # Fuente-específico: Domestika — recorta el encabezado de navegación de la página de detalle
    for sel in (".paper",):
        node = soup.select_one(sel)
        if node:
            txt = clean_text(node)
            txt = re.sub(r"^←\s*Oferta publicada.*?(?=Buscamos|Se busca|Requisitos|Buscar|Aplica|Inscríbete)", "", txt, flags=re.I)
            if len(txt) >= DETAIL_MIN_CHARS:
                return re.sub(r"\s+", " ", txt).strip()
    for sel in selectors:
        try:
            nodes = soup.select(sel)
        except Exception:
            continue
        for node in nodes:
            txt = clean_text(node)
            if len(txt) >= DETAIL_MIN_CHARS:
                return txt
    # fallback: el bloque de texto más largo del <main> (o del body)
    main = soup.find("main") or soup.body or soup
    best = ""
    for cand in main.find_all(["article", "section", "div"]):
        txt = clean_text(cand)
        if len(txt) > len(best):
            best = txt
    return best


def fetch_detail(offer: dict, session: requests.Session) -> str:
    url = offer.get("url", "")
    if not url:
        return ""
    fuente = offer.get("fuente", "")
    LOG.info("  enriqueciendo %s (%s)", offer.get("titulo", "")[:50], fuente)

    # 1) GET directo + bs4
    try:
        html = http_get(session, url).text
        if fuente == "infojobs":
            m = re.search(r"(\d+)\s*inscritos", html)
            if m:
                offer["inscritos"] = int(m.group(1))
        txt = extract_detail_bs4(html, DETAIL_SELECTORS.get(fuente, ["main"]))
        if len(txt) >= DETAIL_MIN_CHARS:
            return txt
    except Exception as exc:
        LOG.warning("  detalle directo falló %s: %s", url, exc)

    # 2) fallback r.jina.ai (sin clave)
    try:
        jtxt = http_get(session, JINA_URL.format(url=url)).text
        # Jina devuelve Markdown: cortamos cabecera y dejamos el cuerpo
        body = re.sub(r"^.*?Markdown Content:\s*", "", jtxt, flags=re.DOTALL)
        body = re.sub(r"\s+", " ", body).strip()
        if len(body) >= DETAIL_MIN_CHARS:
            return body
        return body
    except Exception as exc:
        LOG.warning("  jina falló %s: %s", url, exc)
        return ""


# Fuentes cuya API ya devuelve la descripción completa (sin página de detalle a enriquecer)
API_FULL_DESC_SOURCES = {"remotive", "arbeitnow", "adzuna"}

# Requisitos duros que el candidato NO puede cumplir (no conduce) → descarte tras el enriquecimiento
CONDUCIR_RE = re.compile(
    r"carn[ée]t? de conducir|carn[ée]t? b|carn[ée]t? de manejar|"
    r"permiso de conducir|permiso b|licencia de conducir|"
    r"driving licence|driving license|driver['’]?s licence|driver['’]?s license|"
    r"veh[ií]culo propio|coche propio|moto propia",
    re.IGNORECASE,
)


def requiere_conducir(rec: dict) -> bool:
    blob = " ".join([
        rec.get("descripcion_completa", ""),
        rec.get("descripcion", ""),
        rec.get("titulo", ""),
    ])
    return bool(CONDUCIR_RE.search(blob))


def excluida_por_descripcion(rec: dict) -> bool:
    """¿La descripción (corta + completa) menciona un rol/maquinaria excluido?
    (imprenta UV, pre-impresión… — puestos operativos que se cuelan en el título genérico)."""
    excl = FILTROS.get("excluir_descripcion", [])
    if not excl:
        return False
    blob = normalize_match(" ".join([
        rec.get("descripcion", ""),
        rec.get("descripcion_completa", ""),
    ]))
    return any(re.search(palabra_clave_re(n), blob) for n in excl)


def _enrich_one(rec: dict, session: requests.Session, max_desc: int) -> dict:
    """Paso de enriquecimiento de UNA oferta (usable en ThreadPool)."""
    desc = rec.get("descripcion", "")
    if rec.get("fuente") in API_FULL_DESC_SOURCES and len(desc) >= DETAIL_MIN_CHARS:
        # la API ya trae descripción completa (HTML crudo -> texto plano)
        rec["descripcion_completa"] = html_to_text(desc)[:max_desc]
        rec["descripcion"] = rec["descripcion_completa"]
    else:
        full = fetch_detail(rec, session)
        rec["descripcion_completa"] = full[:max_desc]
        if full:
            rec["descripcion"] = full[:max_desc]
    return rec


def enrich_offers(filtradas: list[dict], session: requests.Session, max_desc: int):
    """Añade/actualiza 'descripcion_completa' y descarta ofertas con requisitos imposibles.

    El fetch de detalle se paraleliza (8 hilos) con la cache HTTP de base.py;
    los descartes se aplican en orden tras cada enriquecimiento.
    """
    sobreviven: list[dict] = []
    descartadas_conducir = 0
    descartadas_inscritos = 0
    descartadas_desc = 0
    inscritos_max = FILTROS.get("inscritos_max", 200)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for rec in pool.map(lambda r: _enrich_one(r, session, max_desc), filtradas):
            if requiere_conducir(rec):
                descartadas_conducir += 1
                continue
            # V6: rol operativo en la descripción (imprenta UV, pre-impresión…)
            if excluida_por_descripcion(rec):
                descartadas_desc += 1
                LOG.info("  descartada por rol operativo en descripción: %s", rec.get("titulo", "")[:50])
                continue
            # A4: competencia imposible — demasiados inscritos (se parsean del detalle)
            if inscritos_max and rec.get("inscritos") is not None and rec["inscritos"] >= inscritos_max:
                descartadas_inscritos += 1
                LOG.info("  descartada por %d inscritos (>= %d): %s", rec["inscritos"], inscritos_max,
                         rec.get("titulo", "")[:50])
                continue
            sobreviven.append(rec)
    if descartadas_conducir:
        LOG.info("Descartadas por requisito de conducción: %d", descartadas_conducir)
    if descartadas_desc:
        LOG.info("Descartadas por rol operativo en descripción: %d", descartadas_desc)
    if descartadas_inscritos:
        LOG.info("Descartadas por exceso de inscritos (>= %d): %d", inscritos_max, descartadas_inscritos)
    filtradas[:] = sobreviven
