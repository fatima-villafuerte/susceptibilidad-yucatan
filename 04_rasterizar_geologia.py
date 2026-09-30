import os
import glob
import geopandas as gpd
import rasterio
from rasterio.features import rasterize
import fiona
import warnings

warnings.filterwarnings("ignore", category=UserWarning)

# Activar el soporte para KML en fiona
fiona.drvsupport.supported_drivers['KML'] = 'rw'

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_raster_referencia = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
ruta_salida = os.path.join(base_dir, r"Datos\02_Procesados\densidad_fracturas.tif")

def buscar_archivo(nombre_archivo, directorio_base):
    print(f"Buscando '{nombre_archivo}' en tu disco...")
    patron = os.path.join(directorio_base, "**", f"{nombre_archivo}*.kml")
    resultados = glob.glob(patron, recursive=True)
    return resultados[0] if resultados else None

def procesar_geologia():
    nombre_base = "Geologia_SGM" 
    ruta_geologia = buscar_archivo(nombre_base, base_dir)
    
    if not ruta_geologia:
        print(f"Error: No encontré '{nombre_base}.kml'")
        return
        
    print(f"   -> ¡Archivo encontrado en: {ruta_geologia}!")
    print("1. Cargando el KML de Geología (Esto puede tardar)...")
    
    # Los KML de geología suelen tener múltiples capas. Tratamos de leer la primera.
    try:
        capas_kml = fiona.listlayers(ruta_geologia)
        print(f"   -> Capas encontradas en el KML: {capas_kml}")
        geologia = gpd.read_file(ruta_geologia, driver='KML', layer=capas_kml[0])
    except Exception as e:
        print(f"Error leyendo el KML: {e}")
        return

    # Asignar un valor numérico de permeabilidad base (1 = zona fracturada/permeable)
    # Por simplicidad geométrica, le asignamos 1 a todo lo que esté delimitado como polígono en el SGM
    geologia['vuln_num'] = 1
    
    print("2. Validando el Sistema de Coordenadas Original (CRS)...")
    # Los KML por definición siempre están en WGS84 (EPSG:4326)
    if geologia.crs is None:
        geologia.set_crs(epsg=4326, inplace=True)
            
    print("3. Abriendo el DEM como molde...")
    with rasterio.open(ruta_raster_referencia) as ref:
        meta = ref.meta.copy()
        transform = ref.transform
        width = ref.width
        height = ref.height
        crs_ref = ref.crs

    print("4. Reproyectando polígonos al DEM...")
    geologia = geologia.to_crs(crs_ref)

    print("5. Rasterizando (Convirtiendo polígonos a píxeles)...")
    geometrias_y_valores = ((geom, valor) for geom, valor in zip(geologia.geometry, geologia['vuln_num']))
    
    imagen_rasterizada = rasterize(
        shapes=geometrias_y_valores,
        out_shape=(height, width),
        transform=transform,
        fill=0, # 0 = roca maciza / sin fallas
        dtype=rasterio.uint8
    )

    print("6. Exportando el mapa de geología...")
    os.makedirs(os.path.dirname(ruta_salida), exist_ok=True)
    meta.update(dtype=rasterio.uint8, count=1, nodata=0)
    with rasterio.open(ruta_salida, 'w', **meta) as out:
        out.write(imagen_rasterizada, 1)
        
    print(f"¡Éxito! Matriz geológica guardada en {ruta_salida}")

if __name__ == "__main__":
    procesar_geologia()