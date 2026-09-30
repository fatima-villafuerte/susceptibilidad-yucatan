import os
import glob
import pandas as pd
import geopandas as gpd
import rasterio
import numpy as np
from scipy.ndimage import gaussian_filter
import warnings

warnings.filterwarnings("ignore", category=UserWarning)
warnings.filterwarnings("ignore", category=FutureWarning)

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_raster_referencia = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
ruta_salida = os.path.join(base_dir, r"Datos\02_Procesados\densidad_pozos.tif")

def buscar_archivo(nombre_archivo, directorio_base):
    print(f"Buscando '{nombre_archivo}' en tu disco...")
    # Buscamos tanto .csv como .xlsx por si acaso
    patron_csv = os.path.join(directorio_base, "**", f"{nombre_archivo}*.csv")
    patron_xls = os.path.join(directorio_base, "**", f"{nombre_archivo}*.xlsx")
    
    resultados = glob.glob(patron_csv, recursive=True) + glob.glob(patron_xls, recursive=True)
    return resultados[0] if resultados else None

def procesar_pozos():
    nombre_base = "pozos_yucatan" 
    ruta_pozos = buscar_archivo(nombre_base, base_dir)
    
    if not ruta_pozos:
        print(f"Error: No encontré el archivo '{nombre_base}' (ni .csv ni .xlsx)")
        return
        
    print(f"   -> ¡Archivo encontrado en: {ruta_pozos}!")
    print("1. Cargando la base de datos tabular de CONAGUA...")
    
    if ruta_pozos.endswith('.csv'):
        try:
            df = pd.read_csv(ruta_pozos, encoding='utf-8')
        except:
            df = pd.read_csv(ruta_pozos, encoding='latin1')
    else:
        df = pd.read_excel(ruta_pozos)
        
    print("2. Extrayendo coordenadas de los títulos...")
    # CONAGUA a veces nombra las columnas diferente (LATITUD, Latitud, etc.)
    col_lat = [c for c in df.columns if 'LAT' in c.upper()][0]
    col_lon = [c for c in df.columns if 'LON' in c.upper()][0]
    
    df = df.dropna(subset=[col_lat, col_lon])
    pozos = gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df[col_lon], df[col_lat]), crs="EPSG:4326")
    
    print("3. Abriendo el DEM como molde...")
    with rasterio.open(ruta_raster_referencia) as ref:
        meta = ref.meta.copy()
        transform = ref.transform
        width = ref.width
        height = ref.height
        crs_ref = ref.crs

    print("4. Reproyectando los puntos de extracción al DEM...")
    pozos = pozos.to_crs(crs_ref)

    print("5. Creando Matriz de Densidad (KDE)... Esto tardará unos segundos...")
    # 5.1 Crear matriz vacía
    matriz_densidad = np.zeros((height, width), dtype=np.float32)
    
    # 5.2 Contar cuántos pozos caen en cada píxel
    for geom in pozos.geometry:
        fila, col = rasterio.transform.rowcol(transform, geom.x, geom.y)
        if 0 <= fila < height and 0 <= col < width:
            matriz_densidad[fila, col] += 1
            
    # 5.3 Aplicar un filtro Gaussiano (Heatmap) para dispersar la densidad a los píxeles vecinos
    # Sigma controla el "radio de influencia" del pozo (ej. 30 píxeles = ~450 metros)
    matriz_densidad = gaussian_filter(matriz_densidad, sigma=30)
    
    # 5.4 Normalizar de 0 a 1 para que Machine Learning lo entienda mejor
    max_val = matriz_densidad.max()
    if max_val > 0:
        matriz_densidad = matriz_densidad / max_val

    print("6. Exportando el mapa de densidad...")
    os.makedirs(os.path.dirname(ruta_salida), exist_ok=True)
    meta.update(dtype=rasterio.float32, count=1, nodata=-9999)
    with rasterio.open(ruta_salida, 'w', **meta) as out:
        out.write(matriz_densidad, 1)
        
    print(f"¡Éxito! Matriz de densidad de pozos guardada en {ruta_salida}")

if __name__ == "__main__":
    procesar_pozos()