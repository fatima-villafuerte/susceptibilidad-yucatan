import os
import glob
import polars as pl
import geopandas as gpd
import rasterio
from rasterio.features import rasterize
import numpy as np
import warnings

warnings.filterwarnings("ignore", category=UserWarning)

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_raster_referencia = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
ruta_salida_precip = os.path.join(base_dir, r"Datos\02_Procesados\clima_precip_historica.tif")
ruta_salida_tmax = os.path.join(base_dir, r"Datos\02_Procesados\clima_tmax_historica.tif")

def procesar_clima_memoria_optima():
    print("1. Buscando archivos de clima...")
    patron = os.path.join(base_dir, "**", "clima_YUCATÁN*.parquet")
    archivos = glob.glob(patron, recursive=True)
    
    if not archivos:
        print("Error: No encontré los archivos parquet.")
        return
        
    print(f"   -> Se encontraron {len(archivos)} archivos diarios.")
    
    # Identificar nombres de columnas automáticamente leyendo solo 1 fila
    df_muestra = pl.read_parquet(archivos[0], n_rows=1)
    col_precip = next((c for c in df_muestra.columns if 'PRECIP' in c.upper() or 'PRCP' in c.upper() or 'LLUVIA' in c.upper()), None)
    col_tmax = next((c for c in df_muestra.columns if 'TMAX' in c.upper() or 'MAX' in c.upper()), None)

    print("\n2. Calculando promedio acumulativo (Bajo consumo de memoria RAM)...")
    
    coordenadas = None
    suma_precip = None
    suma_tmax = None
    conteos_precip = None
    conteos_tmax = None
    
    archivos_procesados = 0
    
    for archivo in archivos:
        try:
            # Leer SOLO 4 columnas para ahorrar muchísima memoria
            df = pl.read_parquet(archivo, columns=["UTM_X", "UTM_Y", col_precip, col_tmax])
            # Ordenar por coordenadas asegura que siempre sumemos el píxel correcto con su par
            df = df.sort(["UTM_X", "UTM_Y"])
            
            # Convertir a arreglos matemáticos de Numpy
            arr_precip = df[col_precip].fill_null(0).to_numpy()
            arr_tmax = df[col_tmax].fill_null(0).to_numpy()
            
            # Crear máscaras para saber si el dato era válido y poder sacar el promedio real
            valid_precip = df[col_precip].is_not_null().to_numpy().astype(int)
            valid_tmax = df[col_tmax].is_not_null().to_numpy().astype(int)
            
            if coordenadas is None:
                # Inicializamos los contenedores en blanco durante el primer archivo
                coordenadas = df.select(["UTM_X", "UTM_Y"])
                suma_precip = np.zeros_like(arr_precip, dtype=np.float64)
                suma_tmax = np.zeros_like(arr_tmax, dtype=np.float64)
                conteos_precip = np.zeros_like(arr_precip, dtype=np.int32)
                conteos_tmax = np.zeros_like(arr_tmax, dtype=np.int32)
                
            # Acumular matemáticamente
            suma_precip += arr_precip
            suma_tmax += arr_tmax
            conteos_precip += valid_precip
            conteos_tmax += valid_tmax
            
            archivos_procesados += 1
            if archivos_procesados % 500 == 0:
                print(f"   -> Procesados {archivos_procesados} de {len(archivos)} archivos...")
                
        except Exception as e:
            # Si un archivo está dañado, lo ignoramos y seguimos
            continue
            
    print("\n3. Calculando la media multianual final...")
    # Evitar divisiones entre cero
    conteos_precip[conteos_precip == 0] = 1
    conteos_tmax[conteos_tmax == 0] = 1
    
    media_precip = suma_precip / conteos_precip
    media_tmax = suma_tmax / conteos_tmax
    
    print("4. Convirtiendo a geometrías espaciales...")
    df_final = coordenadas.to_pandas()
    df_final['PRECIP_MEDIA'] = media_precip
    df_final['TMAX_MEDIA'] = media_tmax
    
    gdf = gpd.GeoDataFrame(
        df_final, 
        geometry=gpd.points_from_xy(df_final['UTM_X'], df_final['UTM_Y']),
        crs="EPSG:32616"
    )
    
    print("5. Abriendo el DEM como molde...")
    with rasterio.open(ruta_raster_referencia) as ref:
        meta = ref.meta.copy()
        transform = ref.transform
        width = ref.width
        height = ref.height
        crs_ref = ref.crs

    if gdf.crs != crs_ref:
        print("6. Alineando coordenadas con el DEM...")
        gdf = gdf.to_crs(crs_ref)

    def exportar_raster(columna, ruta_salida, tipo_dato, valor_vacio):
        print(f"   -> Rasterizando {columna}...")
        geom_y_valores = ((geom, valor) for geom, valor in zip(gdf.geometry, gdf[columna]))
        
        imagen_rasterizada = rasterize(
            shapes=geom_y_valores,
            out_shape=(height, width),
            transform=transform,
            fill=valor_vacio,
            dtype=tipo_dato
        )
        
        meta.update(dtype=tipo_dato, count=1, nodata=valor_vacio)
        with rasterio.open(ruta_salida, 'w', **meta) as out:
            out.write(imagen_rasterizada, 1)

    print("7. Exportando mapas finales TIF...")
    os.makedirs(os.path.dirname(ruta_salida_precip), exist_ok=True)
    
    exportar_raster("PRECIP_MEDIA", ruta_salida_precip, rasterio.float32, -9999)
    exportar_raster("TMAX_MEDIA", ruta_salida_tmax, rasterio.float32, -9999)

    print("\n¡Éxito total! Mapas climáticos guardados en la carpeta 02_Procesados.")

if __name__ == "__main__":
    procesar_clima_memoria_optima()