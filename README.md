# scraper-empleos

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Tests](https://img.shields.io/badge/tests-12%2F12%20green-2EAD33)
![License](https://img.shields.io/badge/license-MIT-blue)

Scraper de ofertas de empleo de portales ATS (InfoJobs, Trabajos.com e internacionales).
Rate-limit por host, cache HTTP en disco (24 h), reintentos con backoff y salida en
JSON/CSV/Markdown.

## Ejecutar

```bash
pip install -r requirements.txt
python -m pytest -v    # 12 tests, sin red
python scraper_empleos.py
```

## Organización

| Archivo | Función |
|---|---|
| `base.py` | cache, rate-limit, normalización, extracción de salarios |
| `adapters_es.py` / `adapters_intl.py` | un adaptador por tipo de portal |
| `scraper_empleos.py` | orquestador |
| `tests/` | tests deterministas de las piezas de texto |

La config vive en JSON: `ciudades.json` (ciudades objetivo) y `filtros.json`
(criterios de descarte). Se edita el JSON, no el código.

## Limitación

Los tests cubren la lógica, no el scraping en vivo. Si un portal cambia su HTML,
el adaptador correspondiente necesita ajuste.
