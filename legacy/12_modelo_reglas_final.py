import os
import numpy as np
import rasterio
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\02_Procesados")

archivos = {
    "dem": os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif"),
    "cenotes": os.path.join(dir_procesados, "distancia_cenotes.tif"),
    "suelo": os.path.join(dir_procesados, "suelo_categorizado.tif"),
    "fracturas": os.path.join(dir_procesados, "densidad_fracturas.tif"),
    "impacto": os.path.join(dir_procesados, "impacto_antropico.tif"),
    "precip": os.path.join(dir_procesados, "clima_precip_historica.tif")
}

ruta_mapa_final = os.path.join(dir_procesados, "vulnerabilidad_cuartiles_final.tif")
ruta_imagen_final = os.path.join(dir_procesados, "mapa_vulnerabilidad_directa.png")

def normalizar_capa(matriz, mascara, inverso=False):
    """Normaliza cualquier matriz a escala 0.0 - 1.0 usando percentiles reales"""
    validos = matriz[mascara & (matriz > -500)]
    if len(validos) == 0:
        return np.zeros_like(matriz)
    
    p5, p95 = np.percentile(validos, 5), np.percentile(validos, 95)
    if p95 == p5:
        return np.zeros_like(matriz)
        
    norm = np.clip((matriz - p5) / (p95 - p5), 0, 1)
    return 1.0 - norm if inverso else norm

def ejecutar_modelo_cuartiles():
    print("1. Cargando capas procesadas...")
    capas = {}
    meta = None
    for nombre, ruta in archivos.items():
        with rasterio.open(ruta) as src:
            if meta is None:
                meta = src.meta.copy()
            capas[nombre] = src.read(1).astype(np.float32)

    # Máscara estricta sobre la península
    mascara = capas["dem"] > -500

    print("2. Normalizando variables independientemente (0 a 1)...")
    # Cenotes y Fracturas (Inverso: Menor distancia = Mayor Riesgo)
    n_cenotes = normalizar_capa(capas["cenotes"], mascara, inverso=True)
    n_frac = normalizar_capa(capas["fracturas"], mascara, inverso=True)
    
    # DEM (Inverso: Menor elevación = Mayor Riesgo freático)
    n_dem = normalizar_capa(capas["dem"], mascara, inverso=True)
    
    # Clima (Mayor precipitación = Mayor recarga)
    n_precip = normalizar_capa(capas["precip"], mascara, inverso=False)
    
    # Suelo (Escala 1 a 3 a rango 0 a 1)
    n_suelo = np.where(capas["suelo"] > 0, (capas["suelo"] - 1) / 2.0, 0)

    print("3. Integrando Índice de Vulnerabilidad Continuo...")
    # Ponderación calibrada para evitar saturación de un solo factor
    indice_vulnerabilidad = (
        (n_cenotes * 0.30) + 
        (n_frac * 0.20) + 
        (n_dem * 0.20) + 
        (n_suelo * 0.15) + 
        (n_precip * 0.15)
    )

    print("4. Clasificando dinámicamente mediante Cuartiles Estadísticos...")
    # Extraemos solo los datos de tierra firme
    valores_peninsula = indice_vulnerabilidad[mascara]
    
    # Calculamos los cortes exactos para dividir el mapa en 4 partes iguales
    q25 = np.percentile(valores_peninsula, 25)
    q50 = np.percentile(valores_peninsula, 50)
    q75 = np.percentile(valores_peninsula, 75)

    vulnerabilidad = np.full_like(indice_vulnerabilidad, fill_value=-1, dtype=np.int16)
    vulnerabilidad[mascara & (indice_vulnerabilidad <= q25)] = 0  # Baja (Azul)
    vulnerabilidad[mascara & (indice_vulnerabilidad > q25) & (indice_vulnerabilidad <= q50)] = 1  # Media (Verde)
    vulnerabilidad[mascara & (indice_vulnerabilidad > q50) & (indice_vulnerabilidad <= q75)] = 2  # Alta (Amarillo)
    vulnerabilidad[mascara & (indice_vulnerabilidad > q75)] = 3  # Extrema (Rojo)

    print("5. Exportando TIF y PNG...")
    meta.update(dtype=rasterio.int16, count=1, nodata=-1)
    with rasterio.open(ruta_mapa_final, 'w', **meta) as out:
        out.write(vulnerabilidad, 1)

    fig, ax = plt.subplots(figsize=(12, 10))
    cmap = ListedColormap(['#2b83ba', '#abdda4', '#fdae61', '#d7191c']) # Azul, Verde, Amarillo, Rojo
    cmap.set_bad(color='white') 
    
    plot_data = np.ma.masked_where(~mascara, vulnerabilidad)
    ax.imshow(plot_data, cmap=cmap, vmin=0, vmax=3)
    ax.set_title("Vulnerabilidad Kárstica (Clasificación por Cuartiles Estadísticos)", fontsize=16, fontweight='bold')
    ax.axis('off')
    
    plt.savefig(ruta_imagen_final, dpi=300, bbox_inches='tight', facecolor='white')
    plt.close()

    print(f"\n¡Éxito! Revisa la imagen generada en: {ruta_imagen_final}")

if __name__ == "__main__":
    ejecutar_modelo_cuartiles()