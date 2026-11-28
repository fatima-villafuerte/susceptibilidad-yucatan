import os
import rasterio
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\02_Procesados")

# Archivos base (tomamos el clima de un año de ejemplo, ej. 2026)
archivos = {
    "Elevación (DEM)": os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif"),
    "Distancia a Cenotes": os.path.join(dir_procesados, "distancia_cenotes.tif"),
    "Edafología (Suelo)": os.path.join(dir_procesados, "suelo_categorizado.tif"),
    "Densidad de Fracturas": os.path.join(dir_procesados, "densidad_fracturas.tif"),
    "Precipitación (Ej. 2026)": os.path.join(base_dir, r"Datos\01_Crudos\clima_anual\precip_2026.tif")
}

ruta_salida = os.path.join(dir_procesados, "panel_capas_base.png")

def generar_muestras_capas():
    print("Generando panel de alta calidad de las capas base...")
    
    fig, axes = plt.subplots(2, 3, figsize=(18, 10))
    axes = axes.flatten()
    
    # Extraer la máscara del DEM para limpiar los fondos
    with rasterio.open(archivos["Elevación (DEM)"]) as src:
        mascara = src.read(1) > -500

    cmaps = {
        "Elevación (DEM)": "terrain",
        "Distancia a Cenotes": "Blues_r",
        "Edafología (Suelo)": ListedColormap(['#d9d9d9', '#fdae61', '#d7191c']), # Colores categóricos
        "Densidad de Fracturas": "Reds",
        "Precipitación (Ej. 2026)": "YlGnBu"
    }

    for i, (titulo, ruta) in enumerate(archivos.items()):
        if not os.path.exists(ruta):
            print(f"Omitiendo {titulo}, archivo no encontrado.")
            axes[i].axis('off')
            continue
            
        with rasterio.open(ruta) as src:
            data = src.read(1).astype(np.float32)
            
        # Limpiar NoData y aplicar máscara
        data = np.where(data < -500, np.nan, data)
        plot_data = np.ma.masked_where(~mascara, data)

        im = axes[i].imshow(plot_data, cmap=cmaps[titulo])
        axes[i].set_title(titulo, fontsize=14, fontweight='bold')
        axes[i].axis('off')
        
        # Agregar barra de color (excepto al suelo que es categórico)
        if titulo != "Edafología (Suelo)":
            fig.colorbar(im, ax=axes[i], fraction=0.03, pad=0.04)

    # Ocultar el 6to panel vacío
    axes[5].axis('off')
    
    plt.suptitle("Insumos Espaciales para Modelos de Vulnerabilidad Kárstica", fontsize=20, fontweight='bold', y=0.98)
    plt.tight_layout()
    plt.savefig(ruta_salida, dpi=300, bbox_inches='tight', facecolor='white')
    plt.close()

    print(f"¡Éxito! Panel guardado en: {ruta_salida}")

if __name__ == "__main__":
    generar_muestras_capas()