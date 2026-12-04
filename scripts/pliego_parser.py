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

--- Nota sobre el OOM-kill en el droplet de 512MB (expediente 26UPN2IN0219) ---
Un pliego escaneado con imágenes de alta resolución puede hacer que
pdfplumber/pdfminer reserve cientos de MB al decodificar cada página,
sin que haya ningún bug de código: es el tamaño real del PDF. En una
máquina pequeña eso dispara el OOM-killer del kernel, que mata el
proceso Python COMPLETO sin traceback (como ya pasó antes con el feed).
La defensa aquí no es "usar menos memoria" a secas, sino AISLAR cada PDF
en su propio subproceso con un límite de memoria propio (RLIMIT_AS) y un
timeout: si un PDF revienta ese límite, solo muere su subproceso, se
marca como "revisar manualmente" y el resto del lote sigue sin verse
afectado.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import os
from typing import Optional
from urllib.parse import urlparse

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from config import HTTP_HEADERS, HTTP_TIMEOUT, PLIEGOS_DIR
from filtros import ABNORMAL_RE, BAREMO_LINEA_RE, FORMA_PAGO_RE, PRORROGA_RE

log = logging.getLogger("placsp.pliego")

ESCANEADO_MSG = "revisar manualmente (PDF escaneado / sin texto extraíble)"
MEMORIA_INSUFICIENTE_MSG = "revisar manualmente (PDF demasiado pesado para procesar en esta máquina)"

# Tope de descarga: un PCAP de texto normal pesa KB-pocos MB; algo mucho más
# grande suele ser un escaneo de muy alta resolución. Se corta para no gastar
# ancho de banda ni disco en algo que probablemente tampoco se podrá parsear
# con la RAM disponible.
MAX_PDF_BYTES = 30 * 1024 * 1024  # 30 MB

# Límite de memoria del SUBPROCESO que parsea el PDF (no del proceso
# principal). Debe quedar bien por debajo de la RAM total de la máquina para
# dejar margen al intérprete, al resto del script y al propio kernel.
# Ajustar según la máquina: 350MB es conservador para un droplet de 512MB;
# en una máquina con más RAM puede subirse (ver README).
LIMITE_MEMORIA_SUBPROCESO_BYTES = int(
    os.environ.get("PLIEGO_MEM_LIMIT_MB", "350")
) * 1024 * 1024

TIMEOUT_PARSEO_SEGUNDOS = 60
MAX_PAGINAS_PDF = 60


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=20))
def _download(url: str, dest: str) -> Optional[str]:
    """
    Descarga en streaming con tope de tamaño: si el Content-Type/longitud
    declarada (o lo efectivamente recibido) supera MAX_PDF_BYTES, se aborta
    y se borra el archivo parcial — se trata como "demasiado grande para
    procesar aquí" en vez de intentarlo y arriesgar otro OOM.
    """