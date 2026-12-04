# Scraper de licitaciones PLACSP — reto FDE Impulsax

Extrae las licitaciones publicadas en una fecha dada en la Plataforma de
Contratación del Sector Público (PLACSP), filtradas por materia
(web/software/IA) e importe (<70.000 € sin IVA), y genera un Excel con los
4 bloques pedidos: datos básicos, objeto, importes/duración/pago, baremo
y cierre.

## ⚠️ Importante: dónde ejecutar esto

Este código se preparó dentro de un entorno Claude en la nube cuyo acceso
a internet está restringido a una allowlist (gestores de paquetes, GitHub).
`contrataciondelestado.es` **no está en esa lista**, así que aquí no pude
hacer una corrida real contra el feed en vivo — lo validé con un feed
ATOM/CODICE *sintético* que reproduce fielmente la especificación oficial
(ver `scripts/test_smoke.py`, que pasa end-to-end: parseo → filtros →
parseo de PCAP → Excel).

**Ray: ejecuta esto en tu propia máquina o en una sesión de Claude Code con
internet sin restricciones** (exactamente el entorno que menciona el reto).
Debería funcionar tal cual contra el feed real; si algún XPath no encaja
exactamente (la especificación es de 2020 y puede haber variaciones de
campo a campo), el error será localizado y rápido de ajustar — el diseño
modular (`feed_client.py` vs `pliego_parser.py`) hace eso trivial.

## Arquitectura (2 fases)

1. **Fase 1 — Feed CODICE** (`feed_client.py`): descarga el feed oficial de
   sindicación (ATOM + extensión CODICE/UBL), pagina hacia atrás (RFC 5005)
   hasta cubrir la fecha objetivo, y extrae de cada entrada: expediente,
   órgano, título, resumen, importes, CPV, fecha de cierre, criterios de
   adjudicación (criterio + peso) y enlaces a los pliegos (PCAP/PPT).
   Esto cubre casi todo el bloque "datos básicos" + "cuánto pagan" (parcial)
   + buena parte del "baremo".

2. **Fase 2 — Pliego administrativo (PCAP) en PDF** (`pliego_parser.py`):
   el feed CODICE **no** trae estructurada la fórmula de precio, el umbral
   de baja temeraria ni la forma de pago — eso vive como texto libre en el
   PCAP. Esta fase descarga el PDF enlazado y usa heurísticas de regex para
   extraer esos tres bloques. Si el PDF es escaneado (imagen sin texto),
   se marca `"revisar manualmente (PDF escaneado)"` en vez de fallar.

3. **Exportación** (`export_excel.py`): un Excel con dos hojas —
   `Licitaciones` (una fila por expediente, todas las columnas pedidas) y
   `Baremos` (una fila por criterio, para que la tabla criterio/puntos no
   quede apretada en una sola celda).

## Por qué dos fases y no "todo scraping bruto"

El formulario pregunta explícitamente por nivel de scraping (Playwright,
APIs, feeds XML/ATOM...). PLACSP expone un feed ATOM/CODICE oficial y
estructurado — usarlo en vez de renderizar la web con Playwright es la
opción "avanzada" correcta: más rápido, sin fragilidad de selectores CSS,
y con datos ya tipados. Playwright solo entraría si el PCAP no tuviera URL
directa de descarga y hubiera que navegar el perfil del contratante para
encontrarlo (extensión posible, no fue necesaria en el diseño del feed).

## Uso

```bash
cd scripts
pip install -r requirements.txt

# Corrida completa (feed + pliegos) para el día del reto:
python main.py --fecha 2026-11-24

# Solo fase 1, para iterar rápido sin descargar PDFs:
python main.py --fecha 2026-11-24 --sin-pliegos

# Prueba de humo sin red (valida el pipeline con datos sintéticos):
python test_smoke.py
```

El resultado queda en `data/licitaciones_2026-11-24.xlsx`.

## Automatización diaria ("cómo lo dejarías funcionando solo")

```bash
# crontab -e
# Cada día a las 07:00, procesa las licitaciones publicadas el día anterior
0 7 * * * cd /ruta/al/proyecto/scripts && /usr/bin/python3 main.py --fecha ayer >> /var/log/placsp_scraper.log 2>&1
```

- `--fecha ayer` cubre el día natural de publicación (los feeds de PLACSP
  se consolidan con cierto retraso).
- La caché en `data/cache/` evita re-descargar páginas del feed si el
  script se relanza el mismo día (reintentos tras fallo).
- Para alertas, basta con enganchar el log a un webhook de Slack/email
  cuando `grep -q "ERROR"` o cuando el Excel generado tenga 0 filas.
- Ver sección "Automatización/escalado" más abajo para extender a CCAA
  o convertirlo en SaaS multi-tenant.

## Limitaciones conocidas

- El umbral exacto de baja temeraria y la fórmula de precio se extraen por
  regex sobre texto libre: cubren los patrones más comunes en PCAP
  estandarizados, pero un PCAP con redacción atípica puede requerir ajustar
  `filtros.py` (los patrones `ABNORMAL_RE`, `FORMA_PAGO_RE`, `BAREMO_LINEA_RE`).
- PDFs escaneados (sin capa de texto) no se parsean — se marcan para
  revisión manual. Añadir OCR (ej. `pytesseract`) es la extensión natural.
- La lista de CPV y keywords en `config.py` es editable: así se filtra para
  "otra plataforma" o "otra materia" sin tocar el resto del código.
