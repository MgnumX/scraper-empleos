#!/usr/bin/env python3
"""
base.py — Piezas compartidas de scraper_empleos.py (evita import circular con los adapters).
"""

import html
import hashlib
import json
import logging
import os
import random
import re
import threading
import time
import unicodedata
from urllib.parse import urlparse

import requests

# Ciudades objetivo curadas — TODO el config (tokens, dist, coordenadas, pueblos) vive en ciudades.json.
# Añadir ciudad = 1 entrada en ciudades.json, no editar código.
CIUDADES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ciudades.json")


def load_ciudades() -> list[dict]:
    try:
        with open(CIUDADES_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return []
    out = []
    for slug, cfg in data.items():
        out.append({
            "slug": slug,
            "label": cfg.get("label", slug),
            "tokens": cfg.get("tokens", [slug]),
            "area": cfg.get("tokens", [slug]),
            "dist_max_km": cfg.get("dist_max_km", 25),
            "coords": cfg.get("coords", []),
            "pueblos": cfg.get("pueblos", {}),
        })
    return out


TARGET_CITIES = load_ciudades()
CITY_BY_SLUG = {c["slug"]: c for c in TARGET_CITIES}
CITY_LABELS = {c["slug"]: c["label"] for c in TARGET_CITIES}

# ----------------------------------------------------------------------------- filtros.json (data-driven)
FILTROS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "filtros.json")


def load_filtros() -> dict:
    """Config de filtros desde filtros.json (si existe). Los juicios se aplican editando JSON, no código."""
    try:
        with open(FILTROS_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


FILTROS = load_filtros()


def normalize_match(text: str) -> str:
    """Normaliza para matching: minúsculas, sin acentos, y colapsa el slash de género.
    'Técnico/a de sonido' -> 'tecnico de sonido' · 'Diseñador/a gráfico/a' -> 'disenador grafico'
    'Operario/a (H/M/D)'  -> 'operario'"""
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    t = re.sub(r"\s*/\s*[ao]\b", "", t)                 # Técnico/a -> tecnico
    t = re.sub(r"\b[ao]\s*/\s*[ao]\b", "", t)           # o/a -> o
    t = re.sub(r"\(?\b[hmd]\s*/\s*[hmd](?:\s*/\s*[hmd])?\b\)?", "", t)  # (H/M/D) -> nada
    t = re.sub(r"\s+", " ", t).strip()
    return t


USER_AGENTS = [
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
]

TIMEOUT = 25
RETRIES = 3
BACKOFF_BASE = 2.0
MIN_DELAY_SEC = 1.2

LOG = logging.getLogger("scraper_empleos")


class RateLimiter:
    def __init__(self, min_delay: float = MIN_DELAY_SEC):
        self.min_delay = min_delay
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, host: str):
        with self._lock:
            now = time.monotonic()
            last = self._last.get(host, 0.0)
            delta = now - last
            if delta < self.min_delay:
                time.sleep(self.min_delay - delta)
            self._last[host] = time.monotonic()


LIMITER = RateLimiter()

# ----------------------------------------------------------------------------- cache HTTP en disco (24h)
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", "http_cache")
CACHE_TTL_SEC = 24 * 3600


def _cache_path(url: str) -> str:
    return os.path.join(CACHE_DIR, hashlib.md5(url.encode("utf-8")).hexdigest() + ".html")


def _cached_response(url: str):
    """Devuelve un Response sintético desde la cache, o None."""
    path = _cache_path(url)
    if not os.path.exists(path):
        return None
    if time.time() - os.path.getmtime(path) > CACHE_TTL_SEC:
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            body = fh.read()
    except OSError:
        return None
    resp = requests.Response()
    resp.status_code = 200
    resp.url = url
    resp._content = body.encode("utf-8")
    resp.headers["Content-Type"] = "text/html; charset=utf-8"
    return resp


def http_get(session: requests.Session, url: str, **kw) -> requests.Response:
    """GET con cache en disco (24h) + reintentos, backoff, timeout y UA rotado.

    La cache evita re-scrapear listados y detalle en runs consecutivos
    (los 498 descartados por keyword se vuelven a pedir cada run si no).
    """
    if kw.pop("_cache", True):
        cached = _cached_response(url)
        if cached is not None:
            return cached
    last_exc = None
    for attempt in range(1, RETRIES + 1):
        try:
            LIMITER.wait(urlparse(url).netloc)
            resp = session.get(url, timeout=TIMEOUT, **kw)
            if resp.status_code == 429:
                wait = BACKOFF_BASE ** attempt
                LOG.warning("HTTP 429 (rate limited) en %s — espero %.1fs", url, wait)
                time.sleep(wait)
                continue
            if resp.status_code >= 500:
                wait = BACKOFF_BASE ** attempt
                LOG.warning("HTTP %s en %s — reintento %s en %.1fs", resp.status_code, url, attempt, wait)
                time.sleep(wait)
                continue
            resp.raise_for_status()
            try:
                os.makedirs(CACHE_DIR, exist_ok=True)
                with open(_cache_path(url), "w", encoding="utf-8") as fh:
                    fh.write(resp.text)
            except OSError:
                pass
            return resp
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            wait = BACKOFF_BASE ** attempt
            LOG.warning("Error %s en %s (intento %s) — reintento en %.1fs", type(exc).__name__, url, attempt, wait)
            time.sleep(wait)
    raise RuntimeError(f"No se pudo obtener {url}: {last_exc}")


def normalize(text: object | None) -> str:
    if text is None:
        return ""
    if isinstance(text, (int, float)):
        return str(text)
    if isinstance(text, list):
        text = " ".join(str(x) for x in text)
    text = html.unescape(str(text))
    return re.sub(r"\s+", " ", text).strip()


SALARIO_RE = re.compile(
    r"((?:€|eur|usd|us\$|£|gbp)\s*\d[\d.,]*"
    r"|\d[\d.,]*\s*(?:k|€|eur|usd|us\$|£|gbp)\b"
    r"|(?<!\d)\d{1,3}(?:[.,]\d{3})+(?!\d))",
    re.IGNORECASE,
)


def extract_salary(text: str | None) -> str:
    """Extrae la primera mención de salario (p.ej. '30k' o '€ 24.000') del texto."""
    if not text:
        return ""
    m = SALARIO_RE.search(text)
    return m.group(0).strip() if m else ""


def palabra_clave_re(kw: str) -> str:
    """Regex de palabra completa sobre texto ya normalizado con normalize_match()."""
    return r"\b" + re.escape(normalize_match(kw)) + r"\b"


def new_session() -> requests.Session:
    session = requests.Session()
    session.headers["Accept-Language"] = "es-ES,es;q=0.9,en;q=0.8"
    session.headers["User-Agent"] = random.choice(USER_AGENTS)
    return session


class SourceAdapter:
    id = "base"
    nombre = "base"

    def __init__(self, session: requests.Session, max_items: int, ciudades: list[str] | None = None):
        self.session = session
        self.max_items = max_items
        # subconjunto de ciudades a scrapear (None = todas las de ciudades.json)
        self.ciudades = ciudades or [c["slug"] for c in TARGET_CITIES]

    def fetch(self) -> list[dict]:
        raise NotImplementedError

    @staticmethod
    def _mk(titulo, empresa, url, ubicacion, remoto, salario, tags, publicado, descripcion, fuente,
            ciudad_objetivo=None):
        from datetime import datetime, timezone
        return {
            "id": None,
            "fuente": fuente,
            "titulo": normalize(titulo),
            "empresa": normalize(empresa),
            "url": normalize(url),
            "ubicacion": normalize(ubicacion),
            "remoto": bool(remoto),
            "salario": normalize(salario),
            "tags": tags or [],
            "publicado": normalize(publicado),
            "descripcion": normalize(descripcion),
            "fecha_obtencion": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "ciudad_objetivo": ciudad_objetivo,
        }
