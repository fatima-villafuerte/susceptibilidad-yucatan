import os
import glob
import pandas as pd
import numpy as np
import rasterio
from scipy.interpolate import griddata
import warnings

warnings.filterwarnings("ignore")

# 1. Rutas del Proyecto
base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_parquets = os.path.join(base_dir, r"Datos\02_Procesados\clima_parquet\YUCATÁN")
ruta_dem = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
dir_salida_clima = os.path.join(base_dir, r"Datos\01_Crudos\clima_mensual")

os.makedirs(dir_salida_clima, exist_ok=True)

def procesar_parquets_optimizado():
    print("1. Buscando archivos Parquet de Clima...")
    patron = os.path.join(dir_parquets, "*.parquet")
    archivos_parquet = glob.glob(patron)
    
    if not archivos_parquet:
        patron_rec = os.path.join(dir_parquets, "**", "*.parquet")
        archivos_parquet = glob.glob(patron_rec, recursive=True)

    if not archivos_parquet:
        print(f"ERROR: No se encontraron archivos .parquet en {dir_parquets}")
        return

    print(f"   -> Encontrados {len(archivos_parquet)} archivos Parquet diarios.")

    print("\n2. Procesando la serie temporal dinámicamente por archivo...")
    acumulador = {}
    archivos_procesados = 0
    archivos_omitidos = 0

    for i, f in enumerate(archivos_parquet, 1):
        if i % 1000 == 0 or i == len(archivos_parquet):
            print(f"   -> Leyendo día {i}/{len(archivos_parquet)}...")

        try:
            df = pd.read_parquet(f)
            col_cols = df.columns.tolist()
            
            col_lat = next((c for c in col_cols if any(k in c.lower() for k in ['utm_y', 'lat', 'y'])), None)
            col_lon = next((c for c in col_cols if any(k in c.lower() for k in ['utm_x', 'lon', 'x'])), None)
            col_precip = next((c for c in col_cols if any(k in c.lower() for k in ['precip', 'lluvia', 'pr'])), None)
            col_fecha = next((c for c in col_cols if any(k in c.lower() for k in ['fecha', 'date'])), None)

            if not all([col_lat, col_lon, col_precip, col_fecha]):
                archivos_omitidos += 1
                continue

            df[col_fecha] = pd.to_datetime(df[col_fecha])
            df['mes'] = df[col_fecha].dt.month

            sub_df = df[[col_lon, col_lat, col_precip, 'mes']].dropna()
            grouped = sub_df.groupby([col_lon, col_lat, 'mes'])[col_precip].agg(['sum', 'count']).reset_index()

            for row in grouped.itertuples(index=False):
                # Redondeamos coordenadas a 3 decimales para consolidar puntos de estaciones/píxeles idénticos
                key = (round(float(row[0]), 3), round(float(row[1]), 3), int(row[2]))
                suma_val, count_val = float(row[3]), int(row[4])
                
                if key in acumulador:
                    acumulador[key][0] += suma_val
                    acumulador[key][1] += count_val
                else:
                    acumulador[key] = [suma_val, count_val]

            archivos_procesados += 1

        except Exception:
            archivos_omitidos += 1
            continue

    print(f"\n   -> Resumen de lectura: {archivos_procesados} procesados con éxito.")

    print("\n3. Consolidadndo datos promediados por mes...")
    registros = []
    for (lon, lat, mes), (suma, count) in acumulador.items():
        promedio = suma / count if count > 0 else 0.0
        registros.append({'lon': lon, 'lat': lat, 'mes': mes, 'precip': promedio})

    clima_mensual_df = pd.DataFrame(registros)

    print("\n4. Cargando plantilla espacial del DEM...")
    with rasterio.open(ruta_dem) as dem_src:
        dem_data = dem_src.read(1)
        meta = dem_src.meta.copy()
        bounds = dem_src.bounds
        width, height = dem_src.width, dem_src.height
        mascara_tierra = dem_data > -500

    # Crear rejilla espacial
    grid_x, grid_y = np.meshgrid(
        np.linspace(bounds.left, bounds.right, width),
        np.linspace(bounds.top, bounds.bottom, height)
    )

    nombres_meses = [
        "01_enero", "02_febrero", "03_marzo", "04_abril", "05_mayo", "06_junio",
        "07_julio", "08_agosto", "09_septiembre", "10_octubre", "11_noviembre", "12_diciembre"
    ]

    print("\n5. Interpolando mapas mensuales con griddata (Eficiente en memoria)...")
    for mes_num in range(1, 13):
        mes_str = nombres_meses[mes_num - 1]
        print(f"   -> Generando TIF: Mes {mes_num:02d} ({mes_str})...")

        sub_df = clima_mensual_df[clima_mensual_df['mes'] == mes_num]
        
        if len(sub_df) == 0:
            print(f"      [Aviso] Sin datos para el mes {mes_num}")
            continue

        points = sub_df[['lon', 'lat']].values
        values = sub_df['precip'].values

        # Interpolación lineal con relleno por el vecino más cercano para bordes costeros
        grid_linear = grid_data = griddata(points, values, (grid_x, grid_y), method='linear')
        grid_nearest = griddata(points, values, (grid_x, grid_y), method='nearest')
        
        # Combinar: si la interpolación lineal deja huecos en los bordes marinos, los cubre el vecino más cercano
        raster_interp = np.where(np.isnan(grid_linear), grid_nearest, grid_linear).astype(np.float32)

        # Cortar con la máscara costera de Yucatán
        raster_limpio = np.where(mascara_tierra, raster_interp, -9999.0)

        ruta_tif_salida = os.path.join(dir_salida_clima, f"precip_{mes_str}.tif")
        meta.update(dtype=rasterio.float32, count=1, nodata=-9999.0)
        
        with rasterio.open(ruta_tif_salida, 'w', **meta) as out:
            out.write(raster_limpio, 1)

    print(f"\n¡Éxito! Los 12 archivos TIF mensuales se guardaron en: {dir_salida_clima}")

if __name__ == "__main__":
    procesar_parquets_optimizado()