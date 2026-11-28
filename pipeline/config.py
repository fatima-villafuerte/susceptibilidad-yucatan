"""
Configuración central del proyecto.

Todas las rutas, parámetros de calibración y nombres de capas viven aquí.
Los scripts 00..09 importan este archivo; NO pongas rutas absolutas dentro
de los scripts.

Para cambiar la carpeta base sin editar el código:
    set TESIS_BASE_DIR=D:\\otra\\ruta          (Windows cmd)
    $env:TESIS_BASE_DIR="D:\\otra\\ruta"        (PowerShell)
"""
from pathlib import Path
import os

# ---------------------------------------------------------------------------
# 1. CARPETAS
# ---------------------------------------------------------------------------
BASE_DIR = Path(os.environ.get("TESIS_BASE_DIR",
                               r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"))

DATOS = BASE_DIR / "Datos"
CRUDOS = DATOS / "01_Crudos"              # insumos originales (no se modifican)
PROCESADOS = DATOS / "02_Procesados"      # insumos alineados a la malla de trabajo
MAPAS_CRUDOS = DATOS / "03_Mapas_Crudos"  # salidas de scripts anteriores (se reutilizan)
RESULTADOS = DATOS / "04_Resultados"      # mapas de vulnerabilidad y reportes
WEB = DATOS / "05_Web"                    # lo que se sube a Cloudflare R2

MALLA = PROCESADOS / "00_malla"
PRECIP = PROCESADOS / "precipitacion"
FRACT = PROCESADOS / "fracturas"
FERRO = PROCESADOS / "ferroviario"
FACTORES = PROCESADOS / "factores"
VULN = RESULTADOS / "vulnerabilidad"
REPORTES = RESULTADOS / "reportes"

# ---------------------------------------------------------------------------
# 2. INSUMOS
# ---------------------------------------------------------------------------
def _primero(*rutas):
    """Primera ruta que exista (o la primera de la lista si ninguna existe)."""
    for r in rutas:
        if r.exists():
            return r
    return rutas[0]


MARCO = CRUDOS / "Marco geostadistico" / "31_yucatan" / "conjunto_de_datos"

ENTRADAS = {
    # Continuo de Elevaciones Mexicano (INEGI) 15 m
    "dem": CRUDOS / "inegi_dem" / "31_Yucatán_r15m_v4.tif",
    # Marco Geoestadístico 2025 (solo Yucatán desempaquetado)
    "municipios": MARCO / "31mun.shp",
    "localidades_poligono": MARCO / "31l.shp",     # localidades urbanas y rurales amanzanadas
    "localidades_punto": MARCO / "31lpr.shp",      # localidades rurales puntuales
    # Parquets diarios de clima
    "clima_parquet": PROCESADOS / "clima_parquet" / "YUCATÁN",
    # Cartas geológicas INEGI 1:250 000 (SOLO esta carpeta: en la raíz de
    # 01_Crudos hay copias duplicadas de f1607 y f1610 que no deben contarse dos veces)
    "fracturas_dir": CRUDOS / "Fracturas",
    # Capa ferroviaria nacional
    "ferroviario_dir": CRUDOS / "Ferroviario",
    # Cenotes: se combinan todas las fuentes que existan y se eliminan duplicados (< 50 m)
    "cenotes": [
        CRUDOS / "Ecosistemas_karsticos_de_Yucatan" / "CENOTES_SDS2021_YUC.shp",  # inventario oficial SDS 2021
        CRUDOS / "cenotes_yucatan.gpkg",                                          # OpenStreetMap
    ],
    # Edafología INEGI serie II (nacional; se lee solo el recuadro de Yucatán)
    "edafologia_shp": CRUDOS / "edafologia" / "conjunto_de_datos" / "cdv_edaf_esc_250k_serie II_cont_nac.shp",
    # Ráster de 22b (respaldo si no hay Marco Geoestadístico)
    "uso_suelo_raster": MAPAS_CRUDOS / "uso_suelo_antropogenico.tif",
    # Calidad del agua (hojas SITIOS y RESULTADOS)
    "nitratos_excel": _primero(CRUDOS / "Datos_Limpios_Yucatan.xlsx", BASE_DIR / "Datos_Limpios_Yucatan.xlsx"),
}

# ---------------------------------------------------------------------------
# 3. MALLA DE TRABAJO
# ---------------------------------------------------------------------------
# Trabajar a 15 m (resolución del DEM) genera ~180 millones de píxeles por capa
# y no aporta precisión: los insumos temáticos son 1:250 000 (≈ 125 m de
# precisión cartográfica). 100 m es coherente con la escala de los datos.
CRS_TRABAJO = "EPSG:6372"   # México ITRF2008 / LCC (metros, oficial INEGI)
RESOLUCION = 100            # metros
CLAVE_ENTIDAD = "31"        # Yucatán

# ---------------------------------------------------------------------------
# 4. PRECIPITACIÓN (recalibración)
# ---------------------------------------------------------------------------
CLIMA = {
    # Nombres EXACTOS de columnas en los parquet. Déjalos en None para
    # autodetección; si la autodetección falla, ejecuta
    #   python 02_precipitacion.py --inspeccionar
    # y escribe aquí los nombres reales.
    # Tus parquet: malla diaria de ~250 m (545 331 nodos/día) en UTM 16N
    "col_lon": "UTM_X",
    "col_lat": "UTM_Y",
    "col_precip": "PRECIP",
    "col_fecha": "FECHA",       # si falta, la fecha se toma del nombre del archivo (AAAAMMDD)
    "crs_coords": "EPSG:32616", # UTM zona 16N WGS84
    "max_mm_dia": 400.0,        # registros diarios mayores se consideran error
    "min_completitud": 0.80,    # fracción mínima de días válidos para aceptar un año
    "min_estaciones": 8,        # mínimo de estaciones/nodos para interpolar un año
    "z_atipico": 3.5,           # umbral de residuo de validación cruzada para marcar atípicos
    "idw_potencia": 2.0,
    "idw_vecinos": 8,           # malla densa: con 8 vecinos basta
    "anios": None,              # None = todos; o lista, p.ej. [2018, 2019, 2020]
    "anio_min": 1980,           # fechas fuera de rango se descartan (tu carpeta tiene un
                                # precip_1970.tif: fechas numéricas leídas como época Unix)
    "excluir_anio_en_curso": True,  # el año actual está incompleto (falta la temporada seca)
}

# ---------------------------------------------------------------------------
# 5. FRACTURAS (recalibración)
# ---------------------------------------------------------------------------
FRACTURAS = {
    "patron_shp": "*lg.shp",     # líneas geológicas INEGI
    "incluir": ["falla", "fractura", "lineamiento", "fault", "fracture"],
    "excluir": ["contacto", "curva", "cota", "limite"],
    "buffer_m": 10_000,          # se usan fracturas hasta 10 km fuera del estado (evita efecto borde)
    "radio_densidad_m": 2_500,   # radio de búsqueda del kernel de densidad lineal
    "lambda_distancia_m": 3_000, # decaimiento exponencial de la influencia por distancia
    "peso_densidad": 0.5,        # factor = peso*densidad_norm + (1-peso)*exp(-d/lambda)
}

# ---------------------------------------------------------------------------
# 6. FERROVIARIO (capa nueva)
# ---------------------------------------------------------------------------
FERROVIARIO = {
    # Solo esta capa (líneas de vía) cuenta para km de vía, distancia y exposición.
    # ESTRUCTURA, NODO, ORIGEN_DESTINO y PLACA_KILOMETRICA se publican como capas
    # de consulta; sumar sus líneas duplicaría los kilómetros.
    "capa_vias": "RFN_2025",
    # Filtro opcional por atributo, p.ej. {"ESTATUS": ["EN OPERACION"]} (ver ferroviario_metadatos.md)
    "filtro_vias": {},
    "visibles_web": ["RFN_2025"],  # capas encendidas al abrir el visor
    "simplificar_m": 5,          # tolerancia de simplificación para la web
    "lambda_distancia_m": 1_000, # para el factor opcional de presión ferroviaria
    "usar_en_modelos": False,    # True = se agrega como 7º factor (ajusta PESOS_AHP)
}

# ---------------------------------------------------------------------------
# 7. FACTORES Y MODELOS
# ---------------------------------------------------------------------------
FACTOR_PARAMS = {
    "lambda_cenotes_m": 5_000,
    "dedup_cenotes_m": 50,
    # Uso antrópico: "marco" = huella de localidades del Marco Geoestadístico 2025
    # (uso real, recomendado); "raster" = uso_suelo_antropogenico.tif de 22b, que
    # viene de USOP_* (uso POTENCIAL, no uso actual).
    "fuente_antro": "marco",
    "buffer_localidad_rural_m": 250,
    "suavizado_antro_m": 300,
}

# Edafología -> factor de vulnerabilidad (1 = el suelo casi no atenúa).
# OJO: el ráster 02_Crudo_Edafologia.tif anterior numeraba los grupos en orden
# de aparición (1, 2, 3...) y el script 19 los usaba como si 3 fuera "más
# vulnerable". Aquí la relación es explícita y justificable (espesor/textura,
# análoga al parámetro S de DRASTIC). Ajusta los valores y cítalos en la tesis.
SUELO = {
    "campo": "GRUPO1",           # columna con el grupo de suelo (WRB)
    "valores": {                 # palabra clave (sin acentos) -> factor 0-1
        "leptosol": 1.00, "litosol": 1.00, "rendzina": 0.95, "arenosol": 0.90,
        "regosol": 0.80, "solonchak": 0.60, "cambisol": 0.50, "phaeozem": 0.45,
        "feozem": 0.45, "calcisol": 0.55, "luvisol": 0.35, "nitisol": 0.35,
        "gleysol": 0.30, "histosol": 0.30, "vertisol": 0.20,
        # códigos WRB de 2 letras por si el campo trae abreviaturas
        "lp": 1.00, "ar": 0.90, "rg": 0.80, "sc": 0.60, "cm": 0.50, "ph": 0.45,
        "cl": 0.55, "lv": 0.35, "nt": 0.35, "gl": 0.30, "hs": 0.30, "vr": 0.20,
    },
    "default": 0.50,
}

# Pesos AHP (mismos que el script 19 original). Deben sumar 1.
PESOS_AHP = {
    "cenotes": 0.20, "fracturas": 0.20, "antro": 0.20,
    "dem": 0.10, "suelo": 0.15, "precip": 0.15,
}

# Modelos que se generan en 06_modelos.py
MODELOS = {
    "ahp":   {"nombre": "AHP multicriterio", "activo": True},
    "fuzzy": {"nombre": "Lógica difusa", "activo": True},
    "cop":   {"nombre": "Índice COP (adaptado)", "activo": True},
    "calibrado": {"nombre": "Calibrado con nitratos (evolución diferencial)", "activo": True},
}
MODELO_DEFAULT = "ahp"
PERIODO_REFERENCIA = "climatologia"   # los umbrales de clase se fijan con este periodo

CLASES = {
    1: {"nombre": "Baja", "color": "#1a9850"},
    2: {"nombre": "Media", "color": "#fee08b"},
    3: {"nombre": "Alta", "color": "#fc8d59"},
    4: {"nombre": "Muy alta", "color": "#d73027"},
}

# ---------------------------------------------------------------------------
# 8. WEB
# ---------------------------------------------------------------------------
R2 = {
    "url_publica": "https://pub-5072af8c33b44a75811bcb71a989b296.r2.dev",
    "bucket": "",    # nombre del bucket (también puede ir en pipeline/.env como R2_BUCKET)
}

WEB_CFG = {
    "zoom_min": 6,
    "zoom_max": 12,
    "malla_resumen_m": 1_000,   # malla agregada para estadísticas de zonas dibujadas
    "simplificar_municipios_m": 50,
}


def asegurar_carpetas():
    for p in [PROCESADOS, MALLA, PRECIP, FRACT, FERRO, FACTORES, VULN, REPORTES, WEB]:
        p.mkdir(parents=True, exist_ok=True)
