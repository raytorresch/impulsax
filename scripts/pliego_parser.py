"""
Fase 2: descarga y parseo del pliego administrativo (PCAP) en PDF.

El feed CODICE trae el criterio y el peso de cada criterio de adjudicación,
pero la fórmula de cálculo (p.ej. "oferta más barata / oferta a valorar x
puntos") y el umbral de baja temeraria casi siempre están solo en el texto
del PCAP. Este módulo descarga el PDF y extrae, con heurísticas de texto,
los bloques que el feed no trae estructurados.

Si el pliego es un PDF escaneado (imagen), pdfplumber no extraerá texto;
en ese caso se marca el campo como "revisar manualmente (PDF escaneado)"
en vez de fallar — ver README, sección de limitaciones conocidas.
"""

from __future__ import annotations

import logging
import os
from typing import Optional
from urllib.parse import urlparse

import pdfplumber
import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from config import HTTP_HEADERS, HTTP_TIMEOUT, PLIEGOS_DIR
from filtros import ABNORMAL_RE, BAREMO_LINEA_RE, FORMA_PAGO_RE, PRORROGA_RE

log = logging.getLogger("placsp.pliego")

ESCANEADO_MSG = "revisar manualmente (PDF escaneado / sin texto extraíble)"


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=20))
def _download(url: str, dest: str) -> str:
    resp = requests.get(url, headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT, stream=True)
    resp.raise_for_status()
    with open(dest, "wb") as fh:
        for chunk in resp.iter_content(chunk_size=8192):
            fh.write(chunk)
    return dest


def descargar_pliego(expediente: str, url: str) -> Optional[str]:
    os.makedirs(PLIEGOS_DIR, exist_ok=True)
    nombre = f"{expediente}_{os.path.basename(urlparse(url).path) or 'pliego.pdf'}"
    nombre = nombre.replace("/", "_")
    dest = os.path.join(PLIEGOS_DIR, nombre)
    if os.path.exists(dest):
        return dest
    try:
        return _download(url, dest)
    except Exception:
        log.exception("No se pudo descargar el pliego: %s", url)
        return None


def extraer_texto(pdf_path: str, max_paginas: int = 60) -> str:
    texto = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for i, page in enumerate(pdf.pages[:max_paginas]):
                t = page.extract_text() or ""
                texto.append(t)
    except Exception:
        log.exception("Error leyendo PDF %s", pdf_path)
    return "\n".join(texto)


def parsear_pcap(texto: str) -> dict:
    """Extrae del texto del PCAP los bloques que el feed no trae estructurados."""
    if not texto.strip():
        return {
            "forma_pago": ESCANEADO_MSG,
            "baja_temeraria": ESCANEADO_MSG,
            "prorroga_detalle": ESCANEADO_MSG,
            "baremo_detalle": [],
        }

    forma_pago = FORMA_PAGO_RE.search(texto)
    abnormal = ABNORMAL_RE.search(texto)
    prorroga = PRORROGA_RE.search(texto)
    baremo = [
        {"criterio": m.group(1).strip(" .-–—:"), "puntos": m.group(2)}
        for m in BAREMO_LINEA_RE.finditer(texto)
    ]

    return {
        "forma_pago": forma_pago.group(0).strip() if forma_pago else None,
        "baja_temeraria": abnormal.group(0).strip() if abnormal else None,
        "prorroga_detalle": prorroga.group(0).strip() if prorroga else None,
        "baremo_detalle": baremo,
    }


def procesar_pliego_administrativo(expediente: str, urls: list) -> dict:
    """Prueba cada URL de pliego administrativo hasta conseguir texto útil."""
    for url in urls:
        path = descargar_pliego(expediente, url)
        if not path:
            continue
        texto = extraer_texto(path)
        resultado = parsear_pcap(texto)
        resultado["pliego_url_usado"] = url
        return resultado
    return {
        "forma_pago": "sin pliego accesible",
        "baja_temeraria": "sin pliego accesible",
        "prorroga_detalle": "sin pliego accesible",
        "baremo_detalle": [],
        "pliego_url_usado": None,
    }
