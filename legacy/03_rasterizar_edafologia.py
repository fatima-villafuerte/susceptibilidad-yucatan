import os
import glob
import geopandas as gpd
import rasterio
from rasterio.features import rasterize
import warnings

warnings.filterwarnings("ignore", category=UserWarning)
warnings.filterwarnings("ignore", category=FutureWarning)

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_raster_referencia = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
ruta_salida = os.path.join(base_dir, r"Datos\02_Procesados\suelo_categorizado.tif")

def buscar_archivo(nombre_archivo, directorio_base):
    print(f"Buscando '{nombre_archivo}' en tu disco...")
    patron = os.path.join(directorio_base, "**", f"{nombre_archivo}*.shp")
    resultados = glob.glob(patron, recursive=True)
    return resultados[0] if resultados else None

def asignar_vulnerabilidad(tipo_suelo):
    tipo = str(tipo_suelo).upper()
    if any(x in tipo for x in ['LEPTO', 'RENDZINA', 'LITO', 'ARENA']):
        return 3
    elif any(x in tipo for x in ['CAMBI', 'PHAEO', 'REGO']):
        return 2
    elif any(x in tipo for x in ['LUVI', 'VERTI', 'NITO', 'GLE', 'ACRI']):
        return 1
    else:
        return 2

def procesar_suelos():
    nombre_base = "cdv_edaf_esc_250k_serie II_cont_nac" 
    ruta_edafologia = buscar_archivo(nombre_base, base_dir)
    
    if not ruta_edafologia:
        print(f"Error: No encontré '{nombre_base}.shp'")
        return
        
    print(f"   -> ¡Archivo encontrado en: {ruta_edafologia}!")
    print("1. Cargando el Shapefile de Edafología...")
    suelos = gpd.read_file(ruta_edafologia)
    
    columna_suelo = None
    for col in ['DOMINANTE', 'TIPO_SUELO', 'SUELO', 'DESCRIPCIO', 'CLAVE_WRB']:
        if col in suelos.columns:
            columna_suelo = col
            break
            
    if not columna_suelo:
        columna_suelo = suelos.select_dtypes(include=['object', 'string']).columns[0]
        
    print(f"   -> Columna identificada: '{columna_suelo}'")
    print("2. Asignando clases de vulnerabilidad...")
    suelos['vuln_num'] = suelos[columna_suelo].apply(asignar_vulnerabilidad)
    
    print("3. Validando el Sistema de Coordenadas Original (CRS)...")
    if suelos.crs is None:
        bounds = suelos.total_bounds
        if -180 <= bounds[0] <= 180 and -90 <= bounds[1] <= 90:
            print("   -> CRS faltante. Asignando WGS84 (EPSG:4326)...")
            suelos.set_crs(epsg=4326, inplace=True)
        else:
            print("   -> CRS faltante. Asignando Proyectadas INEGI (EPSG:6372)...")
            suelos.set_crs(epsg=6372, inplace=True)
            
    print("4. Abriendo el DEM como molde...")
    with rasterio.open(ruta_raster_referencia) as ref:
        meta = ref.meta.copy()
        transform = ref.transform
        width = ref.width
        height = ref.height
        crs_ref = ref.crs

    print("5. Reproyectando polígonos al DEM...")
    suelos = suelos.to_crs(crs_ref)

    print("6. Rasterizando (Convirtiendo polígonos a píxeles)...")
    geometrias_y_valores = ((geom, valor) for geom, valor in zip(suelos.geometry, suelos['vuln_num']))
    
    imagen_rasterizada = rasterize(
        shapes=geometrias_y_valores,
        out_shape=(height, width),
        transform=transform,
        fill=0, 
        dtype=rasterio.uint8
    )

    print("7. Exportando el mapa de suelos...")
    os.makedirs(os.path.dirname(ruta_salida), exist_ok=True)
    meta.update(dtype=rasterio.uint8, count=1, nodata=0)
    with rasterio.open(ruta_salida, 'w', **meta) as out:
        out.write(imagen_rasterizada, 1)
        
    print(f"¡Éxito! Matriz de suelos guardada en {ruta_salida}")

if __name__ == "__main__":
    procesar_suelos()