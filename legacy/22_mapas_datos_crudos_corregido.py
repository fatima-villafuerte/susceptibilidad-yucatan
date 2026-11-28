import os
import glob
import pandas as pd
import geopandas as gpd
import rasterio
from rasterio.features import rasterize
from shapely.geometry import box
import matplotlib.pyplot as plt
import numpy as np
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_crudos = os.path.join(base_dir, r"Datos\01_Crudos")
dir_salida = os.path.join(base_dir, r"Datos\03_Mapas_Crudos")

os.makedirs(dir_salida, exist_ok=True)

def buscar_archivo(patron):
    resultados = glob.glob(os.path.join(dir_crudos, "**", patron), recursive=True)
    return resultados[0] if resultados else None

def asegurar_crs(gdf):
    """Asigna CRS inteligentemente si el Shapefile o Parquet no lo tiene."""
    if gdf.crs is None:
        bounds = gdf.total_bounds
        # Si las coordenadas están en grados (-180 a 180)
        if bounds[0] >= -180 and bounds[2] <= 180 and bounds[1] >= -90 and bounds[3] <= 90:
            gdf.set_crs(epsg=4326, inplace=True)
        else:
            gdf.set_crs(epsg=6372, inplace=True) # Lambert INEGI
    return gdf

def exportar_raster_crudo(gdf, columna, ruta_tif, dem_shape, dem_transform, mascara, meta_base, es_punto=False):
    """Rasteriza vectores y los guarda como TIF alineados al DEM"""
    if gdf.empty:
        return

    if es_punto:
        shapes = [(geom, 1) for geom in gdf.geometry]
    else:
        categorias = gdf[columna].unique()
        mapa_cat = {cat: i+1 for i, cat in enumerate(categorias)}
        gdf['raster_id'] = gdf[columna].map(mapa_cat)
        shapes = ((geom, val) for geom, val in zip(gdf.geometry, gdf['raster_id']))

    matriz_raster = rasterize(
        shapes=shapes,
        out_shape=dem_shape,
        transform=dem_transform,
        fill=0,
        dtype='int16'
    )
    
    matriz_raster = np.where(mascara, matriz_raster, -1)
    
    meta = meta_base.copy()
    meta.update(dtype=rasterio.int16, nodata=-1, count=1)
    with rasterio.open(ruta_tif, 'w', **meta) as out:
        out.write(matriz_raster, 1)

def generar_mapas():
    print(f"Generando mapas crudos (PNG) y Rasters (TIF) en: {dir_salida}\n")

    # 1. CARGAR DEM COMO MOLDE MAESTRO
    ruta_dem = os.path.join(dir_crudos, r"inegi_dem\31_Yucatán_r15m_v4.tif")
    with rasterio.open(ruta_dem) as src:
        dem_crs = src.crs
        dem_transform = src.transform
        dem_shape = src.shape
        dem_meta = src.meta.copy()
        mascara = src.read(1) > -500
        geom_bbox = box(*src.bounds)
        gdf_bbox = gpd.GeoDataFrame({'geometry': [geom_bbox]}, crs=dem_crs)

    fondo_plot = np.where(mascara, 1, np.nan) # Para usar de fondo gris en los plots

    # 2. EDAFOLOGÍA (SUELO)
    print("-> Procesando Edafología...")
    ruta_suelo = buscar_archivo("*edaf*.shp")
    if ruta_suelo:
        gdf_s = gpd.read_file(ruta_suelo)
        gdf_s = asegurar_crs(gdf_s).to_crs(dem_crs)
        gdf_s_yuc = gpd.clip(gdf_s, gdf_bbox)
        col_s = 'GRUPO1' if 'GRUPO1' in gdf_s_yuc.columns else gdf_s_yuc.columns[0]
        
        exportar_raster_crudo(gdf_s_yuc, col_s, os.path.join(dir_salida, "01_Crudo_Suelo.tif"), dem_shape, dem_transform, mascara, dem_meta)
        
        fig, ax = plt.subplots(figsize=(10, 8))
        ax.imshow(fondo_plot, cmap='Greys', extent=[src.bounds.left, src.bounds.right, src.bounds.bottom, src.bounds.top], alpha=0.3)
        gdf_s_yuc.plot(column=col_s, ax=ax, cmap='Set3', edgecolor='black', linewidth=0.2, legend=True, legend_kwds={'bbox_to_anchor': (1, 0.5)})
        ax.set_title("Insumo Crudo: Polígonos de Suelo", fontsize=14, fontweight='bold')
        ax.axis('off')
        plt.savefig(os.path.join(dir_salida, "01_Crudo_Suelo.png"), dpi=300, bbox_inches='tight')
        plt.close()

    # 3. GEOLOGÍA
    print("-> Procesando Geología...")
    ruta_geo = buscar_archivo("*geol*.shp")
    if ruta_geo:
        gdf_g = gpd.read_file(ruta_geo)
        gdf_g = asegurar_crs(gdf_g).to_crs(dem_crs)
        gdf_g_yuc = gpd.clip(gdf_g, gdf_bbox)
        col_g = 'TIPO' if 'TIPO' in gdf_g_yuc.columns else gdf_g_yuc.columns[0]
        
        exportar_raster_crudo(gdf_g_yuc, col_g, os.path.join(dir_salida, "02_Crudo_Geologia.tif"), dem_shape, dem_transform, mascara, dem_meta)
        
        fig, ax = plt.subplots(figsize=(10, 8))
        ax.imshow(fondo_plot, cmap='Greys', extent=[src.bounds.left, src.bounds.right, src.bounds.bottom, src.bounds.top], alpha=0.3)
        gdf_g_yuc.plot(column=col_g, ax=ax, cmap='tab20', edgecolor='black', linewidth=0.2, legend=True, legend_kwds={'bbox_to_anchor': (1, 0.5)})
        ax.set_title("Insumo Crudo: Polígonos de Geología", fontsize=14, fontweight='bold')
        ax.axis('off')
        plt.savefig(os.path.join(dir_salida, "02_Crudo_Geologia.png"), dpi=300, bbox_inches='tight')
        plt.close()

    # 4. CENOTES Y POZOS (PUNTOS)
    print("-> Procesando Cenotes y Pozos...")
    ruta_cenotes = buscar_archivo("*cenote*.shp")
    ruta_pozos = buscar_archivo("*pozo*.shp")
    
    fig, ax = plt.subplots(figsize=(10, 8))
    ax.imshow(fondo_plot, cmap='Greys', extent=[src.bounds.left, src.bounds.right, src.bounds.bottom, src.bounds.top], alpha=0.5)

    if ruta_cenotes:
        gdf_c = asegurar_crs(gpd.read_file(ruta_cenotes)).to_crs(dem_crs)
        gdf_c_yuc = gpd.clip(gdf_c, gdf_bbox)
        exportar_raster_crudo(gdf_c_yuc, None, os.path.join(dir_salida, "03_Crudo_Cenotes.tif"), dem_shape, dem_transform, mascara, dem_meta, True)
        gdf_c_yuc.plot(ax=ax, color='blue', markersize=15, label='Cenotes')

    if ruta_pozos:
        gdf_p = asegurar_crs(gpd.read_file(ruta_pozos)).to_crs(dem_crs)
        gdf_p_yuc = gpd.clip(gdf_p, gdf_bbox)
        exportar_raster_crudo(gdf_p_yuc, None, os.path.join(dir_salida, "04_Crudo_Pozos.tif"), dem_shape, dem_transform, mascara, dem_meta, True)
        gdf_p_yuc.plot(ax=ax, color='red', markersize=15, marker='^', label='Pozos')

    ax.set_title("Insumo Crudo: Ubicación de Cenotes y Pozos", fontsize=14, fontweight='bold')
    ax.legend()
    ax.axis('off')
    plt.savefig(os.path.join(dir_salida, "03_Crudo_Puntos_Hidro.png"), dpi=300, bbox_inches='tight')
    plt.close()

    # 5. CLIMA (1 SOLO PARQUET)
    print("-> Procesando Clima (Nodos Parquet)...")
    ruta_parquets = os.path.join(base_dir, r"Datos\02_Procesados\clima_parquet\YUCATÁN")
    archivos_clima = glob.glob(os.path.join(ruta_parquets, "*.parquet"))
    
    if archivos_clima:
        df_clima = pd.read_parquet(archivos_clima[0])
        col_lat = next(c for c in df_clima.columns if any(k in c.lower() for k in ['y', 'lat']))
        col_lon = next(c for c in df_clima.columns if any(k in c.lower() for k in ['x', 'lon']))
        
        # Convertir Pandas DataFrame a GeoDataFrame para reproyectar espacialmente
        gdf_clima = gpd.GeoDataFrame(df_clima, geometry=gpd.points_from_xy(df_clima[col_lon], df_clima[col_lat]))
        gdf_clima = asegurar_crs(gdf_clima).to_crs(dem_crs)
        gdf_clima_yuc = gpd.clip(gdf_clima, gdf_bbox)

        exportar_raster_crudo(gdf_clima_yuc, None, os.path.join(dir_salida, "05_Crudo_Clima_Puntos.tif"), dem_shape, dem_transform, mascara, dem_meta, True)

        fig, ax = plt.subplots(figsize=(10, 8))
        ax.imshow(fondo_plot, cmap='Greys', extent=[src.bounds.left, src.bounds.right, src.bounds.bottom, src.bounds.top], alpha=0.5)
        gdf_clima_yuc.plot(ax=ax, color='cyan', markersize=10, edgecolor='black', label='Nodos de precipitación')
        ax.set_title("Insumo Crudo: Nodos Climáticos (1 Archivo Parquet)", fontsize=14, fontweight='bold')
        ax.legend()
        ax.axis('off')
        plt.savefig(os.path.join(dir_salida, "04_Crudo_Clima.png"), dpi=300, bbox_inches='tight')
        plt.close()

    print("\n¡Listo! TIFs y PNGs generados correctamente en: Datos/03_Mapas_Crudos.")

if __name__ == "__main__":
    generar_mapas()