import os
import glob
import pandas as pd
import numpy as np
import rasterio
from scipy.interpolate import griddata

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_parquets = os.path.join(base_dir, r"Datos\02_Procesados\clima_parquet\YUCATÁN")
ruta_dem = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
dir_salida = os.path.join(base_dir, r"Datos\01_Crudos\clima_anual")
os.makedirs(dir_salida, exist_ok=True)

def generar_anuales():
    archivos = glob.glob(os.path.join(dir_parquets, "**", "*.parquet"), recursive=True)
    acumulador = {}
    
    print("1. Leyendo datos diarios para acumular por año...")
    for i, f in enumerate(archivos):
        try:
            df = pd.read_parquet(f)
            c_lat = next(c for c in df.columns if any(k in c.lower() for k in ['y', 'lat']))
            c_lon = next(c for c in df.columns if any(k in c.lower() for k in ['x', 'lon']))
            c_pr = next(c for c in df.columns if any(k in c.lower() for k in ['precip', 'pr', 'lluvia']))
            c_fecha = next(c for c in df.columns if any(k in c.lower() for k in ['fecha', 'date']))

            df[c_fecha] = pd.to_datetime(df[c_fecha])
            df['year'] = df[c_fecha].dt.year
            
            sub = df[[c_lon, c_lat, c_pr, 'year']].dropna()
            for r in sub.itertuples(index=False):
                k = (round(r[0],3), round(r[1],3), int(r[3]))
                if k in acumulador:
                    acumulador[k] += r[2]
                else:
                    acumulador[k] = r[2]
        except: continue

    print("2. Interpolando mapas anuales...")
    # Convertir a DataFrame, agrupando para sacar promedio diario del año y luego anualizado (* 365)
    # Para simplificar, tomaremos el promedio de la lluvia registrada * 365
    df_res = pd.DataFrame([{'lon':k[0], 'lat':k[1], 'year':k[2], 'precip': v} for k, v in acumulador.items()])
    
    with rasterio.open(ruta_dem) as src:
        mascara = src.read(1) > -500
        meta = src.meta.copy()
        bounds = src.bounds
        gx, gy = np.meshgrid(np.linspace(bounds.left, bounds.right, src.width),
                             np.linspace(bounds.top, bounds.bottom, src.height))

    for yr in sorted(df_res['year'].unique()):
        sub = df_res[df_res['year'] == yr]
        if len(sub) == 0: continue
        print(f" -> Año {yr}...")
        
        pts, vals = sub[['lon', 'lat']].values, sub['precip'].values
        grid_lin = griddata(pts, vals, (gx, gy), method='linear')
        grid_near = griddata(pts, vals, (gx, gy), method='nearest')
        interp = np.where(np.isnan(grid_lin), grid_near, grid_lin)
        
        limpio = np.where(mascara, interp, -9999.0)
        
        meta.update(dtype=rasterio.float32, nodata=-9999.0)
        with rasterio.open(os.path.join(dir_salida, f"precip_{yr}.tif"), 'w', **meta) as out:
            out.write(limpio.astype(np.float32), 1)

if __name__ == "__main__":
    generar_anuales()