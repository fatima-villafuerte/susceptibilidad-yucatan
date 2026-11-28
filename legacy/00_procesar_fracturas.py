import os
import glob
import geopandas as gpd
import pandas as pd
import rasterio
from rasterio.features import rasterize
from rasterio.mask import mask
from shapely.geometry import box
import numpy as np
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_dem = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
carpetas_fracturas = os.path.join(base_dir, r"Datos\01_Crudos\Fracturas") # Ajustado a la ruta de tu error
ruta_salida_tif = os.path.join(base_dir, r"Datos\03_Mapas_Crudos\densidad_fracturas.tif")

def procesar_fracturas():
    print("1. Leyendo el DEM base para obtener dimensiones y proyección...")
    with rasterio.open(ruta_dem) as dem_src:
        dem_meta = dem_src.meta.copy()
        dem_transform = dem_src.transform
        dem_crs = dem_src.crs
        dem_shape = dem_src.shape
        bbox = box(dem_src.bounds.left, dem_src.bounds.bottom, dem_src.bounds.right, dem_src.bounds.top)
        gdf_bbox = gpd.GeoDataFrame({'geometry': [bbox]}, crs=dem_crs)

    print("2. Buscando archivos Shapefile de fracturas (líneas) en las subcarpetas...")
    patron_busqueda = os.path.join(carpetas_fracturas, "**", "conjunto_de_datos", "*.shp")
    archivos_shp = glob.glob(patron_busqueda, recursive=True)
    
    # Filtro específico para archivos de líneas geológicas del INEGI (terminan en lg.shp)
    archivos_shp = [f for f in archivos_shp if f.lower().endswith('lg.shp')]
    
    if not archivos_shp:
        print("ERROR: No se encontraron shapefiles terminados en 'lg.shp'.")
        return

    print(f"   Se encontraron {len(archivos_shp)} archivos. Unificando...")
    lista_gdfs = []
    for shp in archivos_shp:
        try:
            gdf = gpd.read_file(shp)
            
            # 1. Filtrar solo las geometrías tipo línea (descartar puntos/polígonos si se colaron)
            gdf = gdf[gdf.geometry.type.isin(['LineString', 'MultiLineString'])]
            
            # 2. Solucionar el error de "naive geometries"
            if gdf.crs is None:
                # Si no tiene sistema definido, asignamos WGS84 por defecto (INEGI)
                gdf.set_crs(epsg=4326, inplace=True)
                
            # 3. Transformar al sistema de coordenadas del DEM
            if gdf.crs != dem_crs:
                gdf = gdf.to_crs(dem_crs)
                
            lista_gdfs.append(gdf)
            print(f"   - {os.path.basename(shp)} procesado con éxito.")
        except Exception as e:
            print(f"Error procesando {shp}: {e}")

    if not lista_gdfs:
        print("No se pudo extraer geometría de ningún archivo.")
        return

    # Unir todos los shapefiles
    gdf_fracturas_peninsula = gpd.GeoDataFrame(pd.concat(lista_gdfs, ignore_index=True), crs=dem_crs)

    print("3. Recortando las fracturas al límite geográfico del DEM de Yucatán...")
    gdf_fracturas_yucatan = gpd.clip(gdf_fracturas_peninsula, gdf_bbox)

    print("4. Rasterizando...")
    geometrias = [(geom, 1) for geom in gdf_fracturas_yucatan.geometry if geom.is_valid and not geom.is_empty]

    matriz_rasterizada = rasterize(
        geometrias,
        out_shape=dem_shape,
        transform=dem_transform,
        fill=0,
        default_value=1,
        dtype=rasterio.float32
    )

    print("5. Guardando el mapa de fracturas...")
    dem_meta.update(dtype=rasterio.float32, count=1, nodata=-1)
    
    with rasterio.open(ruta_dem) as dem_src:
        dem_data = dem_src.read(1)
        mascara_tierra = dem_data > -500
        
    matriz_final = np.where(mascara_tierra, matriz_rasterizada, -1)

    # Crear carpeta de salida si no existe
    os.makedirs(os.path.dirname(ruta_salida_tif), exist_ok=True)
    
    with rasterio.open(ruta_salida_tif, 'w', **dem_meta) as out:
        out.write(matriz_final, 1)

    print(f"¡ÉXITO! Archivo guardado en: {ruta_salida_tif}")

if __name__ == "__main__":
    procesar_fracturas()