import os
import geopandas as gpd
import rasterio
import numpy as np
from scipy.ndimage import distance_transform_edt
from rasterio.transform import rowcol
import warnings

# Silenciar advertencias de geometría de GeoPandas
warnings.filterwarnings("ignore", category=UserWarning)

# Rutas exactas basadas en la estructura de tu PC
base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_cenotes = os.path.join(base_dir, r"Datos\01_Crudos\cenotes_yucatan.gpkg")
ruta_raster_referencia = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
ruta_salida = os.path.join(base_dir, r"Datos\02_Procesados\distancia_cenotes.tif")

# Crear carpeta de procesados si no existe
os.makedirs(os.path.dirname(ruta_salida), exist_ok=True)

def crear_mapa_distancia_cenotes():
    print("1. Cargando raster de referencia (DEM) y cenotes...")
    
    with rasterio.open(ruta_raster_referencia) as ref:
        meta = ref.meta.copy()
        transform = ref.transform
        width = ref.width
        height = ref.height
        crs_referencia = ref.crs

    cenotes = gpd.read_file(ruta_cenotes)
    if cenotes.crs != crs_referencia:
        cenotes = cenotes.to_crs(crs_referencia)

    print("2. Creando matriz espacial base...")
    matriz_base = np.ones((height, width), dtype=np.float32)

    print("3. Quemando los cenotes en la matriz (Esto puede tardar unos segundos)...")
    for geom in cenotes.geometry:
        if geom.geom_type == 'Point':
            fila, col = rowcol(transform, geom.x, geom.y)
            # Asegurarnos de que el cenote caiga dentro de los límites del mapa
            if 0 <= fila < height and 0 <= col < width:
                matriz_base[fila, col] = 0

    print("4. Calculando mapa de distancia Euclidiana...")
    # La resolución se toma de la matriz de transformación del DEM
    resolucion = transform.a 
    mapa_distancia = distance_transform_edt(matriz_base) * resolucion

    print("5. Exportando el nuevo Raster (distancia_cenotes.tif)...")
    meta.update(dtype=rasterio.float32, count=1, nodata=-9999)
    
    with rasterio.open(ruta_salida, 'w', **meta) as out:
        out.write(mapa_distancia, 1)
        
    print(f"¡Éxito! Mapa de distancia guardado en {ruta_salida}")

if __name__ == "__main__":
    crear_mapa_distancia_cenotes()