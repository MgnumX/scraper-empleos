#!/usr/bin/env python3
"""
adapters_intl.py — Fuentes internacionales para scraper_empleos.py.

Remotive, Arbeitnow, Domestika, FilmIndustryJobs, Filmd y Adzuna.
Se registran en ADAPTERS desde scraper_empleos.py (composition root).
"""

import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from base import SourceAdapter, extract_salary, http_get

LOG = logging.getLogger("scraper_empleos")


# ----------------------------------------------------------------------------- Remotive
class RemotiveAdapter(SourceAdapter):
    id = "remotive"
    nombre = "Remotive (remoto)"
    CATEGORIES = ["marketing", "design", "customer-support"]
    API = "https://remotive.com/api/remote-jobs"

    def fetch(self) -> list[dict]:
        out = []
        for cat in self.CATEGORIES:
            if len(out) >= self.max_items:
                break
            page = 1
            while len(out) < self.max_items and page <= 3:
                url = f"{self.API}?category={cat}&limit=100&page={page}"
                data = http_get(self.session, url).json()
                jobs = data.get("jobs", [])
                if not jobs:
                    break
                for j in jobs:
                    if len(out) >= self.max_items:
                        break
                    out.append(self._mk(
                        titulo=j.get("title"), empresa=j.get("company_name"),
                        url=j.get("url"), ubicacion=j.get("candidate_required_location"),
                        remoto=True, salario=j.get("salary"),
                        tags=j.get("tags") or [], publicado=j.get("publication_date"),
                        descripcion=j.get("description"), fuente=self.id,
                    ))
                page += 1
        LOG.debug("%s: %d registros crudos", self.id, len(out))
        return out


# ----------------------------------------------------------------------------- Arbeitnow
class ArbeitnowAdapter(SourceAdapter):
    id = "arbeitnow"
    nombre = "Arbeitnow (UE/DE)"
    API = "https://www.arbeitnow.com/api/job-board-api"

    def fetch(self) -> list[dict]:
        out = []
        page = 1
        while len(out) < self.max_items and page <= 4:
            url = f"{self.API}?page={page}"
            data = http_get(self.session, url).json()
            jobs = data.get("data", [])
            if not jobs:
                break
            for j in jobs:
                if len(out) >= self.max_items:
                    break
                loc = j.get("location") or ""
                remote = bool(j.get("remote")) or "remote" in loc.lower() or "remote" in " ".join(j.get("job_types", [])).lower()
                publicado = j.get("created_at")
                if isinstance(publicado, (int, float)):
                    publicado = datetime.fromtimestamp(publicado, tz=timezone.utc).isoformat(timespec="seconds")
                out.append(self._mk(
                    titulo=j.get("title"), empresa=j.get("company_name"),
                    url=j.get("url"), ubicacion=loc, remoto=remote,
                    salario=extract_salary(j.get("description")),
                    tags=j.get("tags") or [], publicado=publicado,
                    descripcion=j.get("description"), fuente=self.id,
                ))
            page += 1
        LOG.debug("%s: %d registros crudos", self.id, len(out))
        return out


# ----------------------------------------------------------------------------- Domestika
class DomestikaAdapter(SourceAdapter):
    id = "domestika"
    nombre = "Domestika Jobs (producción audiovisual)"
    BASE = "https://www.domestika.org"
    AREAS = ["/es/jobs/area/75-produccion-audiovisual", "/es/jobs/area/76-diseno-grafico"]

    def fetch(self) -> list[dict]:
        out = []
        for area in self.AREAS:
            if len(out) >= self.max_items:
                break
            page = 1
            while len(out) < self.max_items and page <= 3:
                url = f"{self.BASE}{area}"
                if page > 1:
                    url += f"?page={page}"
                html = http_get(self.session, url).text
                soup = BeautifulSoup(html, "lxml")
                items = soup.select("li.job-item")
                if not items:
                    break
                for it in items:
                    if len(out) >= self.max_items:
                        break
                    title_el = it.select_one("a.job-title") or it.select_one("a[href*='/jobs/']")
                    a = title_el or it.find("a", href=True)
                    title = (a.get("title") or a.get_text(strip=True)) if a else ""
                    href = urljoin(self.BASE, a["href"]) if a and a.get("href") else ""
                    company_el = it.select_one("[class*='job-item__company']")
                    city_el = it.select_one(".job-item__city")
                    date_el = it.select_one(".job-item__date")
                    kind_el = it.select_one(".job-item__kind")
                    city = city_el.get_text(strip=True) if city_el else ""
                    loc = city
                    out.append(self._mk(
                        titulo=title, empresa=company_el.get_text(strip=True) if company_el else "",
                        url=href, ubicacion=loc,
                        remoto="remoto" in loc.lower() or "remoto" in title.lower(),
                        salario="", tags=[], publicado=date_el.get_text(strip=True) if date_el else "",
                        descripcion="", fuente=self.id,
                    ))
                page += 1
        LOG.debug("%s: %d registros crudos", self.id, len(out))
        return out


# ----------------------------------------------------------------------------- FilmIndustryJobs
class FilmIndustryJobsAdapter(SourceAdapter):
    id = "filmindustryjobs"
    nombre = "FilmIndustry Jobs (cine/TV/VFX)"
    URL = "https://www.filmindustryjobs.co.uk/jobs"

    def fetch(self) -> list[dict]:
        out = []
        html = http_get(self.session, self.URL).text
        soup = BeautifulSoup(html, "lxml")
        cards = soup.select("div.fij-job-card, article.fij-job-card, div.job-listing-card")
        for c in cards:
            if len(out) >= self.max_items:
                break
            a = c.select_one("a.fij-job-card-link") or c.find("a", href=True)
            h = c.find("h3") or c.find("h2")
            title = h.get_text(strip=True) if h else (a.get_text(strip=True) if a else "")
            href = urljoin(self.URL, a["href"]) if a and a.get("href") else ""
            summary = c.select_one(".fij-job-card-summary")
            loc_el = c.find(class_=re.compile("location", re.I))
            loc = loc_el.get_text(strip=True) if loc_el else ""
            desc = summary.get_text(" ", strip=True) if summary else ""
            out.append(self._mk(
                titulo=title, empresa="", url=href, ubicacion=loc,
                remoto="remote" in (loc + desc).lower(), salario="",
                tags=[], publicado="", descripcion=desc, fuente=self.id,
            ))
        LOG.debug("%s: %d registros crudos", self.id, len(out))
        return out


# ----------------------------------------------------------------------------- FILMD (best-effort, UK)
class FilmdAdapter(SourceAdapter):
    id = "filmd"
    nombre = "FILMD (UK, best-effort)"
    URL = "https://www.filmd.co.uk/jobs"
    PATTERN = re.compile(r"redirect=/jobs/(\d+)")

    def fetch(self) -> list[dict]:
        out = []
        html = http_get(self.session, self.URL).text
        soup = BeautifulSoup(html, "lxml")
        for card in soup.select("a.glass-card"):
            if len(out) >= self.max_items:
                break
            href = card.get("href") or ""
            text = card.get_text(" · ", strip=True)
            job_id = self.PATTERN.search(href)
            real_url = f"https://www.filmd.co.uk/jobs/{job_id.group(1)}" if job_id else urljoin(self.URL, href)
            parts = [p.strip() for p in text.split("·") if p.strip()]
            title = parts[0] if parts else ""
            out.append(self._mk(
                titulo=title, empresa="", url=real_url, ubicacion="", remoto=False,
                salario="", tags=[], publicado="", descripcion=text, fuente=self.id,
            ))
        LOG.debug("%s: %d registros crudos", self.id, len(out))
        return out


# ----------------------------------------------------------------------------- Adzuna (opcional, requiere clave)
class AdzunaAdapter(SourceAdapter):
    id = "adzuna"
    nombre = "Adzuna (API oficial, ES/IE)"
    COUNTRIES = ["es", "ie", "de", "nl", "pt", "it", "fr"]
    QUERIES = ["photographer", "video editor", "content creator", "film", "camera",
               "social media", "graphic designer", "produccion audiovisual"]

    def fetch(self) -> list[dict]:
        app_id = os.environ.get("ADZUNA_APP_ID")
        app_key = os.environ.get("ADZUNA_APP_KEY")
        if not app_id or not app_key:
            LOG.warning("Adzuna: faltan ADZUNA_APP_ID/ADZUNA_APP_KEY — se omite (regístrate gratis en developer.adzuna.com)")
            return []
        pairs = [(c, q) for c in self.COUNTRIES for q in self.QUERIES]
        if len(pairs) > self.max_items:
            pairs = pairs[: self.max_items]
        with ThreadPoolExecutor(max_workers=8) as pool:
            batches = list(pool.map(lambda cq: self._fetch_one(cq[0], cq[1], app_id, app_key), pairs))
        out = [r for b in batches for r in b][: self.max_items]
        LOG.debug("%s: %d registros crudos", self.id, len(out))
        return out

    def _fetch_one(self, country: str, q: str, app_id: str, app_key: str) -> list[dict]:
        url = (f"https://api.adzuna.com/v1/api/jobs/{country}/search/1"
               f"?app_id={app_id}&app_key={app_key}&what={quote(q)}&results_per_page=20")
        try:
            data = http_get(self.session, url).json()
        except Exception as exc:
            LOG.warning("Adzuna %s/%s falló: %s", country, q, exc)
            return []
        out = []
        for r in data.get("results", []):
            loc = "".join(l for l in [r.get("location", {}).get("area", []), r.get("location", {}).get("display_name")] if l)
            smin, smax = r.get("salary_min"), r.get("salary_max")
            rango = ""
            if smin is not None and smax is not None:
                rango = f"{smin} - {smax}"
            elif smin is not None or smax is not None:
                rango = f"{smin or smax}"
            out.append(self._mk(
                titulo=r.get("title"), empresa=r.get("company", {}).get("display_name"),
                url=r.get("redirect_url"), ubicacion=str(loc),
                remoto="remote" in str(r.get("title", "")).lower() + str(loc).lower(),
                salario=extract_salary(rango),
                tags=[t.get("label") for t in r.get("category", {}).get("tag", [])],
                publicado="", descripcion=r.get("description", ""), fuente=self.id,
            ))
        return out
