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

    # Máscara de Yucatán (Tierra firme)
    mascara = capas["dem"] > -500

    print("2. Leyendo distancias y convirtiendo de Grados a Metros...")
    # Factor de conversión: 1 grado geográfico = ~111,320 metros
    conversion_metros = 111320.0
    
    dist_cenotes = np.where(capas["cenotes"] < 0, 999999.0, capas["cenotes"] * conversion_metros)
    dist_frac = np.where(capas["fracturas"] < 0, 999999.0, capas["fracturas"] * conversion_metros)

    print("3. Fuzzificación: Asignando reglas discretas (0 a 3)...")
    v_cenotes = np.zeros_like(capas["dem"])
    v_frac = np.zeros_like(capas["dem"])
    v_dem = np.zeros_like(capas["dem"])
    v_precip = np.zeros_like(capas["dem"])

    # Reglas Cenotes en Metros (Riesgo Extremo a menos de 1.5km)
    v_cenotes[dist_cenotes <= 1500] = 3
    v_cenotes[(dist_cenotes > 1500) & (dist_cenotes <= 3500)] = 2
    v_cenotes[(dist_cenotes > 3500) & (dist_cenotes <= 8000)] = 1

    # Reglas Fracturas en Metros
    v_frac[dist_frac <= 1500] = 3
    v_frac[(dist_frac > 1500) & (dist_frac <= 3500)] = 2
    v_frac[(dist_frac > 3500) & (dist_frac <= 8000)] = 1

    # Reglas DEM (Elevación sobre nivel del mar en metros)
    v_dem[capas["dem"] <= 5] = 3       
    v_dem[(capas["dem"] > 5) & (capas["dem"] <= 15)] = 2 
    v_dem[(capas["dem"] > 15) & (capas["dem"] <= 30)] = 1

    # Reglas Suelo
    v_suelo = np.clip(capas["suelo"], 0, 3)

    # Reglas Clima (Calculado matemáticamente por terciles históricos)
    precip_valid = capas["precip"][mascara & (capas["precip"] > 0)]
    if len(precip_valid) > 0:
        p33, p66 = np.percentile(precip_valid, 33), np.percentile(precip_valid, 66)
        v_precip[capas["precip"] <= p33] = 1
        v_precip[(capas["precip"] > p33) & (capas["precip"] <= p66)] = 2
        v_precip[capas["precip"] > p66] = 3

    print("4. Inferencia (Álgebra de Mapas)...")
    # Ponderación del terreno
    riesgo_base = (v_suelo * 0.25) + (v_dem * 0.25) + (v_precip * 0.25) + (v_frac * 0.25)
    
    # REGLA OR: El cenote dicta el riesgo máximo absoluto
    riesgo_total = np.maximum(riesgo_base, v_cenotes)

    # REGLA IMPACTO HUMANO
    riesgo_total = np.where(capas["impacto"] == 3, riesgo_total + 0.5, riesgo_total)

    print("5. Defuzzificación...")
    categorias = np.full_like(riesgo_total, fill_value=-1, dtype=np.int16)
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
    ax.set_title("Vulnerabilidad Kárstica (Sistema Experto - Unidades Corregidas)", fontsize=16, fontweight='bold')
    ax.axis('off')
    
    plt.savefig(ruta_imagen_final, dpi=300, bbox_inches='tight', facecolor='white')
    plt.close()

    print(f"\n¡Éxito! Revisa la imagen final: {ruta_imagen_final}")

if __name__ == "__main__":
    ejecutar_sistema_experto()