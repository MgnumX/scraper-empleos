#!/usr/bin/env python3
"""
adapters_es.py — Fuentes españolas para scraper_empleos.py (InfoJobs + Trabajos.com).

Modo ciudad (solo las 3 ciudades curadas: Valencia, Málaga, A Coruña):
  - InfoJobs  https://www.infojobs.net/ofertas-trabajo/{keyword}/en/{ciudad}  (filtro en la fuente)
  - Trabajos  https://www.trabajos.com/ofertas-empleo-{ciudad}                (página por ciudad + paginación)

Verificado en vivo: /en/valencia devuelve solo ofertas de la provincia; trabajos a-coruna/malaga-ciudad/valencia
devuelven decenas de tarjetas con paginación "1 2 Siguiente".
"""

import re
import unicodedata
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from base import SourceAdapter, TARGET_CITIES, http_get

LOG = __import__("logging").getLogger("scraper_empleos")


def slug(keyword: str) -> str:
    s = unicodedata.normalize("NFKD", keyword)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s


class InfojobsAdapter(SourceAdapter):
    id = "infojobs"
    nombre = "InfoJobs (España, 3 ciudades)"
    BASE = "https://www.infojobs.net"
    KEYWORDS = [
        "fotografo", "fotografia", "camara", "cine", "video", "editor de video",
        "contenido", "content creator", "creador de contenido", "creativo",
        "social media", "community manager", "produccion audiovisual", "audiovisual",
        "disenador grafico", "direccion de fotografia",
        "fotografo rodaje", "operador camara", "ayudante camara", "editor documental",
        "colorista", "festival de cine", "audiovisual documental",
    ]
    MAX_PAGES = 1  # ?page=2 en el modo ciudad sale del filtro de ciudad (muestra feed global)

    def _parse_page(self, out, html, kw, ciudad_slug, cap):
        soup = BeautifulSoup(html, "lxml")
        items = [it for it in soup.select("li.ij-OfferList-offerCardItem")
                 if it.select_one("[class*='description-title-link']")]
        added = 0
        for it in items:
            if added >= cap:
                break
            title_el = it.select_one("[class*='description-title-link']")
            href = ""
            if title_el:
                href = title_el.get("href") or ""
            if not href:
                link = it.select_one("a[href*='infojobs.net'][href*='/of-']")
                href = link.get("href") if link else ""
            full_url = urljoin(self.BASE, href) if href else ""
            emp_el = it.select_one(".ij-OfferCardContent-description-subtitle-link")
            sal_el = it.select_one(".ij-OfferCardContent-description-salary-info")
            loc_el = it.select_one(".ij-OfferCardContent-description-list-item-truncate")
            desc_el = it.select_one("[class*='description-description']")
            date_el = it.select_one(".ij-FormatterSincedate")
            card_text = it.get_text(" ", strip=True).lower()
            remoto = ("remoto" in card_text and "en remoto" in card_text) or \
                     "remoto" in (title_el.get_text(strip=True) + card_text)
            out.append(self._mk(
                titulo=title_el.get_text(strip=True),
                empresa=emp_el.get_text(strip=True) if emp_el else "",
                url=full_url,
                ubicacion=loc_el.get_text(" ", strip=True) if loc_el else "",
                remoto=remoto,
                salario=sal_el.get_text(" ", strip=True).replace("\xa0", " ") if sal_el else "",
                tags=[], publicado=date_el.get_text(strip=True) if date_el else "",
                descripcion=desc_el.get_text(" ", strip=True) if desc_el else "",
                fuente=self.id, ciudad_objetivo=ciudad_slug,
            ))
            added += 1
        return len(items)

    def fetch(self) -> list[dict]:
        out = []
        total_cap = self.max_items * len(self.ciudades)
        for ciudad in [c for c in TARGET_CITIES if c["slug"] in self.ciudades]:
            if len(out) >= total_cap:
                break
            city_n = 0
            ciudad_con_resultados = False
            for kw in self.KEYWORDS:
                if city_n >= self.max_items:
                    break
                for page in range(1, self.MAX_PAGES + 1):
                    if city_n >= self.max_items or len(out) >= total_cap:
                        break
                    url = f"{self.BASE}/ofertas-trabajo/{slug(kw)}/{ciudad['slug']}"
                    if page > 1:
                        url += f"?page={page}"
                    try:
                        html = http_get(self.session, url).text
                    except Exception as exc:
                        LOG.warning("InfoJobs falló %s/%s (pág %s): %s", kw, ciudad["slug"], page, exc)
                        break
                    before = len(out)
                    n = self._parse_page(out, html, kw, ciudad["slug"], self.max_items - city_n)
                    city_n += len(out) - before
                    if n > 0:
                        ciudad_con_resultados = True
                    if n == 0:
                        break
            # B4: si NINGÚN keyword devolvió nada en toda la ciudad -> posible bloqueo/cambio de HTML
            if not ciudad_con_resultados:
                LOG.warning("  ⚠️ InfoJobs %s: 0 resultados en todos los keywords — ¿bloqueo/captcha o cambio de HTML?", ciudad["slug"])
        LOG.info("  InfoJobs: %d registros crudos (%d por ciudad)", len(out), self.max_items)
        return out


class TrabajosAdapter(SourceAdapter):
    id = "trabajos"
    nombre = "Trabajos.com (España, 3 ciudades)"
    BASE = "https://www.trabajos.com"
    # slug de la URL por ciudad (verificado: valencia, malaga-ciudad, a-coruna, alicante, murcia, sevilla, zaragoza)
    CITY_PATHS = {
        "valencia": "ofertas-empleo-valencia",
        "malaga": "ofertas-empleo-malaga-ciudad",
        "a-coruna": "ofertas-empleo-a-coruna",
        "alicante": "ofertas-empleo-alicante",
        "murcia": "ofertas-empleo-murcia",
        "sevilla": "ofertas-empleo-sevilla",
        "zaragoza": "ofertas-empleo-zaragoza",
    }
    MAX_PAGES = 4

    def _parse_page(self, out, html, ciudad_slug, cap):
        soup = BeautifulSoup(html, "lxml")
        cards = soup.select("div.listado2014.card.oferta")
        added = 0
        for c in cards:
            if added >= cap:
                break
            a = c.select_one("a.oferta")
            if not a:
                continue
            title = a.get("title") or a.get_text(strip=True)
            href = a.get("href") or ""
            emp_el = c.select_one("a.empresa span") or c.select_one(".empresa")
            loc_el = c.select_one(".location")
            date_el = c.select_one(".fecha")
            desc_el = c.select_one(".doextended")
            loc = loc_el.get_text(" ", strip=True) if loc_el else ""
            out.append(self._mk(
                titulo=title, empresa=emp_el.get_text(strip=True) if emp_el else "",
                url=urljoin(self.BASE, href) if href else "",
                ubicacion=loc,
                remoto="remoto" in (loc + title).lower(),
                salario="", tags=[], publicado=date_el.get_text(strip=True) if date_el else "",
                descripcion=desc_el.get_text(" ", strip=True) if desc_el else "",
                fuente=self.id, ciudad_objetivo=ciudad_slug,
            ))
            added += 1
        return cards

    def _next_url(self, soup) -> str | None:
        """Sigue el enlace 'Siguiente' del paginador (lleva CADENA...&DESDE=...)"""
        for a in soup.select(".paginacion a"):
            if "siguiente" in a.get_text(strip=True).lower():
                href = a.get("href")
                return urljoin(self.BASE, href) if href else None
        return None

    def fetch(self) -> list[dict]:
        out = []
        total_cap = self.max_items * len(self.ciudades)
        for ciudad in [c for c in TARGET_CITIES if c["slug"] in self.ciudades]:
            if len(out) >= total_cap:
                break
            path = self.CITY_PATHS.get(ciudad["slug"])
            if not path:
                continue
            url = f"{self.BASE}/{path}"
            city_n = 0
            ciudad_con_resultados = False
            for page in range(1, self.MAX_PAGES + 1):
                if city_n >= self.max_items or len(out) >= total_cap:
                    break
                try:
                    html = http_get(self.session, url).text
                except Exception as exc:
                    LOG.warning("Trabajos falló %s (pág %s): %s", ciudad["slug"], page, exc)
                    break
                soup = BeautifulSoup(html, "lxml")
                before = len(out)
                self._parse_page(out, html, ciudad["slug"], self.max_items - city_n)
                if len(out) > before:
                    ciudad_con_resultados = True
                city_n += len(out) - before
                nxt = self._next_url(soup)
                if not nxt:
                    break
                url = nxt
            # B4: página de ciudad sin ninguna oferta -> posible bloqueo/cambio de HTML
            if not ciudad_con_resultados:
                LOG.warning("  ⚠️ Trabajos %s: 0 ofertas — ¿bloqueo/captcha o cambio de HTML?", ciudad["slug"])
        LOG.info("  Trabajos: %d registros crudos (%d por ciudad)", len(out), self.max_items)
        return out
