"""
Cliente del feed ATOM/CODICE de la PLACSP.

Responsabilidades:
  - Descargar páginas del feed (con reintentos y caché en disco para no
    volver a pedir lo mismo si el script se relanza el mismo día).
  - Parsear cada <entry> y extraer los campos CODICE relevantes.
  - Paginar hacia atrás (rel="next") hasta cubrir la fecha objetivo.

El feed viene ordenado de más reciente a más antiguo y sigue RFC 5005
(Paged Feeds), así que para una fecha concreta en el pasado hay que avanzar
página a página hasta llegar a ella, y parar en cuanto se deja atrás.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from datetime import date, datetime
from typing import Iterator, Optional

import requests
from lxml import etree
from tenacity import retry, stop_after_attempt, wait_exponential

from config import CACHE_DIR, FEED_URL, HTTP_HEADERS, HTTP_TIMEOUT, MAX_PAGINAS, NS

log = logging.getLogger("placsp.feed")


@retry(stop=stop_after_attempt(4), wait=wait_exponential(multiplier=1, min=2, max=30))
def _download_to_file(url: str, dest: str) -> None:
    """
    Descarga en streaming directo a disco (sin acumular el cuerpo en RAM).

    Algunas páginas de este feed son archivos consolidados grandes (no los
    ~500 entries pequeños que cabría esperar de un feed paginado normal), así
    que cargar el cuerpo completo en memoria con resp.content, y LUEGO otra
    vez como árbol DOM con etree.fromstring(), puede duplicar varias veces el
    tamaño del archivo en RAM. En una máquina con poca memoria eso termina en
    un OOM-kill silencioso del kernel (sin traceback de Python).
    """
    tmp = dest + ".part"
    with requests.get(url, headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT, stream=True) as resp:
        resp.raise_for_status()
        with open(tmp, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=1 << 16):
                if chunk:
                    fh.write(chunk)
    os.replace(tmp, dest)


def _cache_path(url: str) -> str:
    os.makedirs(CACHE_DIR, exist_ok=True)
    h = hashlib.sha256(url.encode()).hexdigest()[:24]
    return os.path.join(CACHE_DIR, f"feed_{h}.atom")


def fetch_page_to_disk(url: str, use_cache: bool = True) -> str:
    """Descarga una página del feed a disco (streaming) y devuelve la ruta."""
    path = _cache_path(url)
    if use_cache and os.path.exists(path):
        return path
    _download_to_file(url, path)
    return path


def _text(el, xpath: str) -> Optional[str]:
    r = el.xpath(xpath, namespaces=NS)
    if not r:
        return None
    node = r[0]
    return node.text.strip() if node.text else None


def _attr_text_list(el, xpath: str) -> list:
    return [t.strip() for t in el.xpath(xpath, namespaces=NS) if t and t.strip()]


def parse_entry(entry) -> dict:
    """Extrae del <entry> CODICE los campos que nos interesan."""
    cfs_xpath = ".//cac-place-ext:ContractFolderStatus"
    cfs = entry.xpath(cfs_xpath, namespaces=NS)
    cfs = cfs[0] if cfs else entry  # fallback por si cambia el wrapping

    expediente = _text(cfs, ".//cbc:ContractFolderID")
    estado = _text(cfs, ".//cbc-place-ext:ContractFolderStatusCode")
    organo = _text(cfs, ".//cac-place-ext:LocatedContractingParty"
                        "//cac:PartyName/cbc:Name")
    titulo = _text(entry, "./atom:title") or _text(cfs, ".//cac:ProcurementProject/cbc:Name")
    resumen = _text(entry, "./atom:summary")
    enlace = entry.xpath("./atom:link/@href", namespaces=NS)
    enlace = enlace[0] if enlace else None
    actualizado = _text(entry, "./atom:updated")

    importe_estimado = _text(
        cfs, ".//cac:ProcurementProject/cac:BudgetAmount/cbc:EstimatedOverallContractAmount"
    )
    importe_sin_iva = _text(
        cfs, ".//cac:ProcurementProject/cac:BudgetAmount/cbc:TaxExclusiveAmount"
    )
    importe_total = _text(
        cfs, ".//cac:ProcurementProject/cac:BudgetAmount/cbc:TotalAmount"
    )

    cpvs = _attr_text_list(
        cfs,
        ".//cac:ProcurementProject/cac:RequiredCommodityClassification"
        "/cbc:ItemClassificationCode/text()",
    )

    fecha_fin_presentacion = _text(
        cfs, ".//cac:TenderingProcess/cac:TenderSubmissionDeadlinePeriod/cbc:EndDate"
    )
    hora_fin_presentacion = _text(
        cfs, ".//cac:TenderingProcess/cac:TenderSubmissionDeadlinePeriod/cbc:EndTime"
    )
    lugar_presentacion_nombre = _text(
        cfs, ".//cac:TenderingTerms/cac:TenderRecipientParty/cac:PartyName/cbc:Name"
    )
    lugar_presentacion_web = _text(
        cfs, ".//cac:TenderingTerms/cac:TenderRecipientParty/cbc:WebsiteURI"
    )

    duracion_valor = _text(cfs, ".//cac:ProcurementProject/cac:PlannedPeriod/cbc:DurationMeasure")
    prorroga_desc = _text(
        cfs, ".//cac:ProcurementProject/cac:ContractExtension/cbc:OptionsDescription"
    )

    criterios = []
    for crit in cfs.xpath(
        ".//cac:TenderingTerms/cac:AwardingTerms/cac:AwardingCriteria"
        " | .//cac:TenderingTerms/cac:AwardingTerm/cac:AwardingCriteria",
        namespaces=NS,
    ):
        desc = _text(crit, "./cbc:Description")
        peso = _text(crit, "./cbc:WeightNumeric")
        if desc or peso:
            criterios.append({"criterio": desc, "peso": peso})

    # Enlaces a documentos: pliego administrativo (PCAP), técnico (PPT) y otros.
    pcap_urls = _attr_text_list(cfs, ".//cac:LegalDocumentReference//cbc:URI/text()")
    ppt_urls = _attr_text_list(cfs, ".//cac:TechnicalDocumentReference//cbc:URI/text()")
    otros_urls = _attr_text_list(cfs, ".//cac:AdditionalDocumentReference//cbc:URI/text()")
    if not otros_urls:
        otros_urls = _attr_text_list(cfs, ".//cac:AditionalDocumentReference//cbc:URI/text()")

    # Fecha de publicación del anuncio (para filtrar por "publicado el día X").
    fecha_publicacion = _text(cfs, ".//cac-place-ext:ValidNoticeInfo//cbc:IssueDate")

    return {
        "expediente": expediente,
        "estado": estado,
        "organo_contratacion": organo,
        "titulo": titulo,
        "resumen": resumen,
        "enlace": enlace,
        "actualizado": actualizado,
        "fecha_publicacion": fecha_publicacion,
        "importe_estimado": importe_estimado,
        "importe_sin_iva": importe_sin_iva,
        "importe_total_con_iva": importe_total,
        "cpvs": cpvs,
        "fecha_fin_presentacion": fecha_fin_presentacion,
        "hora_fin_presentacion": hora_fin_presentacion,
        "lugar_presentacion_nombre": lugar_presentacion_nombre,
        "lugar_presentacion_web": lugar_presentacion_web,
        "duracion_valor": duracion_valor,
        "prorroga_desc": prorroga_desc,
        "criterios_adjudicacion": criterios,
        "pliego_administrativo_urls": pcap_urls,
        "pliego_tecnico_urls": ppt_urls,
        "otros_documentos_urls": otros_urls,
    }


def _entry_date(entry_dict: dict) -> Optional[date]:
    raw = entry_dict.get("fecha_publicacion") or entry_dict.get("actualizado")
    if not raw:
        return None
    try:
        # fechas tipo "2026-11-24" o con hora "2026-11-24T10:00:00+01:00"
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        return None


_ATOM_ENTRY_TAG = f"{{{NS['atom']}}}entry"

# Cuánto del principio del archivo se escanea (como texto, sin parsear XML)
# buscando el <link rel="next">. Los links de paginación a nivel de <feed>
# (self/first/last/prev/next) van, por convención (RFC 5005) y según los
# ejemplos de la propia especificación de PLACSP, en el bloque de metadatos
# ANTES de la primera <entry> — unos pocos cientos de bytes, normalmente.
# 4 MiB es un margen generoso frente a eso.
_NEXT_LINK_SCAN_BYTES = 4 * 1024 * 1024
_NEXT_LINK_RE = re.compile(
    rb'<(?:[\w.-]+:)?link\b(?=[^>]*\brel=["\']next["\'])[^>]*\bhref=["\']([^"\']+)["\']'
    rb'|<(?:[\w.-]+:)?link\b(?=[^>]*\bhref=["\']([^"\']+)["\'])[^>]*\brel=["\']next["\']',
    re.IGNORECASE,
)


def find_next_link(path: str) -> Optional[str]:
    """
    Busca el href del <link rel="next"> leyendo solo el principio del
    archivo como texto plano (sin construir ningún árbol XML), tolerando que
    `rel` y `href` aparezcan en cualquier orden dentro de la etiqueta.

    Deliberadamente NO se hace con XPath/iterparse: ese link vive en el
    <feed> raíz, fuera de cualquier <entry>, y mezclar su manejo con el
    parseo en streaming de entries (que sí necesita limpiar memoria
    agresivamente) es precisamente lo que causaba el bug de truncar entries
    a medio parsear (ver nota en stream_parse_page).
    """
    with open(path, "rb") as fh:
        head = fh.read(_NEXT_LINK_SCAN_BYTES)
    m = _NEXT_LINK_RE.search(head)
    if not m:
        log.warning(
            "No se encontró <link rel=\"next\"> en los primeros %d bytes de %s; "
            "si faltan licitaciones de fechas anteriores, revisar manualmente.",
            _NEXT_LINK_SCAN_BYTES, path,
        )
        return None
    href = m.group(1) or m.group(2)
    return href.decode("utf-8")


def stream_parse_page(fileobj) -> Iterator[dict]:
    """
    Parsea las <entry> de una página con memoria acotada: en vez de construir
    el árbol DOM completo (etree.fromstring, que mantiene TODA la página en
    RAM a la vez), usa iterparse filtrado a la etiqueta <entry> y libera cada
    una apenas se extrajo su información.

    El filtro de iterparse se limita A PROPÓSITO a <entry> únicamente (nunca
    a <link>): un <entry> también contiene su propio <link> interno (el
    enlace al detalle de la licitación), y si ese <link> también disparara
    la limpieza de memoria, borraría los hermanos ya vistos DENTRO del
    <entry> (título, resumen...) antes de que el propio <entry> terminara de
    parsearse — truncando los datos que parse_entry() necesita leer.
    """
    context = etree.iterparse(
        fileobj,
        events=("end",),
        tag=_ATOM_ENTRY_TAG,
        huge_tree=True,      # el feed puede traer archivos consolidados grandes
        resolve_entities=False,
        no_network=True,
    )
    for _event, elem in context:
        yield parse_entry(elem)

        # Libera esta entrada y las hermanas ya procesadas; el padre (<feed>)
        # y sus atributos/namespaces no se tocan, así que el resto del
        # documento se sigue parseando con normalidad.
        elem.clear(keep_tail=False)
        parent = elem.getparent()
        if parent is not None:
            while elem.getprevious() is not None:
                del parent[0]


def iter_entries_for_date(fecha_objetivo: date, use_cache: bool = True) -> Iterator[dict]:
    """
    Recorre el feed paginando hacia atrás (rel="next") hasta encontrar y
    agotar las entradas de `fecha_objetivo`, haciendo yield de cada una.

    Se detiene cuando, tras ver al menos una entrada de la fecha objetivo,
    las entradas empiezan a ser de fechas anteriores (el feed está ordenado
    de más nuevo a más viejo).
    """
    url = FEED_URL
    pagina = 0
    vistos_fecha_objetivo = False

    while url and pagina < MAX_PAGINAS:
        pagina += 1
        log.info("Descargando página %d: %s", pagina, url)
        path = fetch_page_to_disk(url, use_cache=use_cache)

        # El link de paginación se busca aparte (texto plano, inicio del
        # archivo) antes de parsear las entries, ver docstring de cada función.
        next_url = find_next_link(path)

        fechas_en_pagina = []
        vio_entries = False
        with open(path, "rb") as fh:
            for parsed in stream_parse_page(fh):
                vio_entries = True
                d = _entry_date(parsed)
                fechas_en_pagina.append(d)
                if d == fecha_objetivo:
                    vistos_fecha_objetivo = True
                    yield parsed

        if not vio_entries:
            break

        # Si ya vimos la fecha objetivo y esta página es toda anterior a ella,
        # no hace falta seguir paginando.
        fechas_validas = [d for d in fechas_en_pagina if d is not None]
        if vistos_fecha_objetivo and fechas_validas and max(fechas_validas) < fecha_objetivo:
            log.info("Fecha objetivo agotada en página %d, se detiene la paginación.", pagina)
            break

        url = next_url

    if pagina >= MAX_PAGINAS:
        log.warning("Se alcanzó MAX_PAGINAS (%d) sin confirmar el fin de la fecha objetivo.",
                    MAX_PAGINAS)