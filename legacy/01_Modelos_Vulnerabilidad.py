import os
import glob
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from rasterio.features import rasterize
from scipy.ndimage import distance_transform_edt, gaussian_filter
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
import matplotlib.patches as mpatches
import pygad
import warnings
import gc

warnings.filterwarnings("ignore")

# ==========================================
# 1. RUTAS DE DIRECTORIOS Y ARCHIVOS
# ==========================================
base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_crudos = os.path.join(base_dir, r"Datos\01_Crudos")
dir_procesados = os.path.join(base_dir, r"Datos\03_Mapas_Crudos") 
ruta_excel = os.path.join(base_dir, "Datos_Limpios_Yucatan.xlsx")
ruta_salida = os.path.join(base_dir, "Resultados_Modelos_Fijos")
os.makedirs(ruta_salida, exist_ok=True)

# Colores del Semáforo
hex_colors = ['#00B050', '#FFFF00', '#FF9900', '#FF0000']
colormap_tiff = {0: (0, 176, 80, 255), 1: (255, 255, 0, 255), 2: (255, 153, 0, 255), 3: (255, 0, 0, 255)}
TITULO_OFICIAL = "Modelado de Susceptibilidad de Acuíferos Kársticos en Yucatán"

# ==========================================
# FUNCIONES ESPACIALES Y MATEMÁTICAS
# ==========================================
def norm_minmax_ml(arr, v_min=None, v_max=None):
    arr_valid = arr[(~np.isnan(arr)) & (arr > -999)] 
    if len(arr_valid) == 0: return np.zeros_like(arr)
    
    if v_min is None or v_max is None:
        v_min, v_max = np.nanmin(arr_valid), np.nanmax(arr_valid)
            
    if v_max <= v_min: 
        arr_norm = np.full_like(arr, 0.5) 
    else:
        arr_norm = np.clip((arr - v_min) / (v_max - v_min), 0.0, 1.0)
        
    arr_norm[(np.isnan(arr)) | (arr <= -999)] = 0.0
    return arr_norm

def calc_distancia(arr_1d, mascara, meta_dem):
    temp_m = np.nan_to_num(arr_1d, nan=0.0)
    if np.max(temp_m) > 0:
        mat_2d = np.zeros((meta_dem['height'], meta_dem['width']), dtype=np.float32)
        mat_2d[mascara] = temp_m
        
        bg = np.ones_like(mat_2d)
        bg[mat_2d > 0] = 0 
        
        dist_2d = distance_transform_edt(bg)
        dist_m = dist_2d[mascara]
        if np.max(dist_m) > 0:
            max_dist = np.percentile(dist_m, 95)
            norm_dist = np.clip(dist_m / (max_dist + 1e-9), 0.0, 1.0)
            return 1.0 - norm_dist 
    return np.zeros(np.sum(mascara), dtype=np.float32)

def reparar_crs_inegi(gdf):
    if gdf.crs is None:
        minx, miny, maxx, maxy = gdf.total_bounds
        if -180 <= minx <= 180 and -90 <= miny <= 90:
            gdf.set_crs(epsg=4326, inplace=True)
        else:
            gdf.set_crs(epsg=6372, inplace=True) 
    return gdf

def generar_raster_desde_vector(tipo, meta_dem, mascara):
    print(f"   [!] Vectorizando '{tipo}' ...")
    shapes = []
    is_geo = meta_dem['crs'].is_geographic
    safe_buffer = 0.0003 if is_geo else 30.0 
    
    if tipo == 'fracturas':
        rutas = [os.path.join(root, f) for root, _, files in os.walk(dir_crudos) 
                 for f in files if f.lower().endswith('.shp') and ('lg' in f.lower() or 'fractur' in f.lower())]
        for r in rutas:
            try:
                gdf = gpd.read_file(r)
                if not gdf.empty:
                    gdf = reparar_crs_inegi(gdf)
                    if gdf.crs != meta_dem['crs']: gdf = gdf.to_crs(meta_dem['crs'])
                    shapes.extend([(geom.buffer(safe_buffer), 1.0) for geom in gdf.geometry if geom is not None and not geom.is_empty])
            except: pass

    elif tipo == 'uso_suelo':
        rutas = [os.path.join(root, f) for root, _, files in os.walk(dir_crudos) 
                 for f in files if f.lower().endswith('.shp') and 'for_1m' in f.lower()]
        if rutas:
            try:
                gdf = gpd.read_file(rutas[0])
                if not gdf.empty:
                    gdf = reparar_crs_inegi(gdf)
                    if gdf.crs != meta_dem['crs']: gdf = gdf.to_crs(meta_dem['crs'])
                    if 'CLASE_FOR' in gdf.columns:
                        def map_risk(x):
                            v = str(x).upper()
                            if 'LOCALIDAD' in v: return 1.0
                            if 'COMERCIAL' in v: return 0.6
                            if 'DOMESTICO' in v: return 0.4
                            if 'NO APTAS' in v: return 0.2
                            if 'AGUA' in v: return 0.1
                            return 0.1 
                        gdf['risk'] = gdf['CLASE_FOR'].apply(map_risk)
                    else:
                        gdf['risk'] = 0.5
                    shapes.extend([(geom, val) for geom, val in zip(gdf.geometry, gdf['risk']) if geom is not None and not geom.is_empty])
            except: pass

    arr = np.zeros((meta_dem['height'], meta_dem['width']), dtype=np.float32)
    if shapes:
        arr = rasterize(shapes, out_shape=(meta_dem['height'], meta_dem['width']), transform=meta_dem['transform'], fill=0, all_touched=True, dtype='float32')
    return arr[mascara]

def leer_tif(ruta, mascara):
    if ruta and os.path.exists(ruta):
        with rasterio.open(ruta) as src:
            arr = src.read(1).astype(np.float32)
            data_m = arr[mascara]
            return data_m
    return np.zeros(np.sum(mascara), dtype=np.float32)

def guardar_mapa_categorias(matriz_cat, mascara, ruta_tif, ruta_png, sub_titulo, meta):
    """Guarda el mapa con el semáforo de 4 colores."""
    meta.update(dtype=rasterio.int16, count=1, nodata=-1)
    with rasterio.open(ruta_tif, 'w', **meta) as out:
        out.write(matriz_cat, 1)
        out.write_colormap(1, colormap_tiff)

    factor_submuestra = max(1, int(max(matriz_cat.shape) / 2000))
    matriz_sub = matriz_cat[::factor_submuestra, ::factor_submuestra]
    mascara_sub = mascara[::factor_submuestra, ::factor_submuestra]

    fig, ax = plt.subplots(figsize=(10, 8))
    cmap = ListedColormap(hex_colors)
    cmap.set_bad(color='white') 
    
    plot_data = np.ma.masked_where(~mascara_sub, matriz_sub)
    ax.imshow(plot_data, cmap=cmap, vmin=0, vmax=3)
    ax.set_title(f"{TITULO_OFICIAL}\n\n{sub_titulo}", fontsize=12, fontweight='bold', loc='center')
    ax.axis('off')
    
    etiquetas = ['Baja', 'Media', 'Alta', 'Muy Alta (Extrema)']
    parches = [mpatches.Patch(color=hex_colors[i], label=etiquetas[i]) for i in range(4)]
    ax.legend(handles=parches, loc='lower right', framealpha=0.9, fontsize=10)
    
    plt.savefig(ruta_png, dpi=150, facecolor='white')
    plt.clf()
    plt.close(fig)
    gc.collect()

# ==========================================
# PROCESO PRINCIPAL
# ==========================================
def procesar_modelos():
    print("1. Cargando capas base y máscaras...")
    rutas_dem = glob.glob(os.path.join(dir_crudos, "**", "31_Yucatán_r15m_v4.tif"), recursive=True)
    with rasterio.open(rutas_dem[0]) as src:
        dem = src.read(1).astype(np.float32)
        meta = src.meta.copy()
        mascara = dem > -500 
    
    print("2. Leyendo Insumos Cartográficos y Calculando Influencia Espacial...")

    f_dem_m = 1.0 - norm_minmax_ml(dem[mascara]) 
    
    rutas_cenotes = glob.glob(os.path.join(dir_procesados, "*Cenotes.tif"))
    f_cen_m = calc_distancia(leer_tif(rutas_cenotes[0] if rutas_cenotes else None, mascara), mascara, meta)
    
    f_frac_m = calc_distancia(generar_raster_desde_vector('fracturas', meta, mascara), mascara, meta)
    
    rutas_suelo = glob.glob(os.path.join(dir_procesados, "*Suelo.tif")) + glob.glob(os.path.join(dir_procesados, "*Edafologia.tif"))
    f_suelo_m = norm_minmax_ml(leer_tif(rutas_suelo[0] if rutas_suelo else None, mascara))

    data_uso = generar_raster_desde_vector('uso_suelo', meta, mascara)
    
    # Suavizado conservador para el uso de suelo
    print("   [!] Aplicando Suavizado Físico al Uso de Suelo (Difusión de contaminantes)...")
    mat_antro_2d = np.zeros(dem.shape, dtype=np.float32)
    mat_antro_2d[mascara] = data_uso
    mat_antro_2d = gaussian_filter(mat_antro_2d, sigma=3) 
    f_antro_m = norm_minmax_ml(mat_antro_2d[mascara])
    
    archivos_clima = sorted(glob.glob(os.path.join(dir_crudos, "clima_anual", "precip_mediana_*.tif")))
    p_mins, p_maxs = [], []
    for r_clim in archivos_clima:
        d_clim = leer_tif(r_clim, mascara)
        v_clim = d_clim[(~np.isnan(d_clim)) & (d_clim > -999)]
        if len(v_clim) > 0:
            p_mins.append(np.nanpercentile(v_clim, 2))
            p_maxs.append(np.nanpercentile(v_clim, 98))
            
    precip_min_global = min(p_mins) if p_mins else 0
    precip_max_global = max(p_maxs) if p_maxs else 1
    if precip_max_global <= precip_min_global: precip_max_global = precip_min_global + 1

    ruta_clima_base = next((r for r in archivos_clima if "2020" in r), archivos_clima[0] if archivos_clima else None)
    data_clima_base = leer_tif(ruta_clima_base, mascara)
    f_precip_m = norm_minmax_ml(data_clima_base, v_min=precip_min_global, v_max=precip_max_global)

    def reconstruir_2d(capa_1d):
        mat = np.zeros(dem.shape, dtype=np.float32)
        mat[mascara] = capa_1d
        return mat

    mat_dem, mat_cen, mat_frac = reconstruir_2d(f_dem_m), reconstruir_2d(f_cen_m), reconstruir_2d(f_frac_m)
    mat_suelo, mat_antro, mat_precip = reconstruir_2d(f_suelo_m), reconstruir_2d(f_antro_m), reconstruir_2d(f_precip_m)

    # ---------------------------------------------------------
    # INTEGRACIÓN DE NITRATOS Y ALGORITMO GENÉTICO
    # ---------------------------------------------------------
    print("\n3. Vinculando Pozos de Calidad de Agua (Nitratos)...")
    df_sitios = pd.read_excel(ruta_excel, sheet_name='SITIOS')
    df_res = pd.read_excel(ruta_excel, sheet_name='RESULTADOS')
    
    df_res['N_NO3'] = pd.to_numeric(df_res['N_NO3'], errors='coerce')
    df_merge = pd.merge(df_res[['CLAVE SITIO', 'N_NO3']], df_sitios[['CLAVE SITIO', 'LATITUD', 'LONGITUD']], on='CLAVE SITIO')
    df_merge = df_merge.dropna(subset=['N_NO3', 'LATITUD', 'LONGITUD'])
    df_promedio = df_merge.groupby('CLAVE SITIO').agg({'N_NO3': 'mean', 'LATITUD': 'first', 'LONGITUD': 'first'}).reset_index()
    
    gdf_pozos = gpd.GeoDataFrame(df_promedio, geometry=gpd.points_from_xy(df_promedio.LONGITUD, df_promedio.LATITUD), crs=4326)
    gdf_pozos = gdf_pozos.to_crs(meta['crs'])

    pozos_data = []
    for idx, row in gdf_pozos.iterrows():
        r, c = rasterio.transform.rowcol(meta['transform'], row.geometry.x, row.geometry.y)
        if 0 <= r < meta['height'] and 0 <= c < meta['width'] and mascara[r, c]: 
            pozos_data.append([mat_dem[r, c], mat_cen[r, c], mat_frac[r, c], mat_suelo[r, c], mat_antro[r, c], mat_precip[r, c], row['N_NO3']])
                
    pozos_data = np.array(pozos_data)
    X_wells, Y_wells = pozos_data[:, :6], pozos_data[:, 6]
    Y_wells_norm = (Y_wells - np.min(Y_wells)) / (np.max(Y_wells) - np.min(Y_wells) + 1e-9)

    print("4. Optimizando Ponderaciones para predecir Contaminación (Con Límites Biológicos)...")

    def fitness_base(ga_instance, solution, solution_idx):
        w = np.array(solution)
        w_norm = w / np.sum(w)
        if np.any(w_norm > 0.24) or np.any(w_norm < 0.10): return -9999.0 
        
        risk_wells = np.dot(X_wells, w_norm)
        corr = np.corrcoef(risk_wells, Y_wells_norm)[0, 1]
        if np.isnan(corr): return -9999.0
        return float(corr)

    ga = pygad.GA(num_generations=40, num_parents_mating=5, fitness_func=fitness_base, sol_per_pop=40, num_genes=6, gene_space={'low': 0.10, 'high': 0.24}, suppress_warnings=True)
    ga.run()
    pesos_optimos = ga.best_solution()[0] / np.sum(ga.best_solution()[0])

    print(f"\n>>> PESOS OPTIMIZADOS <<<")
    print(f"DEM:{pesos_optimos[0]:.2f}, Cenotes:{pesos_optimos[1]:.2f}, Fracturas:{pesos_optimos[2]:.2f}")
    print(f"Suelo:{pesos_optimos[3]:.2f}, Uso Antro:{pesos_optimos[4]:.2f}, Precipitación:{pesos_optimos[5]:.2f}")

    # --- NUEVA SECCIÓN DE EVALUACIÓN ---
    risk_final_wells = np.dot(X_wells, pesos_optimos)
    correlacion_final = np.corrcoef(risk_final_wells, Y_wells_norm)[0, 1]
    mse_final = np.mean((risk_final_wells - Y_wells_norm)**2)
    print(f"\n>>> EVALUACIÓN DEL MODELO <<<")
    print(f"Correlación (Pearson): {correlacion_final:.4f} (1.0 es perfecto)")
    print(f"Error Cuadrático Medio (MSE): {mse_final:.4f} (0.0 es perfecto)")
    # -----------------------------------

    for ruta_lluvia in archivos_clima:
        try: year = int(os.path.basename(ruta_lluvia).split('_')[-1].split('.')[0])
        except ValueError: year = "Base"
            
        print(f"\n[{year}] Generando mapa dinámico de riesgo categorizado...")
        data_year = leer_tif(ruta_lluvia, mascara)
        f_precip_year = norm_minmax_ml(data_year, v_min=precip_min_global, v_max=precip_max_global)
        
        indice_1d = (f_dem_m * pesos_optimos[0] + f_cen_m * pesos_optimos[1] + f_frac_m * pesos_optimos[2] + f_suelo_m * pesos_optimos[3] + f_antro_m * pesos_optimos[4] + f_precip_year * pesos_optimos[5])
        
        q1, q2, q3 = np.percentile(indice_1d, [25, 50, 75])
        
        cat_1d = np.zeros_like(indice_1d, dtype=np.int16)
        cat_1d[(indice_1d > q1) & (indice_1d <= q2)] = 1
        cat_1d[(indice_1d > q2) & (indice_1d <= q3)] = 2
        cat_1d[indice_1d > q3] = 3

        # --- NUEVA SECCIÓN DE ANÁLISIS DE SUPERFICIE ---
        total_pixels = len(cat_1d)
        pct_baja = (np.sum(cat_1d == 0) / total_pixels) * 100
        pct_media = (np.sum(cat_1d == 1) / total_pixels) * 100
        pct_alta = (np.sum(cat_1d == 2) / total_pixels) * 100
        pct_extrema = (np.sum(cat_1d == 3) / total_pixels) * 100
        print(f"Distribución: Baja {pct_baja:.1f}% | Media {pct_media:.1f}% | Alta {pct_alta:.1f}% | Extrema {pct_extrema:.1f}%")
        # -----------------------------------------------

        cat_final = np.full_like(dem, -1, dtype=np.int16)
        cat_final[mascara] = cat_1d 
        
        guardar_mapa_categorias(cat_final, mascara, os.path.join(ruta_salida, f"Mapa_{year}.tif"), os.path.join(ruta_salida, f"Mapa_{year}.png"), f"Año {year} - Susceptibilidad", meta.copy())

    print("\n¡Proceso finalizado! Mapas categorizados generados con éxito.")

if __name__ == "__main__":
    procesar_modelos()