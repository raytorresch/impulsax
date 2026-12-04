"""
Scraper de licitaciones PLACSP — reto FDE Impulsax.

Extrae todas las licitaciones publicadas en una fecha dada en España,
relacionadas con desarrollo web/software/IA, con importe < 70.000 €, y
genera un Excel con: datos básicos, objeto, importes/duración/pagos,
baremo y cierre.

Uso:
    python main.py --fecha 2026-11-24
    python main.py --fecha 2026-11-24 --sin-pliegos   # solo fase 1 (rápido)
    python main.py --fecha hoy                         # pensado para cron diario

Pensado para ejecución recurrente: lanzado cada día a primera hora con
--fecha ayer (ver README, sección "Automatización diaria"), deja un Excel
nuevo en data/ sin intervención manual.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import date, timedelta

from config import Filtros
from export_excel import exportar
from feed_client import iter_entries_for_date
from filtros import cumple_filtros
from pliego_parser import procesar_pliego_administrativo

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("placsp.main")


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fecha", required=True,
                   help="Fecha objetivo YYYY-MM-DD, o 'hoy' / 'ayer' para uso en cron.")
    p.add_argument("--importe-max", type=float, default=None,
                   help="Importe máximo sin IVA (por defecto 70000, según el reto).")
    p.add_argument("--sin-pliegos", action="store_true",
                   help="Omite la descarga/parseo de PCAP en PDF (solo datos del feed CODICE).")
    p.add_argument("--sin-cache", action="store_true",
                   help="Ignora la caché local de páginas del feed.")
    return p.parse_args()


def resolver_fecha(valor: str) -> date:
    if valor == "hoy":
        return date.today()
    if valor == "ayer":
        return date.today() - timedelta(days=1)
    return date.fromisoformat(valor)


def main():
    args = parse_args()
    fecha_objetivo = resolver_fecha(args.fecha)
    filtros = Filtros(fecha_objetivo=fecha_objetivo)
    if args.importe_max is not None:
        filtros.importe_maximo = args.importe_max

    log.info("Buscando licitaciones publicadas el %s (materia web/software/IA, <%.0f€)",
              fecha_objetivo.isoformat(), filtros.importe_maximo)

    candidatas = []
    vistos = set()
    for entry in iter_entries_for_date(fecha_objetivo, use_cache=not args.sin_cache):
        exp = entry.get("expediente")
        if exp in vistos:
            continue  # el feed puede repetir el mismo expediente en varias entradas
        vistos.add(exp)
        if cumple_filtros(entry, filtros):
            candidatas.append(entry)

    log.info("Encontradas %d licitaciones que cumplen los filtros.", len(candidatas))

    if not candidatas:
        log.warning("Sin resultados. Revisa MAX_PAGINAS en config.py si la fecha es muy "
                    "antigua, o confirma que el feed tiene datos para ese día.")

    # Checkpoint inmediato: si el proceso muriera aquí mismo (OOM, Ctrl+C, lo
    # que sea), ya queda un Excel en disco con los datos del feed (fase 1),
    # que no dependen de la parte frágil (descargar/parsear PDFs de terceros).
    out_path = exportar(candidatas, fecha_objetivo)
    log.info("Checkpoint de fase 1 exportado a: %s (%d licitaciones, sin datos de pliego aún)",
              out_path, len(candidatas))

    if not args.sin_pliegos:
        for i, lic in enumerate(candidatas, start=1):
            urls = lic.get("pliego_administrativo_urls") or lic.get("otros_documentos_urls") or []
            log.info("[%d/%d] Procesando pliego de expediente %s (%d docs candidatos)",
                      i, len(candidatas), lic.get("expediente"), len(urls))
            if urls:
                # Pequeño espaciado antes de cada descarga: dos expedientes de
                # este lote dieron 500 del servidor tras pedir ~40 PDFs
                # seguidos muy rápido — podría ser rate-limiting del lado de
                # PLACSP. No cuesta nada probar a espaciar un poco las pegadas.
                time.sleep(1.5)
            try:
                extra = procesar_pliego_administrativo(lic.get("expediente") or f"sin_exp_{i}", urls)
                lic.update(extra)
            except Exception:
                # Red de seguridad final: procesar_pliego_administrativo ya aísla cada
                # PDF en un subproceso, pero si algo fallara de todos modos aquí, no
                # debe perderse el resto del lote (ni las 40 licitaciones ya resueltas).
                log.exception("Fallo no previsto en expediente %s; se deja sin datos de pliego "
                              "y se continúa con el resto.", lic.get("expediente"))
                lic.update({
                    "forma_pago": "error inesperado al procesar (ver log)",
                    "baja_temeraria": "error inesperado al procesar (ver log)",
                    "prorroga_detalle": "error inesperado al procesar (ver log)",
                    "baremo_detalle": [],
                    "pliego_url_usado": None,
                })

            # Re-exporta tras CADA licitación procesada (no solo al final). Con
            # 41 licitaciones esto es barato (milisegundos) y significa que un
            # "Killed" a mitad de camino ya no borra el trabajo bueno: el
            # Excel en disco siempre refleja el progreso más reciente posible.
            out_path = exportar(candidatas, fecha_objetivo)

    log.info("Resultado final exportado a: %s", out_path)
    print(out_path)


if __name__ == "__main__":
    sys.exit(main())