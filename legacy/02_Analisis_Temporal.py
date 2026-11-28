import os
import glob
import rasterio
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns

# Rutas de tus resultados
base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_resultados = os.path.join(base_dir, "Resultados_Modelos_Fijos")
archivos_tif = sorted(glob.glob(os.path.join(ruta_resultados, "*.tif")))

# Resolución del píxel de INEGI (15m x 15m). Area de 1 pixel = 225 m2 = 0.000225 km2
area_pixel_km2 = 15 * 15 / 1000000 

resultados_anuales = []

print("Analizando mapas anuales generados...")
for tif in archivos_tif:
    nombre = os.path.basename(tif)
    # Extraer el año del nombre del archivo (asumiendo formato Mapa_Calibrado_2012.tif o Mapa_Teorico_2010.tif)
    try:
        año = int(nombre.split('_')[-1].split('.')[0])
        tipo = "Calibrado" if "Calibrado" in nombre else "Teórico"
    except:
        continue

    with rasterio.open(tif) as src:
        data = src.read(1)
        # Excluir el mar/nodata (-1)
        tierra_firme = data[data >= 0]
        
        # Contar píxeles por categoría
        cat_0 = np.sum(tierra_firme == 0) # Baja
        cat_1 = np.sum(tierra_firme == 1) # Media
        cat_2 = np.sum(tierra_firme == 2) # Alta
        cat_3 = np.sum(tierra_firme == 3) # Extrema
        
        total_pixeles = len(tierra_firme)
        
        resultados_anuales.append({
            'Año': año,
            'Tipo Modelo': tipo,
            'Baja (%)': (cat_0 / total_pixeles) * 100,
            'Media (%)': (cat_1 / total_pixeles) * 100,
            'Alta (%)': (cat_2 / total_pixeles) * 100,
            'Extrema (%)': (cat_3 / total_pixeles) * 100
        })

# Crear DataFrame y ordenar por año
df_analisis = pd.DataFrame(resultados_anuales).sort_values('Año')
df_analisis.to_csv(os.path.join(ruta_resultados, "Metricas_Evolucion_Temporal.csv"), index=False)

print("\nResumen de Evolución Temporal:")
print(df_analisis.to_string(index=False))

# ==========================================
# GRAFICACIÓN: EVOLUCIÓN TEMPORAL
# ==========================================
sns.set_theme(style="whitegrid")
fig, ax = plt.subplots(figsize=(12, 6))

años = df_analisis['Año']
baja = df_analisis['Baja (%)']
media = df_analisis['Media (%)']
alta = df_analisis['Alta (%)']
extrema = df_analisis['Extrema (%)']

ax.plot(años, baja, marker='o', color='#00B050', label='Baja Susceptibilidad', linewidth=2)
ax.plot(años, media, marker='o', color='#FFFF00', label='Media Susceptibilidad', linewidth=2, markeredgecolor='gray')
ax.plot(años, alta, marker='o', color='#FF9900', label='Alta Susceptibilidad', linewidth=2)
ax.plot(años, extrema, marker='o', color='#FF0000', label='Extrema Susceptibilidad', linewidth=2)

ax.set_title('Evolución de la Susceptibilidad Kárstica en Yucatán a través de los Años', fontsize=16, fontweight='bold')
ax.set_xlabel('Año', fontsize=12)
ax.set_ylabel('Área del Estado (%)', fontsize=12)
ax.legend(title="Nivel", bbox_to_anchor=(1.05, 1), loc='upper left')
plt.xticks(años, rotation=45)
plt.tight_layout()

ruta_grafica = os.path.join(ruta_resultados, "Evolucion_Temporal_Susceptibilidad.png")
plt.savefig(ruta_grafica, dpi=300)
print(f"\nGráfica exportada exitosamente en: {ruta_grafica}")