import os
import numpy as np
import rasterio
import matplotlib.pyplot as plt
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\02_Procesados")

archivos = {
    "Elevación (DEM)": os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif"),
    "Suelo": os.path.join(dir_procesados, "suelo_categorizado.tif"),
    "Precipitación": os.path.join(dir_procesados, "clima_precip_historica.tif"),
    "Distancia a Cenotes": os.path.join(dir_procesados, "distancia_cenotes.tif")
}

ruta_diagnostico = os.path.join(dir_procesados, "diagnostico_capas_base.png")

def visualizar_capas_individuales():
    fig, axes = plt.subplots(2, 2, figsize=(15, 12))
    axes = axes.flatten()
    
    for i, (titulo, ruta) in enumerate(archivos.items()):
        with rasterio.open(ruta) as src:
            datos = src.read(1).astype(np.float32)
            
            # Enmascarar NoData (Asumimos -500 para DEM y negativos para el resto)
            if "DEM" in titulo:
                mascara = datos > -500
            else:
                mascara = datos != -9999
                
            datos_limpios = np.ma.masked_where(~mascara, datos)
            
            # Graficar
            im = axes[i].imshow(datos_limpios, cmap='viridis')
            axes[i].set_title(titulo, fontsize=14, fontweight='bold')
            axes[i].axis('off')
            fig.colorbar(im, ax=axes[i], fraction=0.046, pad=0.04)

    plt.tight_layout()
    plt.savefig(ruta_diagnostico, dpi=300, facecolor='white')
    plt.close()
    
    print(f"¡Diagnóstico generado! Revisa la imagen en: {ruta_diagnostico}")

if __name__ == "__main__":
    visualizar_capas_individuales()