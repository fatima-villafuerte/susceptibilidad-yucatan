import os
import glob
import matplotlib.pyplot as plt
from PIL import Image

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_mensuales = os.path.join(base_dir, r"Datos\02_Procesados\vulnerabilidad_mensual")
ruta_salida_panel = os.path.join(dir_mensuales, "panel_vulnerabilidad_12_meses.png")

pngs = sorted(glob.glob(os.path.join(dir_mensuales, "*.png")))

if len(pngs) >= 12:
    fig, axes = plt.subplots(3, 4, figsize=(20, 15))
    axes = axes.flatten()
    
    nombres = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", 
               "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]

    for i, ruta_img in enumerate(pngs[:12]):
        img = Image.open(ruta_img)
        axes[i].imshow(img)
        axes[i].set_title(f"{i+1:02d}. {nombres[i]}", fontsize=14, fontweight='bold')
        axes[i].axis('off')

    plt.suptitle("Evolución Mensual de la Vulnerabilidad Kárstica en la Península de Yucatán (Modelo Adaptativo ML+GA)", 
                 fontsize=18, fontweight='bold', y=0.98)
    plt.tight_layout()
    plt.savefig(ruta_salida_panel, dpi=300, bbox_inches='tight', facecolor='white')
    plt.close()

    print(f"¡Panel comparativo 4x3 generado con éxito en: {ruta_salida_panel}")