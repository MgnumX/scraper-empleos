#!/usr/bin/env python3
"""
ats_empresas.py — Adapters ATS (Lever + Greenhouse + Workable + Teamtailor).

Apuntan directo a las APIs públicas JSON / JSON-LD de los sistemas de selección:
  - Lever      https://api.lever.co/v0/postings/{cuenta}?mode=json
  - Greenhouse https://boards-api.greenhouse.io/v1/boards/{cuenta}/jobs
  - Workable   https://apply.workable.com/api/v1/widget/accounts/{cuenta}
  - Teamtailor {dominio}/jobs/{id}-{slug}  (JSON-LD JobPosting en el detalle)

Cuentas en ats_empresas.json:
  {"lever": [...], "greenhouse": [...],
   "workable": [...], "teamtailor": [{"cuenta": "lunar", "dominio": "jobs.lunar.app"}]}
"""

import json
import logging
import os
import re
from urllib.parse import urljoin

from base import SourceAdapter, http_get
from bs4 import BeautifulSoup

LOG = logging.getLogger("scraper_empleos")

ATS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ats_empresas.json")

re_job_id = re.compile(r"/jobs/\d+")


def load_cuentas() -> dict:
    try:
        with open(ATS_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


CUENTAS = load_cuentas()


class LeverAdapter(SourceAdapter):
    id = "lever"
    nombre = "Lever (ATS, API pública)"
    API = "https://api.lever.co/v0/postings/{cuenta}?mode=json"

    def fetch(self) -> list[dict]:
        out = []
        for cuenta in CUENTAS.get("lever", []):
            if len(out) >= self.max_items:
                break
            try:
                data = http_get(self.session, self.API.format(cuenta=cuenta)).json()
            except Exception as exc:
                LOG.warning("Lever %s falló: %s", cuenta, exc)
                continue
            for j in data:
                if len(out) >= self.max_items:
                    break
                cats = j.get("categories", {}) or {}
                loc = cats.get("location") or ""
                commit = cats.get("commitment") or ""
                remoto = "remote" in loc.lower() or "remote" in commit.lower()
                out.append(self._mk(
                    titulo=j.get("text") or j.get("headline") or "",
                    empresa=cuenta,
                    url=j.get("hostedUrl") or j.get("applyUrl") or "",
                    ubicacion=loc,
                    remoto=remoto,
                    salario="",
                    tags=[], publicado=j.get("createdAt") or "",
                    descripcion=j.get("descriptionPlain") or j.get("descriptionBodyPlain") or "",
                    fuente=self.id,
                ))
        LOG.info("  Lever: %d registros crudos", len(out))
        return out


class GreenhouseAdapter(SourceAdapter):
    id = "greenhouse"
    nombre = "Greenhouse (ATS, API pública)"
    API = "https://boards-api.greenhouse.io/v1/boards/{cuenta}/jobs"

    def fetch(self) -> list[dict]:
        out = []
        for cuenta in CUENTAS.get("greenhouse", []):
            if len(out) >= self.max_items:
                break
            try:
                data = http_get(self.session, self.API.format(cuenta=cuenta)).json()
            except Exception as exc:
                LOG.warning("Greenhouse %s falló: %s", cuenta, exc)
                continue
            for j in data.get("jobs", []):
                if len(out) >= self.max_items:
                    break
                loc = j.get("location", {}).get("name") or ""
                remoto = "remote" in loc.lower()
                out.append(self._mk(
                    titulo=j.get("title") or "",
                    empresa=j.get("company_name") or cuenta,
                    url=j.get("absolute_url") or "",
                    ubicacion=loc,
                    remoto=remoto,
                    salario="",
                    tags=[], publicado=j.get("updated_at") or j.get("first_published") or "",
                    descripcion="",  # la descripción requiere 1 GET extra por puesto; se deja al enriquecimiento
                    fuente=self.id,
                ))
        LOG.info("  Greenhouse: %d registros crudos", len(out))
        return out


class WorkableAdapter(SourceAdapter):
    id = "workable"
    nombre = "Workable (ATS, API widget pública)"
    API = "https://apply.workable.com/api/v1/widget/accounts/{cuenta}"

    def fetch(self) -> list[dict]:
        out = []
        for cuenta in CUENTAS.get("workable", []):
            if len(out) >= self.max_items:
                break
            try:
                data = http_get(self.session, self.API.format(cuenta=cuenta)).json()
            except Exception as exc:
                LOG.warning("Workable %s falló: %s", cuenta, exc)
                continue
            jobs = data.get("jobs", []) or []
            if not jobs:
                # la cuenta existe pero no tiene vacantes ahora — se queda registrada para futuras pasadas
                LOG.info("  Workable %s: cuenta OK, 0 vacantes activas (se conserva en el registro)", cuenta)
            for j in jobs:
                if len(out) >= self.max_items:
                    break
                loc = " ".join(x for x in [j.get("city"), j.get("state"), j.get("country")] if x)
                # telecommuting=true -> remoto (crítico: si no, el filtro de distancia lo descartaría)
                remoto = bool(j.get("telecommuting")) or "remote" in (j.get("workplace_type") or "").lower()
                out.append(self._mk(
                    titulo=j.get("title") or "",
                    empresa=j.get("company") or cuenta,
                    url=j.get("url") or "",
                    ubicacion=loc,
                    remoto=remoto,
                    salario="",
                    tags=[], publicado=j.get("published_on") or "",
                    descripcion=j.get("description") or "",
                    fuente=self.id,
                ))
        LOG.info("  Workable: %d registros crudos", len(out))
        return out


class TeamtailorAdapter(SourceAdapter):
    id = "teamtailor"
    nombre = "Teamtailor (ATS, JSON-LD JobPosting)"

    def fetch(self) -> list[dict]:
        out = []
        for reg in CUENTAS.get("teamtailor", []):
            if len(out) >= self.max_items:
                break
            cuenta = reg.get("cuenta") if isinstance(reg, dict) else reg
            dominio = reg.get("dominio") if isinstance(reg, dict) else f"{cuenta}.teamtailor.com"
            try:
                html = http_get(self.session, f"https://{dominio}/jobs").text
            except Exception as exc:
                LOG.warning("Teamtailor %s falló: %s", cuenta, exc)
                continue
            soup = BeautifulSoup(html, "lxml")
            links = [a.get("href") for a in soup.select("a[href*='/jobs/']")
                     if re_job_id.search(a.get("href") or "")]
            if not links:
                LOG.info("  Teamtailor %s: 0 vacantes activas (se conserva en el registro)", cuenta)
            for href in links[:self.max_items]:
                if len(out) >= self.max_items:
                    break
                url = urljoin(f"https://{dominio}/", href)
                rec = self._job_detalle(cuenta, url)
                if rec:
                    out.append(rec)
        LOG.info("  Teamtailor: %d registros crudos", len(out))
        return out

    def _job_detalle(self, cuenta: str, url: str) -> dict | None:
        try:
            html = http_get(self.session, url).text
        except Exception as exc:
            LOG.warning("Teamtailor detalle falló %s: %s", url, exc)
            return None
        soup = BeautifulSoup(html, "lxml")
        for script in soup.select("script[type='application/ld+json']"):
            try:
                import json
                d = json.loads(script.string or "")
            except (ValueError, TypeError):
                continue
            items = d if isinstance(d, list) else [d]
            for it in items:
                if not isinstance(it, dict) or it.get("@type") != "JobPosting":
                    continue
                locs = it.get("jobLocation") or []
                if isinstance(locs, dict):
                    locs = [locs]
                ciudades = []
                for loc in locs:
                    addr = loc.get("address") if isinstance(loc, dict) else None
                    if isinstance(addr, dict) and addr.get("addressLocality"):
                        ciudades.append(addr["addressLocality"])
                org = it.get("hiringOrganization") or {}
                if not isinstance(org, dict):
                    org = {}
                ubicacion = ", ".join(dict.fromkeys(ciudades))
                remoto = it.get("jobLocationType") == "TELECOMMUTE" or "remote" in ubicacion.lower()
                return self._mk(
                    titulo=it.get("title") or "",
                    empresa=org.get("name") or cuenta,
                    url=url,
                    ubicacion=ubicacion,
                    remoto=remoto,
                    salario="",
                    tags=[], publicado=it.get("datePosted") or "",
                    descripcion=it.get("description") or "",
                    fuente=self.id,
                )
        return None


def _registrar_cuenta(plataforma: str, cuenta, dominio=None, archivo=None):
    """Añade una cuenta al registro (persistente) si no existe ya."""
    ruta = archivo or ATS_FILE
    try:
        with open(ruta, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        data = {}
    if plataforma == "teamtailor":
        for r in data.get("teamtailor", []):
            if r.get("cuenta") == cuenta:
                return
        data.setdefault("teamtailor", []).append({"cuenta": cuenta, "dominio": dominio or f"{cuenta}.teamtailor.com"})
    else:
        if cuenta not in data.get(plataforma, []):
            data.setdefault(plataforma, []).append(cuenta)
    with open(ruta, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    LOG.info("  Registrada cuenta %s en %s (%s)", cuenta, plataforma, os.path.basename(ruta))
