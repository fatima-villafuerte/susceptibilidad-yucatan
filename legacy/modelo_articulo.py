import os
import glob
import time
import numpy as np
import pandas as pd
import rasterio
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
import matplotlib.patches as mpatches
import pygad
from scipy.stats import spearmanr
import warnings

warnings.filterwarnings("ignore")

# Rutas de directorios
base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\03_Mapas_Crudos") 
dir_clima_anual = os.path.join(base_dir, r"Datos\01_Crudos\clima_anual")
ruta_excel_calidad = os.path.join(base_dir, "Datos_Limpios_Yucatan.xlsx") # TU NUEVO ARCHIVO

# Directorio de salida
ruta_salida = os.path.join(dir_procesados, "Resultados_Calibrados")
os.makedirs(ruta_salida, exist_ok=True)

archivos_base = {
    "dem": os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif"),
    "cenotes": os.path.join(dir_procesados, "04_Crudo_Cenotes.tif"),
    "suelo": os.path.join(dir_procesados, "02_Crudo_Edafologia.tif"),
    "uso_suelo": os.path.join(dir_procesados, "uso_suelo_antropogenico.tif"),
    "fracturas": os.path.join(dir_procesados, "densidad_fracturas.tif")
}

hex_colors = ['#00B050', '#FFFF00', '#FF9900', '#FF0000']
colormap_tiff = {0: (0, 176, 80, 255), 1: (255, 255, 0, 255), 2: (255, 153, 0, 255), 3: (255, 0, 0, 255)}

TITULO_OFICIAL = "Modeling the Susceptibility of Karst Aquifers in Yucatán to Contamination\nUsing Genetic Algorithms and Water Quality Data"

def extraer_valores_raster(raster_path, coords):
    """Extrae los valores de un raster en una lista de coordenadas (Longitud, Latitud)"""
    with rasterio.open(raster_path) as src:
        valores = [val[0] for val in src.sample(coords)]
    return np.array(valores)

def norm_pct(array, mask, inv=False):
    v = array[mask]
    p5, p95 = np.percentile(v, 5), np.percentile(v, 95)
    n = np.clip((array - p5) / (p95 - p5 + 0.001), 0, 1)
    return 1.0 - n if inv else n

def guardar_mapa(matriz, mascara, ruta_tif, ruta_png, sub_titulo, meta):
    meta.update(dtype=rasterio.int16, count=1, nodata=-1)
    with rasterio.open(ruta_tif, 'w', **meta) as out:
        out.write(matriz, 1)
        out.write_colormap(1, colormap_tiff)

    fig, ax = plt.subplots(figsize=(12, 9))
    cmap = ListedColormap(hex_colors)
    cmap.set_bad(color='white') 
    plot_data = np.ma.masked_where(~mascara, matriz)
    ax.imshow(plot_data, cmap=cmap, vmin=0, vmax=3)
    ax.set_title(f"{TITULO_OFICIAL}\n\n{sub_titulo}", fontsize=14, fontweight='bold', loc='center')
    ax.axis('off')

    etiquetas = ['Low Susceptibility', 'Moderate Susceptibility', 'High Susceptibility', 'Very High Susceptibility']
    parches = [mpatches.Patch(color=hex_colors[i], label=etiquetas[i]) for i in range(4)]
    ax.legend(handles=parches, loc='lower right', framealpha=0.9, fontsize=11)
    plt.savefig(ruta_png, dpi=200, bbox_inches='tight', facecolor='white')
    plt.close()

def procesar_modelos():
    print("1. Cargando Datos de Calidad del Agua...")
    # Asegúrate de que las columnas se llamen 'Longitud', 'Latitud' y 'Nitratos' (o cambia el nombre aquí)
    df_calidad = pd.read_excel(ruta_excel_calidad)
    coords_agua = list(zip(df_calidad['Longitud'], df_calidad['Latitud']))
    valores_contaminante = df_calidad['Nitratos'].values # <--- Cambia 'Nitratos' por el nombre real de tu columna

    print("2. Cargando capas espaciales...")
    capas = {}
    meta = None
    from scipy.ndimage import distance_transform_edt
    for n, r in archivos_base.items():
        with rasterio.open(r) as src:
            if meta is None: meta = src.meta.copy()
            data = src.read(1).astype(np.float32)
            if n == "cenotes":
                distancias = distance_transform_edt(data <= 0)
                data = distancias * src.transform[0]
            capas[n] = data

    dem = capas["dem"]
    mascara = dem > -500
    
    archivos_lluvia = sorted(glob.glob(os.path.join(dir_clima_anual, "*.tif")))[-1:] 
    
    for ruta_lluvia in archivos_lluvia:
        year = os.path.basename(ruta_lluvia).split('_')[1].split('.')[0]
        print(f"\n{'='*50}\n=== OPTIMIZANDO CON DATOS EMPÍRICOS AÑO: {year} ===\n{'='*50}")
        
        with rasterio.open(ruta_lluvia) as src:
            precip = np.where(~mascara, -1, np.where(src.read(1).astype(np.float32) < 0, 0, src.read(1).astype(np.float32)))

        # Estandarización de variables para todo el mapa (0 a 1)
        f_suelo = np.where(capas["suelo"] == 3, 1.0, np.where(capas["suelo"] == 2, 0.5, 0.1))
        f_antro = np.where(capas["uso_suelo"] == 1, 1.0, 0.2)
        f_precip = norm_pct(precip, mascara, False)
        f_dem = norm_pct(dem, mascara, True) 
        f_cen = np.exp(-np.clip(capas["cenotes"], 0, None) / 3000.0) 
        f_frac = np.exp(-np.clip(capas["fracturas"], 0, None) / 2000.0)

        X_mascara = np.column_stack([f_dem[mascara], f_cen[mascara], f_frac[mascara], 
                                     f_suelo[mascara], f_antro[mascara], f_precip[mascara]])

        # EXTRAER VALORES EN LOS PUNTOS DE MUESTREO (Para el Algoritmo Genético)
        print(" -> Extrayendo variables espaciales en la ubicación de los pozos...")
        p_dem = extraer_valores_raster(archivos_base["dem"], coords_agua)
        p_cen = extraer_valores_raster(archivos_base["cenotes"], coords_agua)
        p_frac = extraer_valores_raster(archivos_base["fracturas"], coords_agua)
        p_suelo = extraer_valores_raster(archivos_base["suelo"], coords_agua)
        p_antro = extraer_valores_raster(archivos_base["uso_suelo"], coords_agua)
        p_precip = extraer_valores_raster(ruta_lluvia, coords_agua)

        # Simular la estandarización en los puntos extraídos
        p_suelo_std = np.where(p_suelo == 3, 1.0, np.where(p_suelo == 2, 0.5, 0.1))
        p_antro_std = np.where(p_antro == 1, 1.0, 0.2)
        p_cen_std = np.exp(-np.clip(p_cen, 0, None) / 3000.0)
        p_frac_std = np.exp(-np.clip(p_frac, 0, None) / 2000.0)
        
        # Ojo: Para el DEM y Precipitación en puntos, usamos el valor máximo/mínimo del mapa completo para normalizar
        p5_dem, p95_dem = np.percentile(dem[mascara], 5), np.percentile(dem[mascara], 95)
        p_dem_std = 1.0 - np.clip((p_dem - p5_dem) / (p95_dem - p5_dem + 0.001), 0, 1)

        p5_prec, p95_prec = np.percentile(precip[mascara], 5), np.percentile(precip[mascara], 95)
        p_precip_std = np.clip((p_precip - p5_prec) / (p95_prec - p5_prec + 0.001), 0, 1)

        X_puntos = np.column_stack([p_dem_std, p_cen_std, p_frac_std, p_suelo_std, p_antro_std, p_precip_std])

        # ------------------------------------------------------------------
        # ALGORITMO GENÉTICO CALIBRADO CON CALIDAD DEL AGUA
        # ------------------------------------------------------------------
        print(" -> Optimizando pesos basados en correlación con calidad de agua...")

        def fitness_func(ga_instance, solution, solution_idx):
            w = np.array(solution)
            if np.sum(w) <= 0: return -9999.0
            w_norm = w / np.sum(w)
            
            peso_dem, peso_cen, peso_frac, peso_suelo, peso_antro, peso_precip = w_norm
            
            # REGLA 1: Efecto Kárstico dominante frente a topografía
            if peso_cen < peso_dem or peso_frac < peso_dem: return -1000.0 
                
            # REGLA 2: Espesor del suelo (Monotonía asegurada forzando peso positivo significativo)
            if peso_suelo < 0.05: return -1000.0

            # REGLA 3: Antropogénico y Precipitación deben existir como componentes diferenciados
            if peso_antro < 0.05 or peso_precip < 0.05: return -1000.0

            # CALIBRACIÓN EMPÍRICA: Calcular el índice solo en las ubicaciones de los pozos
            indice_pozos = np.dot(X_puntos, w_norm)
            
            # Evaluar la correlación (Spearman) entre el índice calculado y los datos reales
            correlacion, _ = spearmanr(indice_pozos, valores_contaminante)
            
            if np.isnan(correlacion): return -1000.0

            # Queremos MAXIMIZAR la correlación positiva
            return float(correlacion)

        # PyGAD Setup
        ga = pygad.GA(num_generations=30, num_parents_mating=5, fitness_func=fitness_func, 
                      sol_per_pop=40, num_genes=6, gene_space={'low': 0.05, 'high': 1.0}, 
                      suppress_warnings=True)
        ga.run()
        
        pesos_ga, best_fitness, _ = ga.best_solution()
        if pesos_ga is None: pesos_ga = np.ones(6)
        pesos_optimos = pesos_ga / np.sum(pesos_ga)
        
        print(f"    [ÉXITO] Correlación de Spearman alcanzada: {best_fitness:.3f}")
        print(f"    Pesos Optimizados: DEM:{pesos_optimos[0]:.2f}, Cen:{pesos_optimos[1]:.2f}, "
              f"Frac:{pesos_optimos[2]:.2f}, Suelo:{pesos_optimos[3]:.2f}, Antro:{pesos_optimos[4]:.2f}, Precip:{pesos_optimos[5]:.2f}")

        # Generar el mapa final proyectando los pesos óptimos a toda la Península
        print(" -> Proyectando modelo óptimo a toda la región...")
        indice_ga = np.dot(X_mascara, pesos_optimos)
        q1, q2, q3 = np.percentile(indice_ga, [25, 50, 75])
        
        cat_ga = np.full_like(dem, -1, dtype=np.int16)
        cat_ga[mascara & (indice_ga <= q1)] = 0
        cat_ga[mascara & (indice_ga > q1) & (indice_ga <= q2)] = 1
        cat_ga[mascara & (indice_ga > q2) & (indice_ga <= q3)] = 2
        cat_ga[mascara & (indice_ga > q3)] = 3
        
        guardar_mapa(cat_ga, mascara, 
                     os.path.join(ruta_salida, f"Modelo_Empirico_{year}.tif"), 
                     os.path.join(ruta_salida, f"Modelo_Empirico_{year}.png"), 
                     f"Empirically Calibrated Model (Spearman R = {best_fitness:.2f})", meta.copy())

if __name__ == "__main__":
    procesar_modelos()