"""Genera el Excel de resultado: una fila por licitación + hoja de baremos."""

from __future__ import annotations

import os
from datetime import date

import pandas as pd

from config import OUTPUT_DIR


def construir_dataframes(licitaciones: list[dict]):
    filas = []
    filas_baremo = []

    for lic in licitaciones:
        filas.append({
            "Expediente": lic.get("expediente"),
            "Órgano de contratación": lic.get("organo_contratacion"),
            "Título": lic.get("titulo"),
            "Enlace": lic.get("enlace"),
            "Objeto / trabajos (resumen)": lic.get("resumen"),
            "Importe sin IVA (€)": lic.get("importe_sin_iva") or lic.get("importe_estimado"),
            "Importe con IVA (€)": lic.get("importe_total_con_iva"),
            "Duración": lic.get("duracion_valor"),
            "Prórrogas": lic.get("prorroga_detalle") or lic.get("prorroga_desc"),
            "Forma de pago": lic.get("forma_pago"),
            "Fórmula del precio / baja temeraria": lic.get("baja_temeraria"),
            "Fecha cierre": lic.get("fecha_fin_presentacion"),
            "Hora cierre": lic.get("hora_fin_presentacion"),
            "Dónde se presenta": lic.get("lugar_presentacion_nombre")
                                 or lic.get("lugar_presentacion_web"),
            "CPV": ", ".join(lic.get("cpvs") or []),
            "Pliego administrativo (PCAP)": lic.get("pliego_url_usado"),
        })

        baremo = lic.get("baremo_detalle") or [
            {"criterio": c.get("criterio"), "puntos": c.get("peso")}
            for c in (lic.get("criterios_adjudicacion") or [])
        ]
        for b in baremo:
            filas_baremo.append({
                "Expediente": lic.get("expediente"),
                "Criterio": b.get("criterio"),
                "Puntos": b.get("puntos"),
            })

    return pd.DataFrame(filas), pd.DataFrame(filas_baremo)


def exportar(licitaciones: list[dict], fecha_objetivo: date) -> str:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    df_lic, df_baremo = construir_dataframes(licitaciones)

    out_path = os.path.join(OUTPUT_DIR, f"licitaciones_{fecha_objetivo.isoformat()}.xlsx")
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        df_lic.to_excel(writer, sheet_name="Licitaciones", index=False)
        df_baremo.to_excel(writer, sheet_name="Baremos", index=False)

        for sheet_name, df in (("Licitaciones", df_lic), ("Baremos", df_baremo)):
            ws = writer.sheets[sheet_name]
            for i, col in enumerate(df.columns, start=1):
                max_len = max([len(str(col))] + [len(str(v)) for v in df[col].astype(str)])
                ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(
                    max(12, max_len + 2), 60
                )

    return out_path
