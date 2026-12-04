"""
Configuración del scraper de licitaciones PLACSP.

Pensado para que una sola fuente de verdad controle qué se busca:
fecha objetivo, materia (CPV + palabras clave) e importe máximo.
Así, para "extenderlo a otra plataforma / escalar" basta con añadir
otra entrada en FEEDS o cambiar estos parámetros vía CLI.
"""

import os
from dataclasses import dataclass, field
from datetime import date

# Raíz del proyecto = carpeta padre de scripts/ (donde vive este config.py).
# Antes estas rutas estaban escritas a fuego como "/home/claude/licitaciones/..."
# (la ruta del entorno donde se escribió el código originalmente) en vez de
# relativas al proyecto — en cualquier otra máquina (tu droplet incluido) eso
# creaba una carpeta ajena al repo en vez de usar ./data dentro del proyecto.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Feed oficial de sindicación de licitaciones (todas las publicadas en
# perfiles de contratante alojados en la PLACSP, excluyendo contratos menores).
# Fuente: especificación de sindicación v1.3 (Ministerio de Hacienda).
FEED_URL = (
    "https://contrataciondelestado.es/sindicacion/sindicacion_643/"
    "licitacionesPerfilesContratanteCompleto3.atom"
)

# Namespaces CODICE/UBL usados en cada <entry> del feed.
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "at": "http://purl.org/atompub/tombstones/1.0",
    "cac": "urn:dgpe:names:draft:codice:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:dgpe:names:draft:codice:schema:xsd:CommonBasicComponents-2",
    "cac-place-ext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:"
                     "CommonAggregateComponents-2",
    "cbc-place-ext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:"
                     "CommonBasicComponents-2",
}

# CPV (Vocabulario Común de Contratos Públicos) relevantes para
# "desarrollo web, software e inteligencia artificial".
# Se usan como PREFIJOS: cualquier CPV que empiece por uno de estos códigos
# cuenta como materia objetivo (ej. "72212000" matchea con prefijo "7221").
CPV_PREFIXES_OBJETIVO = [
    "7200",   # Servicios TI: consultoría, desarrollo de software, Internet y apoyo
    "7221",   # Servicios de programación de software de aplicaciones/paquetes
    "7223",   # Desarrollo de software a medida
    "7224",   # Análisis de sistemas y programación
    "7225",   # Sistemas y servicios de información / paquetes informáticos
    "7226",   # Servicios relacionados con el software
    "7241",   # Diseño y desarrollo de sitios/páginas web (World Wide Web)
    "7241500", # servicios de proveedores de alojamiento (hosting) web
    "4800",   # Paquetes de software y sistemas de información
    "4860",   # Paquetes de software de bases de datos y operativos
]

# El CPV 2008 no tiene un código dedicado a "inteligencia artificial", así que
# además se hace un filtro por texto sobre título/objeto/resumen.
KEYWORDS_OBJETIVO = [
    "inteligencia artificial", " ia ", "machine learning", "aprendizaje automático",
    "chatbot", "modelo de lenguaje", "llm", "visión artificial", "deep learning",
    "software", "aplicación web", "aplicación móvil", "plataforma web",
    "desarrollo web", "página web", "sitio web", "portal web", "sistema informático",
    "desarrollo de software", "programación", "api", "app móvil",
]

IMPORTE_MAXIMO = 70_000.0  # € sin IVA, según el reto

OUTPUT_DIR = os.path.join(_PROJECT_ROOT, "data")
CACHE_DIR = os.path.join(_PROJECT_ROOT, "data", "cache")
PLIEGOS_DIR = os.path.join(_PROJECT_ROOT, "data", "pliegos")

HTTP_TIMEOUT = 30
HTTP_HEADERS = {
    "User-Agent": "licitaciones-fde-bot/1.0 (+contacto: ray.torres@example.com)",
}

# Máximo de páginas del feed a recorrer hacia atrás antes de rendirse
# (protección ante bucles / feed caído). Cada página trae hasta ~500 entradas.
MAX_PAGINAS = 60


@dataclass
class Filtros:
    fecha_objetivo: date
    cpv_prefixes: list = field(default_factory=lambda: CPV_PREFIXES_OBJETIVO)
    keywords: list = field(default_factory=lambda: KEYWORDS_OBJETIVO)
    importe_maximo: float = IMPORTE_MAXIMO