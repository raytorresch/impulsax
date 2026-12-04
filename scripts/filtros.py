"""Filtrado de licitaciones por materia (CPV + palabras clave) e importe."""

from __future__ import annotations

import re
from typing import Optional

from config import Filtros


def _parse_importe(valor: Optional[str]) -> Optional[float]:
    if not valor:
        return None
    try:
        return float(valor)
    except ValueError:
        # por si viene con coma decimal o separador de miles
        limpio = valor.replace(".", "").replace(",", ".")
        try:
            return float(limpio)
        except ValueError:
            return None


def importe_relevante(entry: dict) -> Optional[float]:
    """
    Importe a comparar contra el máximo del reto: se prioriza el importe
    sin IVA (TaxExclusiveAmount); si no está, se usa el valor estimado.
    """
    for campo in ("importe_sin_iva", "importe_estimado"):
        v = _parse_importe(entry.get(campo))
        if v is not None:
            return v
    return None


def cpv_coincide(entry: dict, cpv_prefixes: list) -> bool:
    for cpv in entry.get("cpvs") or []:
        for prefix in cpv_prefixes:
            if cpv.startswith(prefix):
                return True
    return False


def texto_coincide(entry: dict, keywords: list) -> bool:
    texto = " ".join(filter(None, [entry.get("titulo"), entry.get("resumen")])).lower()
    return any(kw.lower() in texto for kw in keywords)


def cumple_filtros(entry: dict, filtros: Filtros) -> bool:
    importe = importe_relevante(entry)
    if importe is None or importe >= filtros.importe_maximo:
        return False
    materia_ok = cpv_coincide(entry, filtros.cpv_prefixes) or texto_coincide(entry, filtros.keywords)
    return materia_ok


ABNORMAL_RE = re.compile(
    r"(baja\s+temerari[ao]|ofertas?\s+anormalmente\s+bajas?|desproporcionad[ao]s?)"
    r"[^.]{0,400}",
    re.IGNORECASE,
)

FORMA_PAGO_RE = re.compile(
    r"(forma\s+de\s+pago|abono\s+del\s+precio|pago\s+del\s+precio)"
    r"[^.]{0,400}",
    re.IGNORECASE,
)

PRORROGA_RE = re.compile(
    r"(prórroga|pr[oó]rrogas?\s+posibles?|duraci[oó]n\s+de\s+la[s]?\s+pr[oó]rroga)"
    r"[^.]{0,400}",
    re.IGNORECASE,
)

# Línea de tabla de baremo típica: "Criterio .......... 40 puntos"
BAREMO_LINEA_RE = re.compile(
    r"([A-ZÁÉÍÓÚÑ][^\n:]{3,120}?)\s*[\.\-–—:]{2,}\s*(\d{1,3}(?:[.,]\d+)?)\s*puntos?",
    re.IGNORECASE,
)
