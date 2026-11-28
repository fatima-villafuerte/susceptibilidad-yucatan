import os
import glob
import re
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from scipy.interpolate import griddata
import warnings
import gc

warnings.filterwarnings("ignore")

# ==========================================
# 1. RUTAS
# ==========================================
base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_parquets = os.path.join(base_dir, r"Datos\02_Procesados\clima_parquet\YUCATÁN")
ruta_dem = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")

dir_salida = os.path.join(base_dir, r"Datos\01_Crudos\clima_anual")
os.makedirs(dir_salida, exist_ok=True)

print("1. Cargando malla espacial del DEM Maestro...")
# ==========================================
# 2. PREPARAR MALLA DEL DEM
# ==========================================
with rasterio.open(ruta_dem) as src:
    dem_crs = src.crs
    dem_transform = src.transform
    dem_shape = src.shape
    dem_meta = src.meta.copy()
    mascara = src.read(1) > -500

    cols, rows = np.meshgrid(np.arange(dem_shape[1]), np.arange(dem_shape[0]))
    dem_x, dem_y = rasterio.transform.xy(dem_transform, rows, cols)
    dem_x = np.array(dem_x)
    dem_y = np.array(dem_y)

print("2. Clasificando archivos por año...")
# ==========================================
# 3. AGRUPAR ARCHIVOS POR AÑO (Sin abrir los datos aún)
# ==========================================
archivos_parquet = glob.glob(os.path.join(dir_parquets, "*.parquet"))
if not archivos_parquet:
    raise FileNotFoundError("No se encontraron archivos Parquet en la ruta especificada.")

archivos_por_anio = {}
for file in archivos_parquet:
    nombre_base = os.path.basename(file)
    # Buscar el patrón del año en el nombre, ej: clima_YUCATAN_20231120 -> 2023
    match = re.search(r'_?(20\d{2})\d{4}\.parquet', nombre_base)
    if not match:
        match = re.search(r'(20\d{2})', nombre_base)
        
    if match:
        anio = int(match.group(1))
        if anio not in archivos_por_anio:
            archivos_por_anio[anio] = []
        archivos_por_anio[anio].append(file)

print(f"   -> Se detectaron datos para {len(archivos_por_anio)} años distintos.")

# ==========================================
# 4. PROCESAR, INTERPOLAR Y EXPORTAR AÑO POR AÑO
# ==========================================
for anio, archivos in sorted(archivos_por_anio.items()):
    print(f"\n3. Procesando año {anio} ({len(archivos)} archivos diarios)...")
    
    df_list_anio = []
    col_lon, col_lat, col_val = None, None, None
    archivos_omitidos = 0
    
    for file in archivos:
        try:
            df_temp = pd.read_parquet(file)
            if df_temp.empty: 
                archivos_omitidos += 1
                continue
                
            # Identificar columnas dinámicamente
            if col_lon is None:
                col_lat = next(c for c in df_temp.columns if any(k in c.lower() for k in ['y', 'lat']))
                col_lon = next(c for c in df_temp.columns if any(k in c.lower() for k in ['x', 'lon']))
                col_val = next(c for c in df_temp.columns if any(k in c.lower() for k in ['precip', 'lluvia', 'valor', 'rr', 'data']))
            
            # Subconjunto estricto y casteo a float32 para ahorrar 50% de RAM
            df_temp = df_temp[[col_lon, col_lat, col_val]].dropna().astype('float32')
            df_temp[col_val] = np.where(df_temp[col_val] < 0, 0, df_temp[col_val])
            
            df_list_anio.append(df_temp)
            
        except StopIteration:
            archivos_omitidos += 1
        except Exception as e:
            archivos_omitidos += 1
            
    if not df_list_anio:
        print(f"   [!] Año {anio} omitido, no hay datos válidos.")
        continue
        
    print(f"   -> Calculando mediana espacial (Ignorados: {archivos_omitidos})...")
    df_anio_completo = pd.concat(df_list_anio, ignore_index=True)
    df_mediana = df_anio_completo.groupby([col_lon, col_lat])[col_val].sum().reset_index()
    
    # Liberar memoria pesada antes de interpolar
    del df_list_anio
    del df_anio_completo
    gc.collect()

    print("   -> Interpolando y generando mapa raster continuo...")
    gdf_puntos = gpd.GeoDataFrame(
        df_mediana, 
        geometry=gpd.points_from_xy(df_mediana[col_lon], df_mediana[col_lat]), 
        crs="EPSG:4326"
    ).to_crs(dem_crs)
    
    puntos_x = gdf_puntos.geometry.x.values
    puntos_y = gdf_puntos.geometry.y.values
    valores = gdf_puntos[col_val].values
    
    grid_precip = griddata(
        points=(puntos_x, puntos_y),
        values=valores,
        xi=(dem_x, dem_y),
        method='nearest'
    )
    
    # Interpolar los puntos hacia toda la malla del DEM usando 'nearest'
    grid_precip = griddata(
        points=(puntos_x, puntos_y),
        values=valores,
        xi=(dem_x, dem_y),
        method='nearest'
    )
    
    # [!] CORRECCIÓN AQUÍ: Reconstruir la forma 2D de la cuadrícula
    grid_precip = grid_precip.reshape(mascara.shape)
    
    # Aplicar la máscara del estado de Yucatán
    grid_precip = np.where(mascara, grid_precip, -1).astype(np.float32)
    
    # Guardar TIF alineado
    ruta_tif_salida = os.path.join(dir_salida, f"precip_mediana_{anio}.tif")
    dem_meta.update(dtype=rasterio.float32, count=1, nodata=-1)
    
    with rasterio.open(ruta_tif_salida, 'w', **dem_meta) as out:
        out.write(grid_precip, 1)
        
    print(f"   -> GUARDADO: {ruta_tif_salida}")
    
    # Limpieza final del ciclo
    del df_mediana
    del gdf_puntos
    del grid_precip
    gc.collect()

print("\n¡Proceso finalizado exitosamente! Todos los mapas climáticos están generados.")