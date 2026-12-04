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


class _DescargaTruncada(Exception):
    """Señal interna para que tenacity reintente: el cuerpo llegó incompleto."""


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=20))
def _download(url: str, dest: str) -> Optional[str]:
    """
    Descarga en streaming con tope de tamaño Y verificación de integridad.

    Dos salvaguardas distintas:
    1. Tope de tamaño: si el Content-Length declarado (o lo efectivamente
       recibido) supera MAX_PDF_BYTES, se aborta y se borra el archivo
       parcial — se trata como "demasiado grande para procesar aquí".
    2. Integridad: `requests`/urllib3 NO lanzan error si el servidor cierra
       la conexión antes de enviar todos los bytes prometidos en
       Content-Length — iter_content() simplemente deja de producir datos.
       Sin este chequeo, un PDF truncado se guarda como si fuera válido, y
       como descargar_pliego() solo comprueba "¿existe el archivo?" (no
       "¿es válido?"), queda cacheado y corrupto para siempre (esto es
       justo lo que pasó con el expediente CESDA 2089/2026: "Unexpected
       EOF" al parsear). Aquí se compara el total recibido contra el
       declarado y, si no coincide, se borra y se reintenta.
    """
    with requests.get(url, headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT, stream=True) as resp:
        resp.raise_for_status()
        declarado = resp.headers.get("Content-Length")
        declarado_bytes = int(declarado) if declarado else None
        if declarado_bytes and declarado_bytes > MAX_PDF_BYTES:
            log.warning("Pliego %s declara %.1f MB (> límite), se omite la descarga.",
                        url, declarado_bytes / 1e6)
            return None

        total = 0
        with open(dest, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=1 << 16):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_PDF_BYTES:
                    log.warning("Pliego %s supera %.1f MB durante la descarga, se omite.",
                                url, MAX_PDF_BYTES / 1e6)
                    fh.close()
                    os.remove(dest)
                    return None
                fh.write(chunk)

        if declarado_bytes is not None and total != declarado_bytes:
            os.remove(dest)
            raise _DescargaTruncada(
                f"{url}: se recibieron {total} bytes, se esperaban {declarado_bytes}"
            )
    return dest


def _cache_valido(path: str) -> bool:
    """Un PDF cacheado de una corrida anterior podría estar corrupto/truncado
    (ver nota en _download sobre el caso CESDA); no basta con "existe"."""
    try:
        if os.path.getsize(path) == 0:
            return False
        with open(path, "rb") as fh:
            return fh.read(5) == b"%PDF-"
    except OSError:
        return False


def descargar_pliego(expediente: str, url: str) -> Optional[str]:
    os.makedirs(PLIEGOS_DIR, exist_ok=True)
    nombre = f"{expediente}_{os.path.basename(urlparse(url).path) or 'pliego.pdf'}"
    nombre = nombre.replace("/", "_")
    dest = os.path.join(PLIEGOS_DIR, nombre)
    if os.path.exists(dest):
        if _cache_valido(dest):
            return dest
        log.warning("Caché inválida para %s, se vuelve a descargar.", dest)
        os.remove(dest)
    try:
        return _download(url, dest)
    except Exception:
        log.exception("No se pudo descargar el pliego: %s", url)
        return None


def _limitar_memoria_subproceso() -> None:
    try:
        import resource
        resource.setrlimit(
            resource.RLIMIT_AS,
            (LIMITE_MEMORIA_SUBPROCESO_BYTES, LIMITE_MEMORIA_SUBPROCESO_BYTES),
        )
    except Exception:
        # Algunos entornos (contenedores restringidos, no-Linux) no permiten
        # fijar RLIMIT_AS; en ese caso el timeout sigue siendo la red de
        # seguridad, aunque más débil.
        pass


def _extraer_texto_subproceso(pdf_path: str, max_paginas: int, out_queue) -> None:
    """Cuerpo que corre DENTRO del subproceso aislado."""
    _limitar_memoria_subproceso()
    import pdfplumber  # import tardío: cada subproceso parte limpio

    texto = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages[:max_paginas]:
                t = page.extract_text() or ""
                texto.append(t)
                page.flush_cache()  # libera objetos/imágenes cacheados de esta página
        out_queue.put(("ok", "\n".join(texto)))
    except MemoryError as e:
        out_queue.put(("memoria", repr(e)))
    except Exception as e:
        out_queue.put(("error", repr(e)))


def extraer_texto(pdf_path: str, max_paginas: int = MAX_PAGINAS_PDF,
                   timeout: int = TIMEOUT_PARSEO_SEGUNDOS) -> tuple[str, Optional[str]]:
    """
    Extrae el texto de un PDF en un subproceso aislado con límite de memoria
    propio y timeout. Devuelve (texto, motivo_de_fallo); motivo_de_fallo es
    None si todo fue bien.

    Por qué un subproceso y no solo "tener cuidado" en el proceso actual:
    un PDF escaneado de alta resolución puede necesitar más memoria de la
    que la máquina tiene, sin que eso sea un bug — necesitamos que *ese*
    fallo se quede contenido y el lote completo de licitaciones no se caiga
    con él (como pasó dos veces: una con el feed, otra aquí).
    """
    ctx = mp.get_context("spawn")
    queue: mp.Queue = ctx.Queue()
    proc = ctx.Process(target=_extraer_texto_subproceso, args=(pdf_path, max_paginas, queue))
    proc.start()
    proc.join(timeout)

    if proc.is_alive():
        proc.terminate()
        proc.join(5)
        log.warning("Timeout (%ds) parseando %s, se omite.", timeout, pdf_path)
        return "", MEMORIA_INSUFICIENTE_MSG

    # exitcode negativo = terminado por señal (p.ej. -9 = SIGKILL del OOM-killer
    # del kernel, o -11 = SIGSEGV); en cualquiera de los dos casos el
    # subproceso murió solo, sin tirar abajo al proceso principal.
    if proc.exitcode != 0:
        log.warning("Subproceso de parseo terminó con exitcode=%s (probable límite de memoria) en %s",
                    proc.exitcode, pdf_path)
        return "", MEMORIA_INSUFICIENTE_MSG

    try:
        status, payload = queue.get_nowait()
    except Exception:
        return "", MEMORIA_INSUFICIENTE_MSG

    if status == "ok":
        return payload, None
    if status == "memoria":
        log.warning("MemoryError dentro del subproceso parseando %s: %s", pdf_path, payload)
        return "", MEMORIA_INSUFICIENTE_MSG
    log.warning("Error parseando %s: %s", pdf_path, payload)
    return "", None  # error normal (PDF corrupto, etc.) -> se trata como "sin texto"


def parsear_pcap(texto: str, motivo_fallo: Optional[str] = None) -> dict:
    """Extrae del texto del PCAP los bloques que el feed no trae estructurados."""
    if motivo_fallo:
        return {
            "forma_pago": motivo_fallo,
            "baja_temeraria": motivo_fallo,
            "prorroga_detalle": motivo_fallo,
            "baremo_detalle": [],
        }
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
        try:
            path = descargar_pliego(expediente, url)
            if not path:
                continue
            texto, motivo_fallo = extraer_texto(path)
            resultado = parsear_pcap(texto, motivo_fallo)
            resultado["pliego_url_usado"] = url
            return resultado
        except Exception:
            # Red de seguridad final: cualquier fallo no previsto en esta URL
            # no debe tirar el lote completo; se prueba la siguiente URL (si
            # la hay) o se cae al "sin pliego accesible" de más abajo.
            log.exception("Fallo inesperado procesando pliego de %s (%s), se continúa.",
                          expediente, url)
            continue
    return {
        "forma_pago": "sin pliego accesible",
        "baja_temeraria": "sin pliego accesible",
        "prorroga_detalle": "sin pliego accesible",
        "baremo_detalle": [],
        "pliego_url_usado": None,
    }