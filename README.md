# scraper-empleos

Config-driven Python ATS job scraper separating target cities and exclusion filters into JSON behind a 24-hour HTTP disk cache, per-host rate limiting, and backoff retries.

[![Tests](https://github.com/MgnumX/scraper-empleos/actions/workflows/tests.yml/badge.svg)](https://github.com/MgnumX/scraper-empleos/actions/workflows/tests.yml)

**Case study:** [mgnumx.github.io/work/scraper-empleos](https://mgnumx.github.io/work/scraper-empleos/)

## Status

Verified with 12 deterministic offline tests. Largely superseded by [jobs-es](https://github.com/MgnumX/jobs-es) for active Spanish job portals, SQLite deduplication, and stricter salary regression guardrails.

## Run & test

Requires Python 3.12+:

```bash
pip install -r requirements.txt
python -m pytest -v
python scraper_empleos.py
```

## Structure

| File | Role |
| --- | --- |
| `base.py` | 24h HTTP disk cache, host rate-limiting, text and salary normalization |
| `adapters_es.py` / `adapters_intl.py` | Portal-specific adapters |
| `ciudades.json` / `filtros.json` | Editable search cities and exclusion rules |
| `salidas.py` | JSON, CSV, and Markdown exporters |
| `tests/test_base.py` | 12 offline unit tests for text, gender-slash, and salary parsing |

## Limits

Unit tests cover text and salary normalization, not live portal scraping. External HTML changes require updating the matching adapter.

## License

MIT — see [LICENSE](LICENSE).
