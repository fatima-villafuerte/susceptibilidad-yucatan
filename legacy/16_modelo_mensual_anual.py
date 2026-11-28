import os
import glob
import numpy as np
import rasterio
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\02_Procesados")
dir_clima_mensual = os.path.join(base_dir, r"Datos\01_Crudos\clima_mensual") # Carpeta con TIFs mensuales
dir_salida_mensual = os.path.join(dir_procesados, "vulnerabilidad_mensual")

os.makedirs(dir_salida_mensual, exist_ok=True)

# Pesos evolucionados por el Algoritmo Genético en el paso anterior
PESOS_GA = np.array([0.103, 0.208, 1.965, 1.786, 1.964]) # ['dem', 'cenotes', 'suelo', 'fracturas', 'precip']

archivos_estaticos = {
    "dem": os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif"),
    "cenotes": os.path.join(dir_procesados, "distancia_cenotes.tif"),
    "suelo": os.path.join(dir_procesados, "suelo_categorizado.tif"),
    "fracturas": os.path.join(dir_procesados, "densidad_fracturas.tif")
}

def ejecutar_vulnerabilidad_temporal():
    print("1. Cargando capas estáticas...")
    capas_estaticas = {}
    meta = None
    for nombre, ruta in archivos_estaticos.items():
        with rasterio.open(ruta) as src:
            if meta is None:
                meta = src.meta.copy()
            capas_estaticas[nombre] = src.read(1).astype(np.float32)

    dem = capas_estaticas["dem"]
    mascara = dem > -500
    filas, columnas = dem.shape

    # Buscar todos los archivos mensuales de precipitación
    patron_mensual = os.path.join(dir_clima_mensual, "*.tif")
    archivos_precip = sorted(glob.glob(patron_mensual))

    if not archivos_precip:
        print(f"\n[Aviso]: No se encontraron TIFs mensuales en {dir_clima_mensual}.")
        print("Por favor coloca los archivos mensuales (ej. precip_01.tif ... precip_12.tif) en esa carpeta.")
        return

    print(f"2. Procesando {len(archivos_precip)} mapas temporales...")

    for ruta_precip in archivos_precip:
        nombre_mes = os.path.splitext(os.path.basename(ruta_precip))[0]
        print(f"   -> Generando mapa para: {nombre_mes}")

        with rasterio.open(ruta_precip) as src_p:
            precip_data = src_p.read(1).astype(np.float32)

        # Construir matriz de características X para el mes actual
        X_raw = np.column_stack([
            capas_estaticas["dem"][mascara],
            capas_estaticas["cenotes"][mascara],
            capas_estaticas["suelo"][mascara],
            capas_estaticas["fracturas"][mascara],
            precip_data[mascara]
        ])

        # Normalización y aplicación de Pesos GA
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X_raw)
        X_weighted = X_scaled * PESOS_GA

        # Clustering K-Means Adaptativo
        kmeans = KMeans(n_clusters=4, random_state=42, n_init=10)
        labels = kmeans.fit_predict(X_weighted)

        # Re-ordenar clústeres por nivel de severidad (0=Baja, 3=Extrema)
        centros = kmeans.cluster_centers_
        gravedad = centros[:, 1] + centros[:, 3] - centros[:, 0]
        orden = np.argsort(gravedad)
        mapa_orden = {viejo: nuevo for nuevo, viejo in enumerate(orden)}
        labels_ordenadas = np.array([mapa_orden[v] for v in labels])

        # Reconstruir raster
        matriz_res = np.full((filas, columnas), fill_value=-1, dtype=np.int16)
        matriz_res[mascara] = labels_ordenadas

        # Guardar TIF
        ruta_tif = os.path.join(dir_salida_mensual, f"vulnerabilidad_{nombre_mes}.tif")
        meta.update(dtype=rasterio.int16, count=1, nodata=-1)
        with rasterio.open(ruta_tif, 'w', **meta) as out:
            out.write(matriz_res, 1)

        # Guardar PNG
        ruta_png = os.path.join(dir_salida_mensual, f"vulnerabilidad_{nombre_mes}.png")
        fig, ax = plt.subplots(figsize=(10, 8))
        cmap = ListedColormap(['#2b83ba', '#abdda4', '#fdae61', '#d7191c'])
        cmap.set_bad(color='white')
        
        plot_data = np.ma.masked_where(~mascara, matriz_res)
        ax.imshow(plot_data, cmap=cmap, vmin=0, vmax=3)
        ax.set_title(f"Vulnerabilidad Kárstica - {nombre_mes.upper()}", fontsize=14, fontweight='bold')
        ax.axis('off')
        
        plt.savefig(ruta_png, dpi=200, bbox_inches='tight', facecolor='white')
        plt.close()

    print(f"\n¡Éxito! Todos los mapas temporales se guardaron en: {dir_salida_mensual}")

if __name__ == "__main__":
    ejecutar_vulnerabilidad_temporal()