# scraper-empleos

Scraper de ofertas de empleo para portales de agencias de trabajo (ATS) en español, con
rate-limiting por host, cache HTTP en disco (24 h), reintentos con backoff y salida
estructurada en JSON. Escrito en Python 3.12, sin frameworks pesados.

## Qué hace

- Descubre portales ATS de agencias de empleo y extrae ofertas (título, empresa,
  ubicación, modalidad remoto, salario, tags, descripción).
- Curaduría data-driven: ciudades y filtros viven en `ciudades.json` y `filtros.json`
  (no en código).
- `RateLimiter` respeta un retardo mínimo por host y `http_get` reintenta con backoff
  ante HTTP 429/5xx — scraping ético con el sitio, no contra él.

## Requisitos

- Python 3.10+
- `pip install -r requirements.txt`

## Ejecutar

```bash
python -m pytest -v        # tests (sin red, deterministas)
python scraper_empleos.py  # corrida real de scraping
```

## Estructura

```
base.py            # piezas compartidas: cache, rate-limit, normalización, extracción de salario
adapters_*.py      # un adaptador por tipo de portal (ES / internacional)
scraper_empleos.py # orquestador principal
tests/             # tests deterministas (sin red) — correr con pytest
```

## Estado

Proyecto en uso real para caza de empleo; los tests cubren las piezas críticas de
normalización de texto y extracción de salarios, que son las que más se rompen cuando
cambian los portales.
