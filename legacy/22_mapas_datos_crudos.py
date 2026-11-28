import os
import glob
import pandas as pd
import geopandas as gpd
import rasterio
from rasterio.features import rasterize, shapes
import shapely
import shapely.geometry as sg
from shapely.ops import unary_union
import matplotlib.pyplot as plt
import matplotlib.path as mpath
import matplotlib.patches as mpatches
import numpy as np
import contextily as cx
import warnings

# --- FIX PARA EL ERROR PROJ vs POSTGRESQL ---
if 'PROJ_LIB' in os.environ: del os.environ['PROJ_LIB']
if 'PROJ_DATA' in os.environ: del os.environ['PROJ_DATA']

# Forzar soporte de KML
import fiona
fiona.drvsupport.supported_drivers['KML'] = 'rw'
fiona.drvsupport.supported_drivers['kml'] = 'rw'
warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_crudos = os.path.join(base_dir, r"Datos\01_Crudos")
dir_salida = os.path.join(base_dir, r"Datos\03_Mapas_Crudos")
os.makedirs(dir_salida, exist_ok=True)

def aplicar_margen(ax, bounds, margin=0.08):
    """Aplica un margen para encuadrar uniformemente todos los mapas."""
    minx, miny, maxx, maxy = bounds
    x_margin = (maxx - minx) * margin
    y_margin = (maxy - miny) * margin
    ax.set_xlim(minx - x_margin, maxx + x_margin)
    ax.set_ylim(miny - y_margin, maxy + y_margin)

def formato_tesis(ax, bounds, titulo, es_web_mercator=False):
    """Añade cuadrícula, Rosa de los Vientos y aplica los márgenes."""
    ax.set_title(titulo, fontsize=16, fontweight='bold', pad=15)
    ax.grid(True, color='gray', linestyle='--', linewidth=0.5, alpha=0.6, zorder=0) 
    
    if es_web_mercator:
        ax.set_xlabel("Coordenadas Web Mercator (X)", fontsize=10)
        ax.set_ylabel("Coordenadas Web Mercator (Y)", fontsize=10)
    else:
        ax.set_xlabel("Coordenadas Este (X)", fontsize=10)
        ax.set_ylabel("Coordenadas Norte (Y)", fontsize=10)
    
    aplicar_margen(ax, bounds)
    
    ax.annotate('N', xy=(0.95, 0.95), xytext=(0.95, 0.86),
                arrowprops=dict(facecolor='black', width=4, headwidth=14),
                ha='center', va='center', fontsize=18, fontweight='bold',
                xycoords='axes fraction', textcoords='axes fraction', zorder=10)

def asegurar_crs(gdf, dem_crs):
    """Detecta inteligentemente el CRS original si viene vacío."""
    if gdf.crs is None:
        minx, miny, maxx, maxy = gdf.total_bounds
        if maxx < 180 and minx > -180:
            gdf.set_crs(epsg=4326, inplace=True) # Lat/Lon
        elif maxx > 1000000:
            gdf.set_crs(epsg=6372, inplace=True) # Lambert INEGI
        else:
            gdf.set_crs(epsg=32616, inplace=True) # UTM 16N
    return gdf.to_crs(dem_crs)

def clip_contour_to_polygon(contour_set, polygon_geom, ax):
    """Recorta los contornos de clima a la silueta de Yucatán"""
    if polygon_geom.geom_type == 'MultiPolygon':
        poly = max(polygon_geom.geoms, key=lambda a: a.area) 
    else:
        poly = polygon_geom
        
    path = mpath.Path(np.array(poly.exterior.coords))
    patch = mpatches.PathPatch(path, facecolor='none', edgecolor='black', linewidth=1)
    ax.add_patch(patch)
    
    if hasattr(contour_set, 'collections'):
        for col in contour_set.collections:
            col.set_clip_path(patch)
    else:
        contour_set.set_clip_path(patch)

def exportar_tif(gdf, columna, ruta_tif, dem_shape, dem_transform, mascara, meta_base, es_punto=False):
    """Genera TIFs rasterizados limpios para QGIS."""
    if gdf.empty: return
    
    if es_punto:
        geoms = [(geom, 1) for geom in gdf.geometry if not geom.is_empty]
    else:
        categorias = gdf[columna].dropna().unique()
        mapa_cat = {cat: i+1 for i, cat in enumerate(categorias)}
        gdf['id_raster'] = gdf[columna].map(mapa_cat)
        geoms = [(geom, val) for geom, val in zip(gdf.geometry, gdf['id_raster']) if not geom.is_empty]
        
    if not geoms: return
    
    raster = rasterize(shapes=geoms, out_shape=dem_shape, transform=dem_transform, fill=0, dtype='int16')
    raster = np.where(mascara, raster, -1)
    
    meta = meta_base.copy()
    meta.update(dtype=rasterio.int16, nodata=-1, count=1)
    with rasterio.open(ruta_tif, 'w', **meta) as out:
        out.write(raster, 1)

def generar_mapas():
    print(f"\n--- INICIANDO EXTRACCIÓN DE DATOS CRUDOS EN: {dir_salida} ---")

    # ---------------------------------------------------------
    # 0. MOLDE MAESTRO Y SILUETA MATEMÁTICA
    # ---------------------------------------------------------
    ruta_dem = os.path.join(dir_crudos, r"inegi_dem\31_Yucatán_r15m_v4.tif")
    with rasterio.open(ruta_dem) as src:
        dem_crs = src.crs
        dem_transform = src.transform
        dem_shape = src.shape
        dem_meta = src.meta.copy()
        dem_data = src.read(1)
        mascara = dem_data > -500
        dem_bounds = (src.bounds.left, src.bounds.bottom, src.bounds.right, src.bounds.top)
        
    print("0. Procesando polígono maestro del DEM...")
    poligonos = [sg.shape(geom) for geom, val in shapes(mascara.astype('uint8'), transform=dem_transform) if val == 1]
    yucatan_poly = unary_union(poligonos).simplify(0.002, preserve_topology=True).buffer(0)
    gdf_yucatan = gpd.GeoDataFrame({'geometry': [yucatan_poly]}, crs=dem_crs)

    # ---------------------------------------------------------
    # MAPA 1: DEM
    # ---------------------------------------------------------
    print("1. Procesando Modelo Digital de Elevación (DEM)...")
    fig, ax = plt.subplots(figsize=(12, 8))
    dem_limpio = np.where(mascara, dem_data, np.nan)
    im = ax.imshow(dem_limpio, cmap='terrain', extent=[dem_bounds[0], dem_bounds[2], dem_bounds[1], dem_bounds[3]])
    fig.colorbar(im, ax=ax, label="Elevación (msnm)", fraction=0.03)
    formato_tesis(ax, dem_bounds, "Dato Crudo: Modelo Digital de Elevación (DEM)")
    plt.savefig(os.path.join(dir_salida, "01_Crudo_DEM.png"), dpi=300, bbox_inches='tight', facecolor='white')
    plt.close()

    # ---------------------------------------------------------
    # MAPA 2: EDAFOLOGÍA (SUELO)
    # ---------------------------------------------------------
    print("2. Procesando Edafología...")
    ruta_suelo = glob.glob(os.path.join(dir_crudos, "**", "*edaf*.shp"), recursive=True)
    if ruta_suelo:
        gdf_s = gpd.read_file(ruta_suelo[0])
        gdf_s = asegurar_crs(gdf_s, dem_crs)
        gdf_s['geometry'] = gdf_s.geometry.make_valid().buffer(0)
        
        gdf_s_yuc = gpd.clip(gdf_s, gdf_yucatan)
        if not gdf_s_yuc.empty:
            col_s = 'GRUPO1' if 'GRUPO1' in gdf_s_yuc.columns else gdf_s_yuc.columns[0]
            fig, ax = plt.subplots(figsize=(14, 8))
            gdf_s_yuc.plot(column=col_s, ax=ax, cmap='tab20', zorder=2, legend=True, 
                           legend_kwds={'bbox_to_anchor': (1.02, 1), 'loc': 'upper left', 'title': "Tipos de Suelo"})
            gdf_yucatan.boundary.plot(ax=ax, color='black', linewidth=0.8, zorder=3)
            formato_tesis(ax, dem_bounds, "Dato Crudo: Edafología (Suelo)")
            plt.savefig(os.path.join(dir_salida, "02_Crudo_Edafologia.png"), dpi=300, bbox_inches='tight', facecolor='white')
            plt.close()
            exportar_tif(gdf_s_yuc, col_s, os.path.join(dir_salida, "02_Crudo_Edafologia.tif"), dem_shape, dem_transform, mascara, dem_meta)
            print("   -> OK: 02_Crudo_Edafologia.png y .tif")

    # ---------------------------------------------------------
    # MAPA 3: GEOLOGÍA (USANDO ATRIBUTO LITOLOGIA / CLAVE_SGM)
    # ---------------------------------------------------------
    print("3. Procesando Geología (KML)...")
    ruta_geo = os.path.join(dir_crudos, "geologia", "Geologia_SGM.kml")
    if os.path.exists(ruta_geo):
        try:
            gdf_g = gpd.read_file(ruta_geo, driver='KML')
            
            # 1. Convertir geometrías 3D a 2D para permitir intersecciones
            if hasattr(shapely, 'force_2d'):
                gdf_g['geometry'] = shapely.force_2d(gdf_g.geometry)
            else:
                gdf_g['geometry'] = gdf_g.geometry.apply(lambda geom: shapely.wkb.loads(shapely.wkb.dumps(geom, output_dimension=2)))
            
            gdf_g = asegurar_crs(gdf_g, dem_crs)
            gdf_g['geometry'] = gdf_g.geometry.make_valid().buffer(0)
            
            # 2. Recortar al estado de Yucatán
            gdf_g_yuc = gpd.clip(gdf_g, gdf_yucatan)
            
            if not gdf_g_yuc.empty:
                # Priorizar LITOLOGIA; usar CLAVE_SGM como respaldo si LITOLOGIA estuviera vacía
                if 'LITOLOGIA' in gdf_g_yuc.columns and gdf_g_yuc['LITOLOGIA'].dropna().any():
                    col_g = 'LITOLOGIA'
                elif 'CLAVE_SGM' in gdf_g_yuc.columns:
                    col_g = 'CLAVE_SGM'
                else:
                    col_g = gdf_g_yuc.columns[0]
                
                fig, ax = plt.subplots(figsize=(14, 8))
                gdf_g_yuc.plot(column=col_g, ax=ax, cmap='Set3', zorder=2, legend=True, 
                               legend_kwds={'bbox_to_anchor': (1.02, 1), 'loc': 'upper left', 'title': "Litología Geológica"})
                gdf_yucatan.boundary.plot(ax=ax, color='black', linewidth=0.8, zorder=3)
                
                formato_tesis(ax, dem_bounds, "Dato Crudo: Geología")
                plt.savefig(os.path.join(dir_salida, "03_Crudo_Geologia.png"), dpi=300, bbox_inches='tight', facecolor='white')
                plt.close()
                exportar_tif(gdf_g_yuc, col_g, os.path.join(dir_salida, "03_Crudo_Geologia.tif"), dem_shape, dem_transform, mascara, dem_meta)
                print("   -> OK: 03_Crudo_Geologia.png y .tif")
            else:
                print("   [!] La capa de geología quedó vacía tras el recorte.")
        except Exception as e:
            print(f"   [!] Error procesando KML: {e}")

    # ---------------------------------------------------------
    # MAPA 4: CENOTES (SOBRE SATÉLITE)
    # ---------------------------------------------------------
    print("4. Procesando Cenotes...")
    ruta_cenotes = glob.glob(os.path.join(dir_crudos, "**", "cenotes_yucatan.gpkg"), recursive=True)
    if ruta_cenotes:
        gdf_c = gpd.read_file(ruta_cenotes[0])
        gdf_c = asegurar_crs(gdf_c, dem_crs)
        gdf_c_yuc = gpd.clip(gdf_c, gdf_yucatan)
        
        # Transformación a Web Mercator para visualización de mapa base
        gdf_c_3857 = gdf_c_yuc.to_crs(epsg=3857)
        gdf_yucatan_3857 = gdf_yucatan.to_crs(epsg=3857)
        bounds_3857 = gdf_yucatan_3857.total_bounds
        
        fig, ax = plt.subplots(figsize=(12, 8))
        gdf_yucatan_3857.plot(ax=ax, color='none', edgecolor='black', linewidth=1, zorder=2)
        
        try:
            cx.add_basemap(ax, source=cx.providers.Esri.WorldImagery, zorder=1)
        except Exception as e:
            print(f"   [!] Falló conexión del Satélite: {e}")
            gdf_yucatan_3857.plot(ax=ax, color='#e0e0e0', zorder=1)
            
        gdf_c_3857.plot(ax=ax, color='cyan', markersize=35, edgecolor='black', linewidth=0.8, label='Cenotes Registrados', zorder=3)
        
        ax.legend(loc='lower left', fontsize=12, framealpha=0.9)
        formato_tesis(ax, bounds_3857, "Dato Crudo: Puntos Kársticos (Cenotes) sobre Satélite", es_web_mercator=True)
        plt.savefig(os.path.join(dir_salida, "04_Crudo_Cenotes.png"), dpi=300, bbox_inches='tight', facecolor='white')
        plt.close()
        
        exportar_tif(gdf_c_yuc, None, os.path.join(dir_salida, "04_Crudo_Cenotes.tif"), dem_shape, dem_transform, mascara, dem_meta, True)
        print("   -> OK: 04_Crudo_Cenotes.png y .tif")

    # ---------------------------------------------------------
    # MAPA 5: CLIMA (EXTRAPOLADO)
    # ---------------------------------------------------------
    print("5. Procesando Clima (Extrapolación y Recorte Nativo)...")
    ruta_parquets = glob.glob(os.path.join(base_dir, r"Datos\02_Procesados\clima_parquet\YUCATÁN", "*.parquet"))
    if ruta_parquets:
        df_clima = pd.read_parquet(ruta_parquets[0])
        gdf_clima = gpd.GeoDataFrame(df_clima, geometry=gpd.points_from_xy(df_clima['UTM_X'], df_clima['UTM_Y']))
        gdf_clima.set_crs(epsg=32616, inplace=True) 
        gdf_clima_yuc = gdf_clima.to_crs(dem_crs)

        fig, ax = plt.subplots(figsize=(12, 8))
        
        x = list(gdf_clima_yuc.geometry.x)
        y = list(gdf_clima_yuc.geometry.y)
        z = list(gdf_clima_yuc['PRECIP'])
        
        minx, miny, maxx, maxy = dem_bounds
        esquinas = [(minx, miny), (maxx, miny), (maxx, maxy), (minx, maxy)]
        for ex, ey in esquinas:
            distancias = [(px - ex)**2 + (py - ey)**2 for px, py in zip(x, y)]
            idx_cercano = distancias.index(min(distancias))
            x.append(ex)
            y.append(ey)
            z.append(z[idx_cercano])
        
        if len(set(z)) > 1:
            contour = ax.tricontourf(x, y, z, levels=30, cmap='Blues', alpha=0.9, zorder=2)
            fig.colorbar(contour, ax=ax, label="Precipitación (mm)", fraction=0.03)
            clip_contour_to_polygon(contour, yucatan_poly, ax)
        else:
            ax.scatter(x, y, c=z, cmap='Blues', zorder=2)
        
        formato_tesis(ax, dem_bounds, "Dato Crudo: Precipitación Extrapolada")
        plt.savefig(os.path.join(dir_salida, "05_Crudo_Clima_Interpolado.png"), dpi=300, bbox_inches='tight', facecolor='white')
        plt.close()
        exportar_tif(gdf_clima_yuc, None, os.path.join(dir_salida, "05_Crudo_Clima_Nodos.tif"), dem_shape, dem_transform, mascara, dem_meta, True)
        print("   -> OK: 05_Crudo_Clima_Interpolado.png y .tif")

    print(f"\n¡PROCESO FINALIZADO EXITOSAMENTE! Revisa la carpeta {dir_salida}.")

if __name__ == "__main__":
    generar_mapas()