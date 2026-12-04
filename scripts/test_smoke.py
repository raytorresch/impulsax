"""
Prueba de humo sin red real: construye un feed ATOM/CODICE sintético (fiel a
la especificación oficial de sindicación v1.3) con 3 entradas —dos que deben
pasar los filtros y una que no— y valida parse_entry + cumple_filtros +
parsear_pcap end-to-end. No sustituye una corrida real contra PLACSP (que
requiere el entorno del candidato, con acceso a internet sin restricciones),
pero confirma que el pipeline de código es correcto.
"""

from datetime import date

from feed_client import parse_entry
from filtros import cumple_filtros
from config import Filtros
from pliego_parser import parsear_pcap
from export_excel import construir_dataframes
from lxml import etree

ATOM_NS = "http://www.w3.org/2005/Atom"
CAC = "urn:dgpe:names:draft:codice:schema:xsd:CommonAggregateComponents-2"
CBC = "urn:dgpe:names:draft:codice:schema:xsd:CommonBasicComponents-2"
CACX = "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonAggregateComponents-2"
CBCX = "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonBasicComponents-2"

FEED_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="{ATOM_NS}"
      xmlns:cac="{CAC}" xmlns:cbc="{CBC}"
      xmlns:cac-place-ext="{CACX}" xmlns:cbc-place-ext="{CBCX}">
  <title>Licitaciones</title>
  <updated>2026-11-25T08:00:00+01:00</updated>

  <entry>
    <id>exp-0001</id>
    <title>Desarrollo de aplicación web para gestión de trámites municipales</title>
    <summary>Expediente 2026/TIC-0001 - Ayuntamiento de Prueba - 45000.00 EUR - EN PLAZO</summary>
    <link href="https://contrataciondelestado.es/detalle/exp-0001" />
    <updated>2026-11-24T09:15:00+01:00</updated>
    <cac-place-ext:ContractFolderStatus>
      <cbc:ContractFolderID>2026/TIC-0001</cbc:ContractFolderID>
      <cbc-place-ext:ContractFolderStatusCode>EN PLAZO</cbc-place-ext:ContractFolderStatusCode>
      <cac-place-ext:ValidNoticeInfo><cbc:IssueDate>2026-11-24</cbc:IssueDate></cac-place-ext:ValidNoticeInfo>
      <cac-place-ext:LocatedContractingParty>
        <cac:Party><cac:PartyName><cbc:Name>Ayuntamiento de Prueba</cbc:Name></cac:PartyName></cac:Party>
      </cac-place-ext:LocatedContractingParty>
      <cac:ProcurementProject>
        <cbc:Name>Desarrollo de aplicación web para gestión de trámites municipales</cbc:Name>
        <cac:BudgetAmount>
          <cbc:EstimatedOverallContractAmount>45000.00</cbc:EstimatedOverallContractAmount>
          <cbc:TaxExclusiveAmount>45000.00</cbc:TaxExclusiveAmount>
          <cbc:TotalAmount>54450.00</cbc:TotalAmount>
        </cac:BudgetAmount>
        <cac:RequiredCommodityClassification><cbc:ItemClassificationCode>72413000</cbc:ItemClassificationCode></cac:RequiredCommodityClassification>
        <cac:PlannedPeriod><cbc:DurationMeasure unitCode="MON">12</cbc:DurationMeasure></cac:PlannedPeriod>
        <cac:ContractExtension><cbc:OptionsDescription>Prorrogable por 12 meses adicionales</cbc:OptionsDescription></cac:ContractExtension>
      </cac:ProcurementProject>
      <cac:TenderingProcess>
        <cac:TenderSubmissionDeadlinePeriod><cbc:EndDate>2026-12-15</cbc:EndDate><cbc:EndTime>14:00:00</cbc:EndTime></cac:TenderSubmissionDeadlinePeriod>
      </cac:TenderingProcess>
      <cac:TenderingTerms>
        <cac:TenderRecipientParty><cac:PartyName><cbc:Name>Registro electrónico</cbc:Name></cac:PartyName></cac:TenderRecipientParty>
        <cac:AwardingTerms>
          <cac:AwardingCriteria><cbc:Description>Oferta económica</cbc:Description><cbc:WeightNumeric>60</cbc:WeightNumeric></cac:AwardingCriteria>
          <cac:AwardingCriteria><cbc:Description>Mejoras técnicas</cbc:Description><cbc:WeightNumeric>40</cbc:WeightNumeric></cac:AwardingCriteria>
        </cac:AwardingTerms>
      </cac:TenderingTerms>
    </cac-place-ext:ContractFolderStatus>
  </entry>

  <entry>
    <id>exp-0002</id>
    <title>Suministro de mobiliario de oficina</title>
    <summary>Expediente 2026/SUM-0002 - Diputación de Prueba - 30000.00 EUR - EN PLAZO</summary>
    <link href="https://contrataciondelestado.es/detalle/exp-0002" />
    <updated>2026-11-24T09:20:00+01:00</updated>
    <cac-place-ext:ContractFolderStatus>
      <cbc:ContractFolderID>2026/SUM-0002</cbc:ContractFolderID>
      <cac-place-ext:ValidNoticeInfo><cbc:IssueDate>2026-11-24</cbc:IssueDate></cac-place-ext:ValidNoticeInfo>
      <cac:ProcurementProject>
        <cbc:Name>Suministro de mobiliario de oficina</cbc:Name>
        <cac:BudgetAmount><cbc:TaxExclusiveAmount>30000.00</cbc:TaxExclusiveAmount></cac:BudgetAmount>
        <cac:RequiredCommodityClassification><cbc:ItemClassificationCode>39130000</cbc:ItemClassificationCode></cac:RequiredCommodityClassification>
      </cac:ProcurementProject>
    </cac-place-ext:ContractFolderStatus>
  </entry>

  <entry>
    <id>exp-0003</id>
    <title>Consultoría e implantación de modelo de IA para atención ciudadana</title>
    <summary>Expediente 2026/IA-0003 - Junta de Prueba - 120000.00 EUR - EN PLAZO</summary>
    <link href="https://contrataciondelestado.es/detalle/exp-0003" />
    <updated>2026-11-24T09:25:00+01:00</updated>
    <cac-place-ext:ContractFolderStatus>
      <cbc:ContractFolderID>2026/IA-0003</cbc:ContractFolderID>
      <cac-place-ext:ValidNoticeInfo><cbc:IssueDate>2026-11-24</cbc:IssueDate></cac-place-ext:ValidNoticeInfo>
      <cac:ProcurementProject>
        <cbc:Name>Consultoría e implantación de modelo de IA para atención ciudadana</cbc:Name>
        <cac:BudgetAmount><cbc:TaxExclusiveAmount>120000.00</cbc:TaxExclusiveAmount></cac:BudgetAmount>
        <cac:RequiredCommodityClassification><cbc:ItemClassificationCode>72212000</cbc:ItemClassificationCode></cac:RequiredCommodityClassification>
      </cac:ProcurementProject>
    </cac-place-ext:ContractFolderStatus>
  </entry>
</feed>
"""

PCAP_TEXTO_SINTETICO = """
CLAUSULA 10. CRITERIOS DE ADJUDICACION
Oferta economica ................ 60 puntos
Mejoras tecnicas ................ 40 puntos

La formula para la valoracion de la oferta economica sera:
Puntos = 60 x (Oferta mas baja / Oferta a valorar)

Se consideraran ofertas anormalmente bajas (baja temeraria) aquellas que
incurran en un valor inferior en mas de 10 unidades porcentuales a la media
aritmetica de las ofertas presentadas.

CLAUSULA 15. FORMA DE PAGO
El pago del precio se realizara mediante un unico pago tras la recepcion
de conformidad del objeto del contrato, previa presentacion de factura.

CLAUSULA 20. PRORROGA
El contrato podra prorrogarse por un periodo adicional de 12 meses, previo
acuerdo expreso de ambas partes.
"""


def run():
    root = etree.fromstring(FEED_XML.encode("utf-8"))
    ns = {"atom": ATOM_NS}
    entries = root.xpath("./atom:entry", namespaces=ns)
    assert len(entries) == 3, f"esperaba 3 entries, vi {len(entries)}"

    parsed = [parse_entry(e) for e in entries]

    # --- Validaciones de parseo CODICE ---
    exp1 = parsed[0]
    assert exp1["expediente"] == "2026/TIC-0001"
    assert exp1["organo_contratacion"] == "Ayuntamiento de Prueba"
    assert exp1["importe_sin_iva"] == "45000.00"
    assert exp1["importe_total_con_iva"] == "54450.00"
    assert "72413000" in exp1["cpvs"]
    assert exp1["fecha_fin_presentacion"] == "2026-12-15"
    assert exp1["hora_fin_presentacion"] == "14:00:00"
    assert len(exp1["criterios_adjudicacion"]) == 2
    print("OK parse_entry: expediente 1 (TIC) parseado correctamente")

    # --- Validaciones de filtros ---
    filtros = Filtros(fecha_objetivo=date(2026, 11, 24))
    assert cumple_filtros(exp1, filtros) is True, "TIC-0001 (45k€, CPV web) debería pasar"
    assert cumple_filtros(parsed[1], filtros) is False, "mobiliario no debería pasar (materia)"
    assert cumple_filtros(parsed[2], filtros) is False, "IA-0003 no debería pasar (120k€ > 70k€)"
    print("OK cumple_filtros: filtra correctamente por materia e importe")

    # --- Validaciones de parseo de PCAP (fase 2) ---
    resultado_pcap = parsear_pcap(PCAP_TEXTO_SINTETICO)
    assert resultado_pcap["forma_pago"] is not None
    assert "temerari" in resultado_pcap["baja_temeraria"].lower()
    assert len(resultado_pcap["baremo_detalle"]) == 2
    assert resultado_pcap["baremo_detalle"][0]["puntos"] == "60"
    print("OK parsear_pcap: extrae baremo, baja temeraria, forma de pago y prórroga")

    # --- Validación de export a DataFrame (sin escribir a disco) ---
    exp1.update(resultado_pcap)
    df_lic, df_baremo = construir_dataframes([exp1])
    assert len(df_lic) == 1
    assert len(df_baremo) == 2
    assert df_lic.iloc[0]["Expediente"] == "2026/TIC-0001"
    print("OK construir_dataframes: genera filas de licitación y de baremo")

    print("\nTODAS LAS PRUEBAS DE HUMO PASARON.")


if __name__ == "__main__":
    run()
