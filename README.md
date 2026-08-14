# scraper-empleos

Scraper de ofertas de empleo publicado por portales ATS (InfoJobs, Trabajos.com y
fuentes internacionales). Rate-limit por host, cache HTTP en disco (24 h), reintentos
con backoff y salida en JSON/CSV/Markdown. Python 3.12.

## Requisitos

- Python 3.10+
- `pip install -r requirements.txt`

## Ejecutar

```bash
python -m pytest -v        # 12 tests, sin red
python scraper_empleos.py  # corrida real
```

## Cómo está organizado

| Archivo | Función |
|---|---|
| `base.py` | cache, rate-limit, normalización, extracción de salarios |
| `adapters_es.py` / `adapters_intl.py` | un adaptador por tipo de portal |
| `scraper_empleos.py` | orquestador |
| `tests/` | tests deterministas de las piezas de texto |

La config vive en JSON: `ciudades.json` (ciudades objetivo) y `filtros.json` (criterios
de descarte). Editar un JSON, no el código.

## Nota sobre los portales

Los tests cubren la lógica, no el scraping en vivo. Si un portal cambia su HTML, el
adaptador correspondiente necesita ajuste.

## Licencia

MIT
