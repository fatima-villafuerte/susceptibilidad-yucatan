import os
import numpy as np
import rasterio
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from scipy.ndimage import distance_transform_edt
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

ruta_mapa_final = os.path.join(dir_procesados, "vulnerabilidad_opcionA_final.tif")
ruta_imagen_final = os.path.join(dir_procesados, "mapa_vulnerabilidad_final.png")

def ejecutar_sistema_experto():
    print("1. Cargando capas en memoria...")
    capas = {}
    meta = None
    for nombre, ruta in archivos.items():
        with rasterio.open(ruta) as src:
            if meta is None:
                meta = src.meta.copy()
            capas[nombre] = src.read(1).astype(np.float32)

    mascara = capas["dem"] > -500

    print("2. Calculando distancias exactas...")
    dist_cenotes = distance_transform_edt(capas["cenotes"] == 0) * 15.0
    dist_frac = distance_transform_edt(capas["fracturas"] == 0) * 15.0

    print("3. Fuzzificación: Aplicando REGLAS DISCRETAS CALIBRADAS PARA YUCATÁN...")
    v_cenotes = np.zeros_like(capas["dem"])
    v_frac = np.zeros_like(capas["dem"])
    v_dem = np.zeros_like(capas["dem"])
    v_precip = np.zeros_like(capas["dem"])

    # Reglas Cenotes (Umbrales más estrictos)
    v_cenotes[dist_cenotes <= 1000] = 3
    v_cenotes[(dist_cenotes > 1000) & (dist_cenotes <= 2500)] = 2
    v_cenotes[(dist_cenotes > 2500) & (dist_cenotes <= 5000)] = 1

    # Reglas Fracturas (Umbrales más estrictos)
    v_frac[dist_frac <= 1000] = 3
    v_frac[(dist_frac > 1000) & (dist_frac <= 2500)] = 2
    v_frac[(dist_frac > 2500) & (dist_frac <= 5000)] = 1

    # Reglas Profundidad (DEM) - ¡Ajustado a la realidad de la península!
    # Solo las zonas a nivel del mar (costa inmediata) son riesgo extremo
    v_dem[capas["dem"] <= 2] = 3       
    v_dem[(capas["dem"] > 2) & (capas["dem"] <= 8)] = 2 
    v_dem[(capas["dem"] > 8) & (capas["dem"] <= 20)] = 1

    v_suelo = np.clip(capas["suelo"], 0, 3)

    precip_valid = capas["precip"][mascara & (capas["precip"] > 0)]
    if len(precip_valid) > 0:
        p33, p66 = np.percentile(precip_valid, 33), np.percentile(precip_valid, 66)
        v_precip[capas["precip"] <= p33] = 1
        v_precip[(capas["precip"] > p33) & (capas["precip"] <= p66)] = 2
        v_precip[capas["precip"] > p66] = 3

    print("4. Inferencia: Ejecutando Álgebra de Mapas...")
    # Ponderación más balanceada para que ninguna capa devore a las demás
    riesgo_base = (v_suelo * 0.25) + (v_dem * 0.25) + (v_precip * 0.25) + (v_frac * 0.25)
    
    # REGLA OR: El cenote domina
    riesgo_total = np.maximum(riesgo_base, v_cenotes)

    # Impacto humano suma riesgo moderado (+0.5 en escala de 3)
    riesgo_total = np.where(capas["impacto"] == 3, riesgo_total + 0.5, riesgo_total)

    print("5. Defuzzificación: Cortando en 4 Niveles...")
    categorias = np.full_like(riesgo_total, fill_value=-1, dtype=np.int16)
    
    # Cortes ajustados para mostrar variabilidad
    categorias[mascara & (riesgo_total < 1.2)] = 0         
    categorias[mascara & (riesgo_total >= 1.2) & (riesgo_total < 1.8)] = 1  
    categorias[mascara & (riesgo_total >= 1.8) & (riesgo_total < 2.5)] = 2  
    categorias[mascara & (riesgo_total >= 2.5)] = 3        

    print("6. Exportando TIF y generando PNG...")
    meta.update(dtype=rasterio.int16, count=1, nodata=-1)
    with rasterio.open(ruta_mapa_final, 'w', **meta) as out:
        out.write(categorias, 1)

    fig, ax = plt.subplots(figsize=(12, 10))
    cmap = ListedColormap(['#2b83ba', '#abdda4', '#fdae61', '#d7191c'])
    cmap.set_bad(color='white') 
    
    plot_data = np.ma.masked_where(~mascara, categorias)
    ax.imshow(plot_data, cmap=cmap, vmin=0, vmax=3)
    ax.set_title("Vulnerabilidad Kárstica (Opción A - Reglas Discretas Calibradas)", fontsize=16, fontweight='bold')
    ax.axis('off')
    
    plt.savefig(ruta_imagen_final, dpi=300, bbox_inches='tight', facecolor='white')
    plt.close()

    print(f"\n¡Éxito! Revisa la nueva imagen: {ruta_imagen_final}")

if __name__ == "__main__":
    ejecutar_sistema_experto()