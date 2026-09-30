import os
import numpy as np
import rasterio
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import silhouette_score
import pygad
import warnings

warnings.filterwarnings("ignore")

# 1. Configuración de Rutas
base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\02_Procesados")

# Pila de capas ráster alineadas
archivos_capas = {
    "dem": os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif"),
    "cenotes": os.path.join(dir_procesados, "distancia_cenotes.tif"),
    "suelo": os.path.join(dir_procesados, "suelo_categorizado.tif"),
    "fracturas": os.path.join(dir_procesados, "densidad_fracturas.tif"),
    "precip": os.path.join(dir_procesados, "clima_precip_historica.tif")
}

ruta_mapa_salida = os.path.join(dir_procesados, "mapa_vulnerabilidad_ML_GA.tif")
ruta_png_salida = os.path.join(dir_procesados, "mapa_vulnerabilidad_ML_GA.png")

def ejecutar_modelo_adaptativo():
    print("1. Cargando Pila Ráster y construyendo la Feature Matrix...")
    capas_data = []
    nombres_capas = []
    meta_referencia = None
    
    for nombre, ruta in archivos_capas.items():
        if not os.path.exists(ruta):
            print(f"ERROR: No existe la capa {ruta}")
            return
        with rasterio.open(ruta) as src:
            if meta_referencia is None:
                meta_referencia = src.meta.copy()
            capas_data.append(src.read(1).astype(np.float32))
            nombres_capas.append(nombre)

    # Máscara estricta de Yucatán basada en el DEM
    dem = capas_data[0]
    mascara = dem > -500
    
    # Dimensiones
    filas, columnas = dem.shape
    num_capas = len(capas_data)

    # Vectorización: Construimos la matriz M x N (Píxeles x Capas)
    X_raw = np.column_stack([capa[mascara] for capa in capas_data])
    
    print(f"   -> Muestras en tierra firme (Píxeles validos): {X_raw.shape[0]:,}")
    print(f"   -> Variables integradas: {nombres_capas}")

    # Normalización Estadísticas (StandardScaler para espacio multidimensional)
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X_raw)

    print("\n2. Ejecutando Algoritmo Genético para optimizar los pesos de características y clústeres...")
    
    # Muestreo representativo para acelerar el cálculo del Algoritmo Genético
    np.random.seed(42)
    idx_submuestra = np.random.choice(X_scaled.shape[0], size=min(10000, X_scaled.shape[0]), replace=False)
    X_sample = X_scaled[idx_submuestra]

    # NÚMERO DE CLASES DE VULNERABILIDAD (4: Baja, Media, Alta, Extrema)
    K = 4

    # Definición de la Función de Aptitud (Fitness Function): Maximizar Silhouette Score
    def fitness_func(ga_instance, solution, solution_idx):
        # Los genes representan el peso relativo de ponderación de cada variable en el espacio de características
        weights = np.array(solution)
        if np.all(weights == 0):
            return -1.0
            
        X_weighted = X_sample * weights
        
        # Ajuste de K-Means rápido sobre el espacio transformado
        kmeans = KMeans(n_clusters=K, random_state=42, n_init=3)
        labels = kmeans.fit_predict(X_weighted)
        
        # Si todos los puntos caen en un solo clúster, castigamos el genoma
        if len(np.unique(labels)) < K:
            return -1.0
            
        # Puntuación Silhouette: Mide qué tan bien separados están los clústeres (-1 a +1)
        score = silhouette_score(X_weighted, labels)
        return float(score)

    # Configuración del Algoritmo Genético en PyGAD
    ga_instance = pygad.GA(
        num_generations=15,
        num_parents_mating=4,
        fitness_func=fitness_func,
        sol_per_pop=10,
        num_genes=num_capas,
        gene_space={'low': 0.1, 'high': 2.0}, # Búsqueda de escala por variable
        mutation_percent_genes=20,
        suppress_warnings=True
    )

    print("   -> Evolucionando generaciones...")
    ga_instance.run()

    solucion_optima, fitness_optimo, _ = ga_instance.best_solution()
    print(f"\n   -> ¡Convergencia alcanzada!")
    print(f"   -> Calidad del Clustéring (Silhouette Score): {fitness_optimo:.4f}")
    print(f"   -> Pesos Adaptativos Evolucionados por Variable: {dict(zip(nombres_capas, np.round(solucion_optima, 3)))}")

    print("\n3. Clasificando la totalidad del territorio con el Modelo Adaptativo...")
    # Aplicar la solución evolucionada a TODOS los píxeles
    X_final_weighted = X_scaled * solucion_optima
    
    kmeans_final = KMeans(n_clusters=K, random_state=42, n_init=10)
    etiquetas_raw = kmeans_final.fit_predict(X_final_weighted)

    # Ordenar clústeres para que 0=Baja, 1=Media, 2=Alta, 3=Extrema
    # Usamos la combinación de Cenotes, Fracturas e Inverso de DEM como métrica de severidad
    centros = kmeans_final.cluster_centers_
    # Invertimos DEM (gen 0) y Cenotes (gen 1) para evaluar gravedad
    gravedad_cluster = centros[:, 1] + centros[:, 3] - centros[:, 0] 
    orden_clusters = np.argsort(gravedad_cluster)
    
    # Re-mapeo de clústeres ordenados
    mapa_orden = {viejo: nuevo for nuevo, viejo in enumerate(orden_clusters)}
    etiquetas_ordenadas = np.array([mapa_orden[val] for val in etiquetas_raw])

    print("\n4. Reconstruyendo Matriz Espacial y Exportando Resultados...")
    matriz_vulnerabilidad = np.full((filas, columnas), fill_value=-1, dtype=np.int16)
    matriz_vulnerabilidad[mascara] = etiquetas_ordenadas

    # Guardar TIF
    meta_referencia.update(dtype=rasterio.int16, count=1, nodata=-1)
    with rasterio.open(ruta_mapa_salida, 'w', **meta_referencia) as out:
        out.write(matriz_vulnerabilidad, 1)

    # Visualización
    fig, ax = plt.subplots(figsize=(12, 10))
    cmap = ListedColormap(['#2b83ba', '#abdda4', '#fdae61', '#d7191c']) # Azul, Verde, Amarillo, Rojo
    cmap.set_bad(color='white') 
    
    plot_data = np.ma.masked_where(~mascara, matriz_vulnerabilidad)
    ax.imshow(plot_data, cmap=cmap, vmin=0, vmax=3)
    ax.set_title("Mapa Adaptativo de Vulnerabilidad Kárstica (ML + GA Clustering)", fontsize=16, fontweight='bold')
    ax.axis('off')
    
    plt.savefig(ruta_png_salida, dpi=300, bbox_inches='tight', facecolor='white')
    plt.close()

    print(f"\n¡Éxito total! Mapa de IA/ML guardado en: {ruta_png_salida}")

if __name__ == "__main__":
    ejecutar_modelo_adaptativo()