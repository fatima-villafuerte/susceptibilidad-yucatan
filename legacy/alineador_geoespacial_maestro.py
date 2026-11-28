import os
import numpy as np
import geopandas as gpd
import pandas as pd
import rasterio
from rasterio.features import rasterize
from rasterio.warp import reproject, Resampling
from shapely.geometry import box
import matplotlib.pyplot as plt

print(f"Directorio de trabajo actual: {os.getcwd()}")

# ==========================================
# 1. CONFIGURACIÓN DE RUTAS (BÚSQUEDA DINÁMICA GLOBAL)
# ==========================================
rutas_dem = [os.path.join(root, f) for root, _, files in os.walk(".") 
             for f in files if f.lower().endswith('.tif') and 'inegi_dem' in root.lower()]
if not rutas_dem:
    raise FileNotFoundError("\n[!] ERROR: No se encontró el DEM (.tif) en la carpeta 'inegi_dem'.")
ruta_dem = rutas_dem[0]

rutas_cenotes = [os.path.join(root, f) for root, _, files in os.walk(".") 
                 for f in files if f.lower() == 'cenotes_puntos.geojson']
ruta_cenotes = rutas_cenotes[0] if rutas_cenotes else None

rutas_agua = [os.path.join(root, f) for root, _, files in os.walk(".") 
              for f in files if f.lower() == 'datos_limpios_yucatan.xlsx']
ruta_agua = rutas_agua[0] if rutas_agua else None

rutas_uso_suelo = [os.path.join(root, f) for root, _, files in os.walk(".") 
                   for f in files if f.lower().endswith('.shp') and 'uso de suelo' in root.lower() and 'for_1m' in f.lower()]
ruta_uso_suelo = rutas_uso_suelo[0] if rutas_uso_suelo else None

rutas_fracturas = [os.path.join(root, f) for root, _, files in os.walk(".") 
                   for f in files if f.lower().endswith('lg.shp') and 'fracturas' in root.lower()]

rutas_precip = [os.path.join(root, f) for root, _, files in os.walk(".") 
                for f in files if f.lower().endswith('.tif') and 'clima_anual' in root.lower()]
ruta_precip = rutas_precip[0] if rutas_precip else None

print(f" -> DEM detectado: {ruta_dem}")
if ruta_cenotes: print(f" -> Cenotes detectados: {ruta_cenotes}")
if ruta_agua: print(f" -> Calidad de agua detectada: {ruta_agua}")
if ruta_uso_suelo: print(f" -> Uso de suelo detectado: {ruta_uso_suelo}")
if ruta_precip: print(f" -> Capa de clima detectada: {ruta_precip}")
print(f" -> Fracturas detectadas: {len(rutas_fracturas)} archivos")

# ==========================================
# 2. FUNCIONES DE ALINEACIÓN Y RECORTE
# ==========================================
def cargar_y_reproyectar(ruta_vector, meta_dem, gdf_bbox):
    """Carga un vector, repara CRS, reproyecta y RECORTA al DEM."""
    gdf = gpd.read_file(ruta_vector)
    
    # 1. Parche de seguridad para CRS faltante
    if gdf.crs is None:
        minx, miny, maxx, maxy = gdf.total_bounds
        if -180 <= minx <= 180 and -90 <= miny <= 90:
            gdf.set_crs(epsg=4326, inplace=True)
        else:
            gdf.set_crs(epsg=6372, inplace=True)
            
    # 2. Reproyectar al CRS del DEM
    if gdf.crs != meta_dem['crs']:
        gdf = gdf.to_crs(meta_dem['crs'])
        
    # 3. RECORTAR ESPACIALMENTE AL LÍMITE DEL DEM (Evita polígonos gigantes)
    gdf = gpd.clip(gdf, gdf_bbox)
    
    return gdf

def alinear_raster_al_dem(ruta_raster_entrada, meta_dem, mascara_dem):
    """Reproyecta un TIF de precipitación y lo recorta al DEM"""
    with rasterio.open(ruta_raster_entrada) as src:
        destino = np.zeros((meta_dem['height'], meta_dem['width']), dtype=np.float32)
        reproject(
            source=rasterio.band(src, 1),
            destination=destino,
            src_transform=src.transform,
            src_crs=src.crs,
            dst_transform=meta_dem['transform'],
            dst_crs=meta_dem['crs'],
            resampling=Resampling.bilinear
        )
    destino[destino <= 0] = np.nan
    # Enmascarar con la forma de Yucatán
    destino = np.where(np.isnan(mascara_dem), np.nan, destino)
    return destino

# ==========================================
# 3. EJECUCIÓN PRINCIPAL Y GRAFICADO
# ==========================================
def generar_panel_verificacion():
    # 1. Cargar DEM y extraer su caja delimitadora (Bounding Box)
    with rasterio.open(ruta_dem) as src_dem:
        dem_array = src_dem.read(1).astype('float32')
        dem_array[dem_array < -10] = np.nan
        dem_extent = [src_dem.bounds.left, src_dem.bounds.right, src_dem.bounds.bottom, src_dem.bounds.top]
        meta_dem = src_dem.meta.copy()
        
        # Crear la geometría del Bounding Box para los recortes
        geom_bbox = box(*src_dem.bounds)
        gdf_bbox = gpd.GeoDataFrame({'geometry': [geom_bbox]}, crs=meta_dem['crs'])

    # 2. Cargar, reproyectar y RECORTAR vectores
    print(" -> Curando, reproyectando y recortando vectores...")
    gdf_cenotes = cargar_y_reproyectar(ruta_cenotes, meta_dem, gdf_bbox)
    gdf_uso = cargar_y_reproyectar(ruta_uso_suelo, meta_dem, gdf_bbox)
    
    frac_gdfs = [cargar_y_reproyectar(r, meta_dem, gdf_bbox) for r in rutas_fracturas]
    gdf_fracturas = pd.concat(frac_gdfs, ignore_index=True) if frac_gdfs else gpd.GeoDataFrame()

    # 3. Preparar Precipitación
    print(" -> Remuestreando precipitación...")
    matriz_precip = alinear_raster_al_dem(ruta_precip, meta_dem, dem_array)

    # 4. Graficar
    print(" -> Generando imagen superpuesta...")
    fig, axs = plt.subplots(2, 2, figsize=(16, 12))
    fig.suptitle('Verificación de Alineación: Capas Recortadas sobre DEM', fontsize=18, fontweight='bold')

    # Uso de Suelo
    axs[0, 0].imshow(dem_array, extent=dem_extent, cmap='Greys_r', alpha=0.5)
    if not gdf_uso.empty:
        gdf_uso.plot(ax=axs[0, 0], facecolor='green', edgecolor='black', alpha=0.4, linewidth=0.2)
    axs[0, 0].set_title('Uso de Suelo (Recortado)')

    # Cenotes
    axs[0, 1].imshow(dem_array, extent=dem_extent, cmap='terrain', alpha=0.8)
    if not gdf_cenotes.empty:
        gdf_cenotes.plot(ax=axs[0, 1], color='red', markersize=5)
    axs[0, 1].set_title('Cenotes')

    # Fracturas
    axs[1, 0].imshow(dem_array, extent=dem_extent, cmap='terrain', alpha=0.8)
    if not gdf_fracturas.empty:
        gdf_fracturas.plot(ax=axs[1, 0], color='purple', linewidth=1.5)
    axs[1, 0].set_title('Fracturas Geológicas')

    # Precipitación
    im = axs[1, 1].imshow(matriz_precip, extent=dem_extent, cmap='Blues')
    plt.colorbar(im, ax=axs[1, 1], fraction=0.046, pad=0.04)
    axs[1, 1].set_title('Precipitación Remuestreada')

    for ax in axs.flat:
        ax.set_xlim(dem_extent[0], dem_extent[1])
        ax.set_ylim(dem_extent[2], dem_extent[3])
        ax.axis('off')

    plt.tight_layout()
    plt.savefig("verificacion_superpuesta_corregida.jpg", dpi=300)
    print("¡ÉXITO! Imagen guardada. Las capas ahora están estrictamente ancladas a Yucatán.")

if __name__ == "__main__":
    import warnings
    warnings.filterwarnings("ignore") 
    generar_panel_verificacion()