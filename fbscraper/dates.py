"""Normalización de fechas de Facebook (interfaz móvil, es-ES / en-US).

Facebook muestra la fecha de un post de muchas formas:

    "hace 3 horas"    "5 d"        "24 nov"        "24 de noviembre de 2026"
    "Nov 24"          "22 sept 2026"               "24/11/2026"
    "13 de diciembre" (caption, ¡no es la fecha del post!)

Este módulo traduce todos esos formatos a ISO ``YYYY-MM-DD`` y descarta las
fechas imposibles (futuras), que casi siempre salen del texto del caption y no
del encabezado del post.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

MONTHS = {
    "ene": 1, "jan": 1,
    "feb": 2,
    "mar": 3,
    "abr": 4, "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "ago": 8, "aug": 8,
    "sep": 9, "sept": 9,
    "oct": 10,
    "nov": 11,
    "dic": 12, "dec": 12,
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "octubre": 10, "noviembre": 11,
    "diciembre": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}

RELATIVE_DATE_RE = re.compile(
    r"^(\d+)\s*(días|dias|día|dia|d|horas|hora|h|semanas|semana|sem|s|meses|mes|mo"
    r"|minutos|minuto|min|m|weeks|week|w|days|day|hours|hour|months|month)\b",
    re.IGNORECASE,
)
SPANISH_DATE_SHORT_RE = re.compile(
    r"^(\d{1,2})\s+(ene|feb|mar|abr|may|jun|jul|ago|sept|sep|oct|nov|dic)\b",
    re.IGNORECASE,
)
US_DATE_SHORT_RE = re.compile(
    r"^(ene|feb|mar|abr|may|jun|jul|ago|sept|sep|oct|nov|dic|jan|apr|aug|dec)"
    r"\s+(\d{1,2})(?:\s+(?:de\s+)?(\d{4}))?\b",
    re.IGNORECASE,
)
SPANISH_DATE_LONG_RE = re.compile(
    r"^(\d{1,2})\s+(?:de\s+)?(ene|feb|mar|abr|may|jun|jul|ago|sept|sep|oct|nov|dic"
    r"|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)"
    r"\s+(?:de\s+)?(\d{4})\b",
    re.IGNORECASE,
)
NUMERIC_DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")

MONTH_FULL = "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre"
MONTH_SHORT = "ene|feb|mar|abr|may|jun|jul|ago|sept|sep|oct|nov|dic"
MONTH_FULL2SHORT = {
    "enero": "ene", "febrero": "feb", "marzo": "mar", "abril": "abr",
    "mayo": "may", "junio": "jun", "julio": "jul", "agosto": "ago",
    "septiembre": "sep", "octubre": "oct", "noviembre": "nov", "diciembre": "dic",
}
REL_UNIT2SHORT = {
    "semanas": "s", "semana": "s", "weeks": "s", "week": "s", "sem": "s",
    "meses": "mes", "month": "mes", "months": "mes", "mo": "mes",
    "hours": "h", "hour": "h", "hora": "h", "horas": "h",
    "days": "d", "day": "d", "dias": "d",
    "minutes": "m", "minutos": "m", "minuto": "m", "min": "m",
}
SINGLE_REL_RE = re.compile(r"(?<!\w)(\d+)\s*([dhsw])\b", re.IGNORECASE)
WORD_REL_RE = re.compile(
    r"(\d+)\s*(semanas|semana|hours|horas|weeks|minutes|minutos|months|days|sem"
    r"|meses|mes|week|hour|day|min|minuto|month)\b",
    re.IGNORECASE,
)
WEEKDAY_RE = re.compile(
    r"^\s*(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)\b",
    re.IGNORECASE,
)
_DATE_CANDIDATES_RE = re.compile(
    r"(\b\d{1,2}\s+(?:de\s+)?(?:" + MONTH_FULL + r"|" + MONTH_SHORT + r")\.?"
    r"(?:\s+(?:de\s+)?\d{4})?)"
    r"|(\b(?:" + MONTH_SHORT + r")\s+\d{1,2}\b)"
    r"|(\b\d{1,2}/\d{1,2}/\d{4}\b)",
    re.IGNORECASE,
)


def month_number(name: str) -> int | None:
    return MONTHS.get(name.lower())


def normalize_date_raw(raw_date: str) -> str:
    """Traduce un texto de fecha de Facebook a ``YYYY-MM-DD`` (o ``""``)."""
    if not raw_date:
        return ""
    raw_date = re.sub(r"[^\w\s/]", "", str(raw_date)).strip()
    # "hace 3 d" / "Hace 2 semanas" -> "3 d" / "2 semanas"
    raw_date = re.sub(r"^\s*(hace|hace\s+un|hace\s+una)\s+", "", raw_date, flags=re.IGNORECASE)

    m = NUMERIC_DATE_RE.match(raw_date)
    if m:
        first, second, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        # Facebook es-ES usa dd/mm/aaaa; si el primer número no puede ser mes
        # (o el segundo no puede ser día) se interpreta como mm/dd/aaaa.
        if first > 12 and second <= 12:
            day, month = first, second
        else:
            day, month = second, first
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"

    m = SPANISH_DATE_LONG_RE.match(raw_date)
    if m:
        day, month_name, year = int(m.group(1)), m.group(2), int(m.group(3))
        month = month_number(month_name)
        if month and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"

    m = SPANISH_DATE_SHORT_RE.match(raw_date)
    if m:
        day, month_name = int(m.group(1)), m.group(2)
        month = month_number(month_name)
        if month and 1 <= day <= 31:
            return f"{datetime.now().year:04d}-{month:02d}-{day:02d}"

    m = US_DATE_SHORT_RE.match(raw_date)
    if m:
        month_name, day = m.group(1), int(m.group(2))
        year = int(m.group(3)) if m.lastindex and m.lastindex >= 3 and m.group(3) else datetime.now().year
        month = month_number(month_name)
        if month and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"

    m = RELATIVE_DATE_RE.match(raw_date)
    if m:
        num = int(m.group(1))
        unit = m.group(2).lower()
        today = datetime.now().date()
        if unit in ("d", "day", "days", "día", "dia", "días", "dias"):
            dt = today - timedelta(days=num)
        elif unit in ("s", "sem", "w", "week", "weeks", "semana", "semanas"):
            dt = today - timedelta(weeks=num)
        elif unit in ("mes", "mo", "month", "months", "meses"):
            dt = today - timedelta(days=num * 30)
        else:  # horas / minutos / segundos -> hoy
            dt = today
        return dt.strftime("%Y-%m-%d")

    return ""


def is_plausible_date(iso: str) -> bool:
    """True si ``iso`` es una fecha real que no cae en el futuro.

    Facebook mete fechas futuras cuando el caption anuncia una promo
    ("este viernes 13 de diciembre") y el parser toma ese texto como fecha del
    post. Se descartan para no fechar un post en el futuro.
    """
    try:
        d = datetime.strptime(str(iso), "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return False
    return d <= datetime.now().date()


def normalize_date(raw_date: str) -> str:
    """``normalize_date_raw`` + guarda de plausibilidad (sin fechas futuras)."""
    iso = normalize_date_raw(raw_date)
    if iso and not is_plausible_date(iso):
        return ""
    return iso


def find_date_in_text(text: str) -> str:
    """Busca un patrón de fecha dentro de un texto y devuelve su forma canónica."""
    if not text:
        return ""
    text = re.sub(r"[^\w\s/]", "", text).strip()
    if not text:
        return ""

    if normalize_date(text):
        return text

    for pat in (NUMERIC_DATE_RE, SPANISH_DATE_LONG_RE, SPANISH_DATE_SHORT_RE, US_DATE_SHORT_RE):
        m = pat.match(text)
        if m:
            return m.group(0)

    for pat in (SPANISH_DATE_LONG_RE, NUMERIC_DATE_RE, SPANISH_DATE_SHORT_RE, US_DATE_SHORT_RE):
        m = pat.search(text)
        if m:
            return m.group(0)

    # "24 nov. 2022" / "24 de noviembre 2022" (con año explícito, prioridad)
    m = re.search(
        r"(\d{1,2})\s+(?:de\s+)?(" + MONTH_FULL + r"|" + MONTH_SHORT + r")\s+(?:de\s+)?(\d{4})\b",
        text,
        re.IGNORECASE,
    )
    if m:
        d, mon, year = m.group(1), m.group(2).lower(), m.group(3)
        return f"{int(d)} {MONTH_FULL2SHORT.get(mon, mon)} {year}"
    # "6 ago." / "6 de agosto" (sin año -> año en curso)
    m = re.search(
        r"(\d{1,2})\s+(?:de\s+)?(" + MONTH_FULL + r"|" + MONTH_SHORT + r")\b",
        text,
        re.IGNORECASE,
    )
    if m:
        d, mon = m.group(1), m.group(2).lower()
        return f"{int(d)} {MONTH_FULL2SHORT.get(mon, mon)}"
    # "ago 6"
    m = re.search(r"\b(" + MONTH_SHORT + r")\s+(\d{1,2})\b", text, re.IGNORECASE)
    if m:
        return f"{int(m.group(2))} {m.group(1).lower()}"

    # Relativas: "hace 3 semanas" -> "3 s", "5 d" -> "5 d"
    m = SINGLE_REL_RE.search(text) or WORD_REL_RE.search(text)
    if m:
        num = m.group(1)
        unit = (m.group(2) or "").lower()
        return f"{num} {REL_UNIT2SHORT.get(unit, unit)}"

    return ""


def date_text_candidates(iso_date: str) -> list[str]:
    """Variantes con las que Facebook puede escribir ``iso_date`` en ``span.f5``.

    Ej. ``2026-03-05`` -> ``['5 mar', '5 mar', 'Mar 5', 'mar 5', '5 de marzo', ...]``
    """
    if not iso_date or len(iso_date) != 10:
        return [iso_date]
    parts = iso_date.split("-")
    if len(parts) != 3:
        return [iso_date]
    year, month, day = parts

    short_es = ["ene", "feb", "mar", "abr", "may", "jun",
                "jul", "ago", "sep", "oct", "nov", "dic"]
    short_en = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    long_es = ["enero", "febrero", "marzo", "abril", "mayo", "junio",
               "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]

    idx = int(month) - 1
    d = str(int(day))
    return [
        f"{d} {short_es[idx]}",
        f"{d} {short_en[idx].lower()}",
        f"{short_en[idx]} {d}",
        f"{short_es[idx]} {d}",
        f"{d} de {long_es[idx]}",
        f"{d}/{month}/{year}",
        f"{month}/{d}/{year}",
    ]


def raw_date_candidates(raw_date: str) -> list[str]:
    """Variantes de búsqueda a partir del texto original de la fecha."""
    if not raw_date:
        return []
    base = raw_date.strip().lower()
    variants = {base, base.replace(" ", "")}
    variants.add(
        base.replace("á", "a").replace("é", "e").replace("í", "i")
        .replace("ó", "o").replace("ú", "u")
    )
    variants.add(base[:-1] if base.endswith("s") else base + "s")
    if not base.startswith("hace"):
        variants.add("hace " + base)
    return list(variants)


def date_candidates_in_text(text: str) -> list[str]:
    """Fechas candidatas **en orden de aparición** dentro de un texto largo."""
    if not text:
        return []
    out, seen = [], set()
    for m in _DATE_CANDIDATES_RE.finditer(text):
        cand = (m.group(1) or m.group(2) or m.group(3) or "").strip()
        if cand and cand.lower() not in seen:
            seen.add(cand.lower())
            out.append(cand)
    return out


def plausible_date_from_body(body_text: str) -> str:
    """Extrae la fecha del post desde el cuerpo de la página de la publicación.

    Prefiere la línea que empieza por el día de la semana ("jueves, 12 de
    noviembre de 2026 a las 11:21 am") y descarta fechas futuras del caption.
    """
    if not body_text:
        return ""
    for line in body_text.splitlines():
        line = line.strip()
        if not line or not WEEKDAY_RE.match(line):
            continue
        dm = find_date_in_text(line)
        if dm:
            nd = normalize_date(dm)
            if nd:
                return nd
    for cand in date_candidates_in_text(body_text):
        nd = normalize_date(cand)
        if nd:
            return nd
    return ""
