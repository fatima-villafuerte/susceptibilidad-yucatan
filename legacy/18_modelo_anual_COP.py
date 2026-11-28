import os
import numpy as np
import rasterio
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\02_Procesados")
ruta_precip_anual = os.path.join(base_dir, r"Datos\01_Crudos\clima_mensual\precip_anual.tif") # Usaremos el acumulado o promedio anual

archivos = {
    "dem": os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif"),
    "cenotes": os.path.join(dir_procesados, "distancia_cenotes.tif"),
    "suelo": os.path.join(dir_procesados, "suelo_categorizado.tif"),
    "fracturas": os.path.join(dir_procesados, "densidad_fracturas.tif"),
    "precip": os.path.join(dir_procesados, "clima_precip_historica.tif") # Puedes sustituir por precip_anual.tif si lo generaste
}

ruta_mapa_final = os.path.join(dir_procesados, "vulnerabilidad_Metodo_COP.tif")
ruta_imagen_final = os.path.join(dir_procesados, "mapa_vulnerabilidad_Metodo_COP.png")

def ejecutar_metodo_cop():
    print("1. Cargando capas para el Método COP...")
    capas = {}
    meta = None
    for nombre, ruta in archivos.items():
        with rasterio.open(ruta) as src:
            if meta is None:
                meta = src.meta.copy()
            capas[nombre] = src.read(1).astype(np.float32)

    mascara = capas["dem"] > -500

    print("2. Calculando Factor C (Concentración de Flujo)...")
    # En el método COP, la presencia de sumideros (cenotes) y fracturas reduce la protección
    # Escala invertida: Más cerca = Valores COP más bajos (Menor protección = Mayor Vulnerabilidad)
    dist_cenotes = np.where(capas["cenotes"] < 0, 10000, capas["cenotes"])
    dist_frac = np.where(capas["fracturas"] < 0, 10000, capas["fracturas"])
    
    # Si está a menos de 1km de un cenote/fractura, factor C es cercano a 0 (muy vulnerable)
    factor_c = np.clip(np.minimum(dist_cenotes, dist_frac) / 5000.0, 0.1, 1.0)

    print("3. Calculando Factor O (Overlying Layers - Capas Suprayacentes)...")
    # Evalúa el Suelo y la zona no saturada (DEM como proxy de profundidad freática)
    # Suelos Leptosoles (3) ofrecen protección casi nula (0.2). Vertisoles (1) ofrecen protección alta (1.0)
    proteccion_suelo = np.where(capas["suelo"] == 3, 0.2, 
                       np.where(capas["suelo"] == 2, 0.5, 1.0))
    
    # DEM: Menor elevación = menos roca para filtrar = menor protección
    proteccion_dem = np.clip(capas["dem"] / 30.0, 0.2, 1.0)
    
    factor_o = proteccion_suelo * proteccion_dem

    print("4. Calculando Factor P (Precipitación)...")
    # Más lluvia = menor protección (COP más bajo)
    precip = np.where(capas["precip"] < 0, 0, capas["precip"])
    p_max = np.percentile(precip[mascara & (precip > 0)], 95)
    factor_p = 1.0 - np.clip(precip / (p_max + 0.1), 0.1, 0.9)

    print("5. Calculando Índice COP Final...")
    # Índice COP = C * O * P (Valores bajos indican EXTREMA vulnerabilidad)
    indice_cop = factor_c * factor_o * factor_p

    print("6. Clasificando en las 4 categorías para comparación...")
    valores_cop = indice_cop[mascara]
    
    # Para comparar con los otros modelos, invertimos el índice COP a nuestra escala (0 a 3)
    q25, q50, q75 = np.percentile(valores_cop, [25, 50, 75])

    vulnerabilidad = np.full_like(indice_cop, fill_value=-1, dtype=np.int16)
    # Valores COP altos = Muy protegido = Vulnerabilidad Baja (0)
    vulnerabilidad[mascara & (indice_cop >= q75)] = 0         
    vulnerabilidad[mascara & (indice_cop < q75) & (indice_cop >= q50)] = 1  
    vulnerabilidad[mascara & (indice_cop < q50) & (indice_cop >= q25)] = 2  
    # Valores COP bajos = Poca protección = Vulnerabilidad Extrema (3)
    vulnerabilidad[mascara & (indice_cop < q25)] = 3        

    print("7. Exportando TIF y PNG...")
    meta.update(dtype=rasterio.int16, count=1, nodata=-1)
    with rasterio.open(ruta_mapa_final, 'w', **meta) as out:
        out.write(vulnerabilidad, 1)

    fig, ax = plt.subplots(figsize=(12, 10))
    cmap = ListedColormap(['#2b83ba', '#abdda4', '#fdae61', '#d7191c'])
    cmap.set_bad(color='white') 
    
    plot_data = np.ma.masked_where(~mascara, vulnerabilidad)
    ax.imshow(plot_data, cmap=cmap, vmin=0, vmax=3)
    ax.set_title("Vulnerabilidad Kárstica (Método Índice COP Internacional)", fontsize=16, fontweight='bold')
    ax.axis('off')
    
    plt.savefig(ruta_imagen_final, dpi=300, bbox_inches='tight', facecolor='white')
    plt.close()

    print(f"\n¡Éxito! Cuarto método generado en: {ruta_imagen_final}")

if __name__ == "__main__":
    ejecutar_metodo_cop()