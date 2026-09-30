import os
import geopandas as gpd
import rasterio

# Rutas
directorio_crudos = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima\Datos\01_Crudos"
ruta_geojson = os.path.join(directorio_crudos, "export.geojson")
ruta_dem = os.path.join(directorio_crudos, r"inegi_dem\31_Yucatán_r15m_v4.tif")
ruta_salida_gpkg = os.path.join(directorio_crudos, "cenotes_yucatan.gpkg")

def preparar_cenotes():
    if not os.path.exists(ruta_geojson):
        print(f"Error: No se encontró el archivo {ruta_geojson}. Descárgalo de Overpass Turbo primero.")
        return

    print("1. Leyendo el archivo GeoJSON descargado...")
    gdf = gpd.read_file(ruta_geojson)
    
    # Extraer puntos (si hay polígonos, tomamos el centroide)
    gdf['geometry'] = gdf['geometry'].centroid

    print("2. Leyendo el sistema de coordenadas de tu DEM...")
    with rasterio.open(ruta_dem) as src:
        crs_dem = src.crs
        print(f"   -> El DEM usa: {crs_dem}")

    print("3. Alineando los cenotes a las coordenadas del DEM...")
    gdf = gdf.to_crs(crs_dem)

    print("4. Guardando el archivo final GeoPackage...")
    gdf.to_file(ruta_salida_gpkg, driver="GPKG")
    print(f"¡Listo! Se guardaron {len(gdf)} cenotes en: {ruta_salida_gpkg}")

if __name__ == "__main__":
    preparar_cenotes()