import os
import glob
import geopandas as gpd
import pandas as pd
import rasterio
from rasterio.features import rasterize
from scipy.ndimage import distance_transform_edt
import numpy as np
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_crudos = os.path.join(base_dir, r"Datos\01_Crudos") 
dir_salida = os.path.join(base_dir, r"Datos\03_Mapas_Crudos")
os.makedirs(dir_salida, exist_ok=True)

ruta_dem = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
ruta_salida = os.path.join(dir_salida, "densidad_fracturas.tif")

# Palabras clave para identificar fracturas en cualquier columna
keywords_falla = ['falla', 'fractura', 'lineamiento']

def preparar_fracturas():
    print("1. Cargando DEM base para alinear coordenadas...")
    with rasterio.open(ruta_dem) as src:
        dem_crs = src.crs
        dem_transform = src.transform
        dem_shape = src.shape
        dem_meta = src.meta.copy()
        mascara = src.read(1) > -500

    print("\n2. Buscando y fusionando cartas geológicas (líneas)...")
    patron_busqueda = os.path.join(dir_crudos, "**", "*lg.shp")
    print(f"   -> Rastreador activado en: {patron_busqueda}")
    
    # Buscar todos los shapefiles de líneas geológicas (*lg.shp) en subcarpetas
    archivos_lineas = glob.glob(patron_busqueda, recursive=True)
    
    if not archivos_lineas:
        print("[!] No se encontraron archivos *lg.shp.")
        print("    Asegúrate de que las carpetas numeradas (ej. 702825675035_s) estén dentro de Datos\\01_Crudos")
        return

    gdfs = []
    for shp in archivos_lineas:
        carpeta_padre = os.path.basename(os.path.dirname(os.path.dirname(shp)))
        print(f"   -> Extrayendo {os.path.basename(shp)} desde la carpeta {carpeta_padre}...")
        
        gdf_temp = gpd.read_file(shp)
        
        # Asegurar CRS nativo si falta
        if gdf_temp.crs is None:
            gdf_temp.set_crs(epsg=6372, inplace=True)
            
        gdfs.append(gdf_temp.to_crs(dem_crs))

    # Unir todas las cartas en un solo mapa continuo
    gdf_completo = gpd.GeoDataFrame(pd.concat(gdfs, ignore_index=True), crs=dem_crs)
    print(f"   -> Mapas fusionados. Total de líneas geológicas: {len(gdf_completo)}")

    print("\n3. Filtrando exclusivamente Fallas y Fracturas...")
    # Buscar en todas las columnas de texto las palabras clave
    mask_fracturas = pd.Series(False, index=gdf_completo.index)
    for col in gdf_completo.select_dtypes(include=['object']).columns:
        mask_fracturas = mask_fracturas | gdf_completo[col].astype(str).str.lower().str.contains('|'.join(keywords_falla))
    
    gdf_fracturas = gdf_completo[mask_fracturas]
    
    if gdf_fracturas.empty:
        print("[!] Ninguna línea coincide con 'Falla' o 'Fractura'.")
        print("    Mostrando los tipos de líneas disponibles para corregir el filtro:")
        for col in gdf_completo.select_dtypes(include=['object']).columns:
            valores = gdf_completo[col].dropna().unique()
            if len(valores) > 0 and len(valores) < 20:
                print(f"    - Columna '{col}': {valores}")
        return
        
    print(f"   -> OK: Se aislaron {len(gdf_fracturas)} segmentos de fracturas/fallas.")

    print("\n4. Rasterizando y calculando Distancia Euclidiana (puede tardar un minuto)...")
    # Crear matriz donde 1 es fractura y 0 es fondo
    geoms = [(geom, 1) for geom in gdf_fracturas.geometry if not geom.is_empty]
    raster_lineas = rasterize(shapes=geoms, out_shape=dem_shape, transform=dem_transform, fill=0, dtype='uint8')
    
    # Calcular distancia desde cada píxel a la fractura más cercana (en metros)
    resolucion = dem_transform[0]
    distancias = distance_transform_edt(raster_lineas == 0) * resolucion
    
    # Aplicar la máscara del estado de Yucatán
    distancias = np.where(mascara, distancias, -1)

    print("\n5. Guardando mapa TIF para los modelos...")
    dem_meta.update(dtype=rasterio.float32, nodata=-1, count=1)
    with rasterio.open(ruta_salida, 'w', **dem_meta) as out:
        out.write(distancias.astype(np.float32), 1)

    print(f"\n¡ÉXITO! Capa de fracturas generada en: {ruta_salida}")
    print("-> Ya puedes integrarla en el archivo 19_modelos_anuales_consolidados.py")

if __name__ == "__main__":
    preparar_fracturas()