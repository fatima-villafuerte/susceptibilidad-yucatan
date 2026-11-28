import os
import glob
import time
import numpy as np
import pandas as pd
import rasterio
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
import matplotlib.patches as mpatches
from sklearn.cluster import KMeans, MiniBatchKMeans
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import silhouette_score, calinski_harabasz_score
import pygad
from scipy.optimize import differential_evolution
from scipy.ndimage import distance_transform_edt
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\03_Mapas_Crudos") 
dir_clima_anual = os.path.join(base_dir, r"Datos\01_Crudos\clima_anual")

modelos = ["01_Fuzzy", "02_AHP_Cuartiles", "03_COP", "04_ML_Genetic", "05_ML_Evolutivo"]
rutas_modelos = {}
for mod in modelos:
    ruta = os.path.join(dir_procesados, "Modelos_Anuales", mod)
    os.makedirs(ruta, exist_ok=True)
    rutas_modelos[mod] = ruta

archivos_base = {
    "dem": os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif"),
    "cenotes": os.path.join(dir_procesados, "04_Crudo_Cenotes.tif"),
    "suelo": os.path.join(dir_procesados, "02_Crudo_Edafologia.tif"),
    "uso_suelo": os.path.join(dir_procesados, "uso_suelo_antropogenico.tif"),
    "fracturas": os.path.join(dir_procesados, "densidad_fracturas.tif")
}

hex_colors = ['#00B050', '#FFFF00', '#FF9900', '#FF0000']
colormap_tiff = {0: (0, 176, 80, 255), 1: (255, 255, 0, 255), 2: (255, 153, 0, 255), 3: (255, 0, 0, 255)}

def guardar_mapa(matriz, mascara, ruta_tif, ruta_png, titulo, meta):
    meta.update(dtype=rasterio.int16, count=1, nodata=-1)
    with rasterio.open(ruta_tif, 'w', **meta) as out:
        out.write(matriz, 1)
        out.write_colormap(1, colormap_tiff)

    fig, ax = plt.subplots(figsize=(10, 8))
    cmap = ListedColormap(hex_colors)
    cmap.set_bad(color='white') 
    
    plot_data = np.ma.masked_where(~mascara, matriz)
    ax.imshow(plot_data, cmap=cmap, vmin=0, vmax=3)
    ax.set_title(titulo, fontsize=16, fontweight='bold')
    ax.axis('off')

    etiquetas = ['Baja (Verde)', 'Media (Amarillo)', 'Alta (Naranja)', 'Extrema (Rojo)']
    parches = [mpatches.Patch(color=hex_colors[i], label=etiquetas[i]) for i in range(4)]
    ax.legend(handles=parches, loc='lower right', title='Nivel de Riesgo', framealpha=0.9, fontsize=10)

    plt.savefig(ruta_png, dpi=150, bbox_inches='tight', facecolor='white')
    plt.close()

def norm_pct(array, mask, inv=False):
    v = array[mask]
    p5, p95 = np.percentile(v, 5), np.percentile(v, 95)
    n = np.clip((array - p5) / (p95 - p5 + 0.001), 0, 1)
    return 1.0 - n if inv else n

def predecir_en_lotes(modelo, X_completo, pesos, chunk_size=2000000):
    labels = np.empty(X_completo.shape[0], dtype=np.int16)
    for i in range(0, X_completo.shape[0], chunk_size):
        lote = X_completo[i:i+chunk_size] * pesos
        labels[i:i+chunk_size] = modelo.predict(lote)
    return labels

def procesar_modelos_anuales():
    print("1. Cargando y alineando capas estáticas base...")
    t_inicio_global = time.time()
    
    capas = {}
    meta = None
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
    
    archivos_lluvia = sorted(glob.glob(os.path.join(dir_clima_anual, "*.tif")))[-3:]
    print(f"\n2. Se evaluarán {len(archivos_lluvia)} años. Carga base: {time.time()-t_inicio_global:.2f}s")

    for ruta_lluvia in archivos_lluvia:
        year = os.path.basename(ruta_lluvia).split('_')[1].split('.')[0]
        print(f"\n{'='*55}\n=== PROCESANDO AÑO: {year} ===\n{'='*55}")
        
        with rasterio.open(ruta_lluvia) as src:
            precip = np.where(~mascara, -1, np.where(src.read(1).astype(np.float32) < 0, 0, src.read(1).astype(np.float32)))

        f_suelo = np.where(capas["suelo"] == 3, 1.0, np.where(capas["suelo"] == 2, 0.5, 0.1))
        f_antro = np.where(capas["uso_suelo"] == 1, 1.0, 0.2)
        f_precip = norm_pct(precip, mascara, False)
        f_dem = norm_pct(dem, mascara, True)
        f_cen = np.exp(-np.clip(capas["cenotes"], 0, None) / 5000.0) 
        f_frac = np.exp(-np.clip(capas["fracturas"], 0, None) / 3000.0)
        
        predicciones = {}
        tiempos = {}

        # --- M1: Fuzzy ---
        t0 = time.time()
        print(" -> M1: Lógica Difusa...")
        v_fuzzy = np.clip(np.maximum.reduce([f_cen, f_frac, f_antro]) * 0.6 + (f_suelo * f_precip * f_dem) * 0.4, 0, 1)
        q1, q2, q3 = np.percentile(v_fuzzy[mascara], [25, 50, 75])
        cat_fuzzy = np.full_like(dem, -1, dtype=np.int16)
        cat_fuzzy[mascara & (v_fuzzy <= q1)] = 0
        cat_fuzzy[mascara & (v_fuzzy > q1) & (v_fuzzy <= q2)] = 1
        cat_fuzzy[mascara & (v_fuzzy > q2) & (v_fuzzy <= q3)] = 2
        cat_fuzzy[mascara & (v_fuzzy > q3)] = 3
        guardar_mapa(cat_fuzzy, mascara, os.path.join(rutas_modelos["01_Fuzzy"], f"fuzzy_{year}.tif"), os.path.join(rutas_modelos["01_Fuzzy"], f"fuzzy_{year}.png"), f"M1: Lógica Difusa ({year})", meta.copy())
        predicciones["M1_Fuzzy"] = cat_fuzzy
        tiempos["M1_Fuzzy"] = time.time() - t0

        # --- M2: AHP ---
        t0 = time.time()
        print(" -> M2: AHP Multicriterio...")
        v_ahp = (f_cen*0.2 + f_frac*0.2 + f_antro*0.2 + f_dem*0.1 + f_suelo*0.15 + f_precip*0.15)
        q1, q2, q3 = np.percentile(v_ahp[mascara], [25, 50, 75])
        cat_ahp = np.full_like(dem, -1, dtype=np.int16)
        cat_ahp[mascara & (v_ahp <= q1)] = 0
        cat_ahp[mascara & (v_ahp > q1) & (v_ahp <= q2)] = 1
        cat_ahp[mascara & (v_ahp > q2) & (v_ahp <= q3)] = 2
        cat_ahp[mascara & (v_ahp > q3)] = 3
        guardar_mapa(cat_ahp, mascara, os.path.join(rutas_modelos["02_AHP_Cuartiles"], f"ahp_{year}.tif"), os.path.join(rutas_modelos["02_AHP_Cuartiles"], f"ahp_{year}.png"), f"M2: AHP Multicriterio ({year})", meta.copy())
        predicciones["M2_AHP"] = cat_ahp
        tiempos["M2_AHP"] = time.time() - t0

        # --- M3: COP ---
        t0 = time.time()
        print(" -> M3: Índice COP...")
        indice_cop = np.clip(np.minimum(capas["cenotes"], capas["fracturas"]) / 5000.0, 0.1, 1.0) * (np.where(capas["suelo"] == 3, 0.2, 1.0) * np.clip(dem/30.0, 0.2, 1.0) * (1.1 - f_antro)) * (1.0 - np.clip(precip / (np.percentile(precip[mascara], 95) + 0.1), 0.1, 0.9))
        q25, q50, q75 = np.percentile(indice_cop[mascara], [25, 50, 75])
        cat_cop = np.full_like(dem, -1, dtype=np.int16)
        cat_cop[mascara & (indice_cop >= q75)] = 0
        cat_cop[mascara & (indice_cop < q75) & (indice_cop >= q50)] = 1
        cat_cop[mascara & (indice_cop < q50) & (indice_cop >= q25)] = 2
        cat_cop[mascara & (indice_cop < q25)] = 3
        guardar_mapa(cat_cop, mascara, os.path.join(rutas_modelos["03_COP"], f"cop_{year}.tif"), os.path.join(rutas_modelos["03_COP"], f"cop_{year}.png"), f"M3: Índice COP ({year})", meta.copy())
        predicciones["M3_COP"] = cat_cop
        tiempos["M3_COP"] = time.time() - t0

        # --- PREPARACIÓN ML ---
        t0 = time.time()
        X_raw = np.column_stack([dem[mascara], capas["cenotes"][mascara], capas["fracturas"][mascara], capas["suelo"][mascara], capas["uso_suelo"][mascara], precip[mascara]])
        X_scaled = StandardScaler().fit_transform(X_raw)
        np.random.seed(42)
        idx_sample = np.random.choice(X_scaled.shape[0], size=1000, replace=False)
        X_sample = X_scaled[idx_sample]

        # --- M4: Algoritmo Genético ---
        print(" -> M4: Algoritmo Genético (MiniBatch y Lotes)...")
        def fitness_func(ga_instance, solution, solution_idx):
            w = np.array(solution)
            if np.all(w == 0): return -1.0
            km = MiniBatchKMeans(n_clusters=4, random_state=42, n_init=1, max_iter=5, batch_size=256)
            lbls = km.fit_predict(X_sample * w)
            return float(silhouette_score(X_sample * w, lbls)) if len(np.unique(lbls)) == 4 else -1.0

        ga = pygad.GA(num_generations=2, num_parents_mating=2, fitness_func=fitness_func, sol_per_pop=4, num_genes=6, gene_space={'low':0.1, 'high':2.0}, suppress_warnings=True)
        ga.run()
        pesos_ga, _, _ = ga.best_solution()
        
        if pesos_ga is None or np.all(pesos_ga == 0): pesos_ga = np.ones(6)

        km_ga = MiniBatchKMeans(n_clusters=4, random_state=42, n_init=2)
        km_ga.fit(X_sample * pesos_ga)
        
        lbls_ga = predecir_en_lotes(km_ga, X_scaled, pesos_ga)
        
        centros = km_ga.cluster_centers_
        orden = np.argsort(centros[:, 1] + centros[:, 2] + centros[:, 4] - centros[:, 0]) 
        mapa_ga = {viejo: nuevo for nuevo, viejo in enumerate(orden)}
        
        cat_ga = np.full_like(dem, -1, dtype=np.int16)
        cat_ga[mascara] = [mapa_ga.get(v, 0) for v in lbls_ga]
        guardar_mapa(cat_ga, mascara, os.path.join(rutas_modelos["04_ML_Genetic"], f"ga_{year}.tif"), os.path.join(rutas_modelos["04_ML_Genetic"], f"ga_{year}.png"), f"M4: Algoritmo Genético ({year})", meta.copy())
        predicciones["M4_GA"] = cat_ga
        tiempos["M4_GA"] = time.time() - t0

        # --- M5: Estrategias Evolutivas ---
        t0 = time.time()
        print(" -> M5: Estrategias Evolutivas (MiniBatch y Lotes)...")
        def objective_de(w):
            if np.all(w == 0): return 1.0
            km = MiniBatchKMeans(n_clusters=4, random_state=42, n_init=1, max_iter=5, batch_size=256)
            lbls = km.fit_predict(X_sample * w)
            return -silhouette_score(X_sample * w, lbls) if len(np.unique(lbls)) == 4 else 1.0

        res_de = differential_evolution(objective_de, [(0.1, 2.0)] * 6, maxiter=2, popsize=3, seed=42)
        
        km_de = MiniBatchKMeans(n_clusters=4, random_state=42, n_init=2)
        km_de.fit(X_sample * res_de.x)
        
        lbls_de = predecir_en_lotes(km_de, X_scaled, res_de.x)
        
        centros_de = km_de.cluster_centers_
        orden_de = np.argsort(centros_de[:, 1] + centros_de[:, 2] + centros_de[:, 4] - centros_de[:, 0])
        mapa_de = {viejo: nuevo for nuevo, viejo in enumerate(orden_de)}
        
        cat_de = np.full_like(dem, -1, dtype=np.int16)
        cat_de[mascara] = [mapa_de.get(v, 0) for v in lbls_de]
        guardar_mapa(cat_de, mascara, os.path.join(rutas_modelos["05_ML_Evolutivo"], f"de_{year}.tif"), os.path.join(rutas_modelos["05_ML_Evolutivo"], f"de_{year}.png"), f"M5: Estrategias Evolutivas ({year})", meta.copy())
        predicciones["M5_DE"] = cat_de
        tiempos["M5_DE"] = time.time() - t0

        # --- RANKING ---
        print("\n -> Calculando Métricas...")
        resultados_eval = []
        for nombre_mod, mapa_resultado in predicciones.items():
            y_pred = mapa_resultado[mascara][idx_sample]
            sil_score = silhouette_score(X_sample, y_pred) if len(np.unique(y_pred)) > 1 else -1.0
            ch_score = calinski_harabasz_score(X_sample, y_pred) if len(np.unique(y_pred)) > 1 else 0.0
                
            resultados_eval.append({
                "Modelo": nombre_mod,
                "Silhouette (↑)": round(sil_score, 4),
                "Calinski-H (↑)": round(ch_score, 2),
                "Tiempo (s)": round(tiempos[nombre_mod], 2)
            })
            
        df_ranking = pd.DataFrame(resultados_eval).sort_values(by="Silhouette (↑)", ascending=False)
        print(f"\nRANKING DE MODELOS - AÑO {year}")
        print(df_ranking.to_string(index=False))

    print(f"\n¡PROCESO COMPLETADO EN {time.time()-t_inicio_global:.2f} SEGUNDOS!")

if __name__ == "__main__":
    procesar_modelos_anuales()