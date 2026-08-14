#!/usr/bin/env python3
"""
scoring.py — Sistema de scoring 0-100 para ofertas de el candidato.

Dimensiones (suman 100):
  Ubicación (35) · Afinidad de perfil (30) · Salario (15) · Accesibilidad (10) · Recencia (10)

Cada oferta recibe:
  - score: int 0-100
  - score_razones: lista de motivos legibles (para auditar por qué quedó arriba/abajo)

Reglas clave:
  - Un trabajo presencial en ciudad objetivo >= remoto genérico (no duplicamos modalidad).
  - "Sin salario" = neutro (no castiga: la mayoría de ofertas buenas no publican salario).
  - Becas/prácticas bajan el score (pasan el filtro pero no pagan lo que el candidato necesita).
  - Requisito de idioma alto (C1/nativo/alemán) resta.
  - La fuente del portal NO cuenta (no mide la oferta).
"""

import re
from datetime import datetime, timezone

# Normalización de matching y config de filtros (compartidos desde base.py, sin import circular)
from base import normalize_match, FILTROS  # noqa: E402

# ----------------------------------------------------------------------------- keywords por peso
STRONG_KEYWORDS = [
    "fotografa", "fotografo", "fotografia", "fotografía", "photographer", "photography",
    "social media", "community manager", "content creator", "creador de contenido",
    "creadora de contenido", "media manager", "content manager", "marketing digital",
    "disenador", "disenadora", "diseñador", "diseñadora", "graphic designer",
    "graphic design", "diseño grafico", "diseño gráfico", "direccion de fotografia",
    "dirección de fotografía", "director of photography", "cinematographer",
    "cinematografia", "cinematografía", "dop", "video editor", "editor de video",
    "editora de video", "editor audiovisual", "videographer", "video content",
    "produccion audiovisual", "producción audiovisual", "productor", "productora",
    "producer", "multimedia", "diseñador grafico", "disenador grafico",
]
MEDIUM_KEYWORDS = [
    "video", "vídeo", "camara", "cámara", "camera", "film", "cine", "cineasta",
    "rodaje", "shooting", "grabacion", "grabación", "recording", "edicion",
    "edición", "editing", "post-produccion", "post-producción", "post production",
    "postproduccion", "montaje", "motion graphics", "after effects", "premiere",
    "contenido", "content", "set", "plató", "broadcast", "streaming", "iluminacion",
    "iluminación", "lighting", "audio visual", "audiovisual", "tecnico audiovisual",
    "técnico audiovisual", "creative", "creativo", "creativa",
]

# ----------------------------------------------------------------------------- ubicación
# TODO el config de ciudades (tokens exactos, labels) deriva de ciudades.json
from base import CITY_LABELS, TARGET_CITIES as _TC  # noqa: E402

TARGET_CITIES = set()
EXACT_CITY_TOKENS = {}
for _c in _TC:
    TARGET_CITIES.update(_c["tokens"])
    EXACT_CITY_TOKENS[_c["slug"]] = _c["tokens"]

# Ciudades/hubs UE (para ubicación no-española)
EU_CITIES = {
    "lisbon", "lisboa", "porto", "valletta", "sliema", "st julian", "gżira",
    "limassol", "nicosia", "prague", "praga", "berlin", "berlín", "munich",
    "münchen", "cologne", "amsterdam", "dublin", "rome", "roma", "milan",
    "milano", "brussels", "bruselas", "paris", "warsaw", "varsovia", "warszawa",
    "vienna", "viena", "athens", "helsinki", "stockholm", "oslo", "copenhagen",
    "madrid", "barcelona", "bilbao", "granada", "pamplona", "sitges",
    "torrejón", "torrejon", "meliana", "jaén", "jaen",
}
EU_COUNTRIES = {
    "austria", "belgium", "bulgaria", "croatia", "cyprus", "czechia", "czech",
    "denmark", "estonia", "finland", "france", "germany", "greece", "hungary",
    "ireland", "italy", "latvia", "lithuania", "luxembourg", "malta", "netherlands",
    "poland", "portugal", "romania", "slovakia", "slovenia", "spain", "espana",
    "españa", "sweden", "norway", "switzerland", "suiza", "iceland",
}
REMOTE_TOKENS = {"remote", "remoto", "anywhere", "worldwide", "global", "eu", "europe",
                 "eea", "european union", "en remoto", "a distancia",
                 "work from anywhere", "100% remoto"}

LANG_PENALTY_RE = re.compile(
    r"ingl[ée]s\s*(c1|c2|nativo|fluido|avanzado|biling)|"
    r"english\s*(fluent|native|c1|c2)|"
    r"al[ée]m[aá]n|deutsch|german|"
    r"franc[ée]s\s*(c1|c2|nativo|fluido)",
    re.IGNORECASE,
)

BECA_RE = re.compile(r"\bbeca\b|\bpracticas?\b|\bprácticas?\b|internship|\btrainee\b|\bbecari", re.IGNORECASE)
# frases que contienen "prácticas" pero NO son becas/prácticas laborales
BECA_FALSOS_POSITIVOS = re.compile(
    r"buenas pr[aá]cticas|mejores pr[aá]cticas|pr[aá]cticas de cada plataforma|"
    r"pr[aá]cticas de la industria|pr[aá]cticas del sector|pr[aá]cticas recomendadas",
    re.IGNORECASE,
)


def es_beca(blob: str) -> bool:
    """True si el texto indica beca/prácticas laborales (ignorando 'buenas prácticas' y similares)."""
    limpio = BECA_FALSOS_POSITIVOS.sub("", blob)
    return bool(BECA_RE.search(limpio))


# ----------------------------------------------------------------------------- recencia
def parse_days_ago(publicado: str | None) -> int | None:
    """Convierte la fecha de publicación a días transcurridos (None si no se puede)."""
    if not publicado:
        return None
    p = publicado.strip()
    # "Hace 2d", "Hace 3 h", "Hace 2 semanas"
    m = re.search(r"hace\s*(\d+)\s*(d|días|dias|día|h|horas|semanas|meses|mes)", p, re.I)
    if m:
        n = int(m.group(1))
        u = m.group(2).lower()
        mult = {"d": 1, "días": 1, "dias": 1, "día": 1, "h": 1 / 24, "horas": 1 / 24,
                "semanas": 7, "meses": 30, "mes": 30}
        return int(n * mult.get(u, 1))
    # fecha ISO (remotive/arbeitnow)
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(p[:19], fmt).replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - dt).days
        except ValueError:
            pass
    # "05/08/2026" (Trabajos) o "30.07.2026" (Domestika)
    for fmt in ("%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(p[:10], fmt).replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - dt).days
        except ValueError:
            pass
    return None


def recencia_points(days: int | None) -> tuple[int, str]:
    if days is None:
        return 3, "fecha no disponible +3"
    if days <= 7:
        return 10, f"publicado hace {days}d +10"
    if days <= 30:
        return 6, f"publicado hace {days}d +6"
    return 3, f"publicado hace {days}d +3"


# ----------------------------------------------------------------------------- salario
SALARIO_MIN_DEFAULT = 1850


# B3: unidades de salario → conversión a mensual equivalente
UNIDAD_HORA = re.compile(
    r"/\s*(hora|h)\b|\bpor\s+hora\b|\bper\s+hour\b", re.I)  # hora
UNIDAD_SEM = re.compile(r"/\s*(semana|week)\b|\bpor\s+semana\b", re.I)
UNIDAD_DIA = re.compile(r"/\s*(d[ií]a|day)\b|\bpor\s+d[ií]a\b", re.I)
UNIDAD_ANIO = re.compile(r"/\s*(a[nñ]o|ano|year)\b|\bpor\s+a[nñ]o\b|\banual\b|\bsalario\s+anual\b", re.I)


def _extract_salary_numbers(salario: str) -> list[float]:
    """Números crudos del salario (sin interpretar unidad)."""
    if not salario:
        return []
    nums = []
    for m in re.finditer(r"\d[\d.,]*", salario):
        s = m.group(0)
        if s.count(",") == 1 and s.count(".") == 0 and len(s) >= 5:
            s = s.replace(",", "")  # 1.234 (miles) o 14000 suelto
        elif s.count(".") >= 1 and s.count(",") == 0:
            s = s.replace(".", "")
        s = s.replace(",", ".")
        try:
            nums.append(float(s))
        except ValueError:
            continue
    return nums


def salario_mensual(salario: str) -> float | None:
    """Convierte el salario publicado a €/mes aproximado (None si no se puede estimar).

    Detecta la unidad de la cadena: hora (×160h), semana (×4.33), día (×22),
    año (÷12). Sin unidad se asume mensual, salvo números >= 20000 (anual)."""
    if not salario:
        return None
    low = salario.lower()
    nums = _extract_salary_numbers(salario)
    if not nums:
        return None
    # mejor caso del rango = tope; la trampa salarial se mide por el tope prometido
    v = max(nums)
    if UNIDAD_HORA.search(low):
        return v * 160
    if UNIDAD_SEM.search(low):
        return v * 4.33
    if UNIDAD_DIA.search(low):
        return v * 22
    if UNIDAD_ANIO.search(low):
        return v / 12
    if v >= 20000:  # anual sin unidad explícita
        return v / 12
    return v


def salario_min_mensual(salario: str) -> float | None:
    """Mínimo del rango salarial a €/mes (para filtro de trampa: lo que realmente se paga)."""
    if not salario:
        return None
    low = salario.lower()
    nums = _extract_salary_numbers(salario)
    if not nums:
        return None
    v = min(nums)
    if UNIDAD_HORA.search(low):
        return v * 160
    if UNIDAD_SEM.search(low):
        return v * 4.33
    if UNIDAD_DIA.search(low):
        return v * 22
    if UNIDAD_ANIO.search(low):
        return v / 12
    if v >= 20000:
        return v / 12
    return v


def salario_points(salario: str, min_mes: float = SALARIO_MIN_DEFAULT) -> tuple[int, str]:
    mensual = salario_mensual(salario)
    if mensual is None:
        return 8, "sin salario publicado +8 (neutro)"
    if mensual >= min_mes:
        return 15, f"salario {salario} (≈{int(mensual):,}/mes) ≥ {int(min_mes):,} +15"
    if mensual >= 1500:
        return 10, f"salario {salario} (≈{int(mensual):,}/mes) +10"
    return 5, f"salario bajo {salario} (≈{int(mensual):,}/mes) +5"


# ----------------------------------------------------------------------------- afinidad
def afinidad_points(rec: dict) -> tuple[int, str]:
    blob = f"{rec.get('titulo', '')} {rec.get('empresa', '')}".lower()
    strong = sum(1 for kw in STRONG_KEYWORDS if kw in blob)
    medium = sum(1 for kw in MEDIUM_KEYWORDS if kw in blob)
    if strong >= 2:
        return 30, f"2+ keywords de perfil ({strong}) +30"
    if strong == 1:
        return 20, "1 keyword de perfil +20"
    if medium >= 1:
        return 12, f"keyword genérica ({medium}) +12"
    return 5, "sin keyword relevante +5"


# ----------------------------------------------------------------------------- ubicación
def ubicacion_points(rec: dict) -> tuple[int, str]:
    loc = (rec.get("ubicacion", "") or "").lower()
    slug = rec.get("ciudad_objetivo")
    if slug in EXACT_CITY_TOKENS:
        # ciudad exacta: el primer segmento de la ubicación ES la ciudad
        first = re.split(r"[,/]", loc)[0].strip() if loc else ""
        exact = EXACT_CITY_TOKENS[slug]
        es_exacta = first in exact or any(t in first for t in exact if " " in t)
        if es_exacta:
            return 35, f"en {CITY_LABELS[slug]} ciudad +35 ({loc or slug})"
        return 30, f"área de {CITY_LABELS[slug]} +30 ({loc or slug})"
    # fallback legacy (modo --ubicacion todo: sin ciudad objetivo etiquetada)
    has_remote = bool(rec.get("remoto")) or any(t in loc for t in REMOTE_TOKENS)
    has_target = any(t in loc for t in TARGET_CITIES)
    has_eu_city = any(t in loc for t in EU_CITIES)
    has_eu_country = any(t in loc for t in EU_COUNTRIES)
    if has_target:
        return 35, f"ubicación ciudad objetivo +35 ({loc})"
    if has_remote:
        return 28, "remoto +28"
    if has_eu_country or has_eu_city:
        # España entra aquí vía EU_COUNTRIES, pero queremos distinguir España de resto UE
        if "esp" in loc or "spain" in loc:
            return 20, f"España (otra ciudad) +20 ({loc})"
        return 10, f"UE (no España) +10 ({loc})"
    if not loc:
        return 15, "sin ubicación +15 (neutro)"
    return 5, f"ubicación no reconocida +5 ({loc})"


# ----------------------------------------------------------------------------- score total
def bonus_audiovisual(rec: dict, cfg: dict | None = None) -> tuple[int, str]:
    """Bonus de industria cine/postproducción (config en filtros.json → bonus_industria/bonus_descripcion).

    +25: título/empresa menciona productora de cine/estudio post/festival Y hay contexto audiovisual
         en la misma oferta (guard anti-falso-positivo: 'empresa del sector audiovisual' que contrata
         ingenieros de telecomunicaciones NO debe sumar).
    +20: la descripción menciona rodaje/largometraje/documental/DaVinci/foto fija, etc."""
    if cfg is None:
        cfg = {}
    b_industria = cfg.get("bonus_industria", {})
    b_desc = cfg.get("bonus_descripcion", {})
    tit_emp = normalize_match(f"{rec.get('titulo', '')} {rec.get('empresa', '')}")
    blob = normalize_match(" ".join([
        rec.get("titulo", ""), rec.get("empresa", ""),
        rec.get("descripcion", ""), rec.get("descripcion_completa", ""),
    ]))

    pts = 0
    razones = []

    if b_industria:
        t_emp = b_industria.get("titulo_empresa", [])
        ctx = b_industria.get("contexto", [])
        p_emp = b_industria.get("pts", 25)
        # guard: exige título/empresa productora Y contexto cine en toda la oferta
        if any(re.search(r"\b" + re.escape(normalize_match(x)) + r"\b", tit_emp) for x in t_emp):
            if any(re.search(r"\b" + re.escape(normalize_match(x)) + r"\b", blob) for x in ctx):
                pts += p_emp
                razones.append(f"industria cine/postproducción +{p_emp}")

    if b_desc:
        kws = b_desc.get("keywords", [])
        p_desc = b_desc.get("pts", 20)
        hit = next((x for x in kws if re.search(r"\b" + re.escape(normalize_match(x)) + r"\b", blob)), None)
        if hit:
            pts += p_desc
            razones.append(f"descripción audiovisual ({hit}) +{p_desc}")

    return pts, "; ".join(razones)


def detectar_avisos(rec: dict, cfg: dict | None = None) -> list[str]:
    """Avisos de riesgo (config en filtros.json → avisos).

    Cada regla define grupos de keywords; si la descripción matchea N grupos distintos
    (>= min_grupos), se emite el aviso con su penalización. Nunca descarta — solo señala.
    """
    if cfg is None:
        cfg = {}
    reglas = cfg.get("avisos", [])
    if not reglas:
        return []
    blob = normalize_match(" ".join([
        rec.get("titulo", ""), rec.get("empresa", ""),
        rec.get("descripcion", ""), rec.get("descripcion_completa", ""),
    ]))
    avisos: list[str] = []
    for regla in reglas:
        grupos = regla.get("grupos", {})
        min_g = regla.get("min_grupos", 1)
        pts = regla.get("pts", 0)
        activos = 0
        detalles = []
        for nombre, kws in grupos.items():
            if any(re.search(r"\b" + re.escape(normalize_match(x)) + r"\b", blob) for x in kws):
                activos += 1
                detalles.append(nombre)
        if activos >= min_g:
            tag = f"{regla.get('id', 'aviso')} −{abs(pts)}" if pts else regla.get("id", "aviso")
            avisos.append(tag)
    rec["avisos"] = avisos
    return avisos


def score_offer(rec: dict, salario_min_mes: float = SALARIO_MIN_DEFAULT) -> dict:
    razones: list[str] = []

    pts, ra = ubicacion_points(rec)
    total, razones = pts, [ra]

    pts, ra = afinidad_points(rec)
    total += pts
    razones.append(ra)

    pts, ra = salario_points(rec.get("salario", ""), salario_min_mes)
    total += pts
    razones.append(ra)

    # Accesibilidad: becas/prácticas bajan; idioma alto resta
    acc = 10
    blob = f"{rec.get('titulo', '')} {rec.get('descripcion', '')} {rec.get('descripcion_completa', '')}"
    if es_beca(blob):
        acc = 3
        razones.append("beca/prácticas/internship −7")
    else:
        razones.append("contrato normal +10")
    if LANG_PENALTY_RE.search(blob):
        acc = max(0, acc - 5)
        razones.append("exige idioma alto (C1/nativo/alemán) −5")
    total += acc

    pts, ra = recencia_points(parse_days_ago(rec.get("publicado", "")))
    total += pts
    razones.append(ra)

    # Bonus audiovisual (industria + descripción) — config en filtros.json
    bpts, bra = bonus_audiovisual(rec, FILTROS)
    total += bpts
    if bra:
        razones.append(bra)

    # Avisos de riesgo (multirol, eventos...) — config en filtros.json; señalizan, no descartan
    avisos = detectar_avisos(rec, FILTROS)
    if avisos:
        for av in avisos:
            m = re.search(r"−(\d+)$", av)
            if m:
                total -= int(m.group(1))
                razones.append(f"aviso {av}")
            else:
                razones.append(f"aviso {av}")

    # Penalización "banco ghost": InfoJobs tiene alta competencia y baja tasa de respuesta
    if rec.get("fuente") == "infojobs":
        total -= 10
        razones.append("InfoJobs banco ghost −10")
    inscritos = rec.get("inscritos")
    if inscritos is not None and inscritos >= 50:
        total -= 10
        razones.append(f"{inscritos} inscritos (alta competencia) −10")

    # Clamp [0, 100]: ni negativo por descuentos, ni >100 por bonus
    rec["score"] = max(0, min(100, int(round(total))))
    rec["score_razones"] = razones
    return rec
