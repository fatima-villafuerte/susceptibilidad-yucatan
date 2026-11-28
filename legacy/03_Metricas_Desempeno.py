import os
import glob
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
import matplotlib.pyplot as plt
import seaborn as sns
from sklearn.metrics import confusion_matrix, ConfusionMatrixDisplay, accuracy_score, precision_score, recall_score, f1_score, roc_auc_score
import warnings

warnings.filterwarnings("ignore")

# ==========================================
# 1. RUTAS
# ==========================================
base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_excel = os.path.join(base_dir, "Datos_Limpios_Yucatan.xlsx")
ruta_mapas = os.path.join(base_dir, "Resultados_Modelos_Fijos")

ruta_salida = os.path.join(base_dir, "Metricas_Formales")
os.makedirs(ruta_salida, exist_ok=True)

# ==========================================
# 2. PREPARACIÓN DE DATOS
# ==========================================
print("1. Cargando datos reales de calidad del agua...")
df_sitios = pd.read_excel(ruta_excel, sheet_name='SITIOS')
df_resultados = pd.read_excel(ruta_excel, sheet_name='RESULTADOS')
df_calidad = pd.merge(df_resultados, df_sitios, on='CLAVE SITIO', how='inner')

df_calidad['N_NO3'] = pd.to_numeric(df_calidad['N_NO3'], errors='coerce')
df_calidad = df_calidad[['CLAVE SITIO', 'Año', 'LATITUD', 'LONGITUD', 'N_NO3']].dropna()

umbral_contaminacion = df_calidad['N_NO3'].median()
print(f"   -> Umbral de contaminación (N_NO3): {umbral_contaminacion:.2f} mg/L")

# ==========================================
# 3. EXTRACCIÓN Y CÁLCULO DE MÉTRICAS
# ==========================================
archivos_tif = sorted(glob.glob(os.path.join(ruta_mapas, "Mapa_*.tif")))
resultados_globales = []

for tif in archivos_tif:
    nombre = os.path.basename(tif)
    try:
        year = int(nombre.split('_')[1].split('.')[0])
    except:
        continue

    df_year = df_calidad[df_calidad['Año'] == year].copy()
    if len(df_year) < 10:
        continue

    with rasterio.open(tif) as src:
        crs_raster = src.crs
        gdf_pozos = gpd.GeoDataFrame(df_year, geometry=gpd.points_from_xy(df_year['LONGITUD'], df_year['LATITUD']), crs="EPSG:4326").to_crs(crs_raster)
        coords = [(geom.x, geom.y) for geom in gdf_pozos.geometry]
        gdf_pozos['Prediccion_Mapa'] = [val[0] for val in src.sample(coords)]

    gdf_pozos = gdf_pozos[gdf_pozos['Prediccion_Mapa'] >= 0]
    if len(gdf_pozos) == 0: continue

    y_true = (gdf_pozos['N_NO3'] >= umbral_contaminacion).astype(int)
    y_pred = (gdf_pozos['Prediccion_Mapa'] >= 2).astype(int)
    y_scores = gdf_pozos['Prediccion_Mapa'] / 3.0

    # ---------------------------------------------------------
    # FIGURAS NUEVAS: MATRICES DE CONFUSIÓN COMPARATIVAS (2013 y 2020)
    # ---------------------------------------------------------
    if year in [2013, 2020]:
        cm = confusion_matrix(y_true, y_pred)
        disp = ConfusionMatrixDisplay(confusion_matrix=cm, display_labels=['Limpio (0)', 'Riesgo (1)'])
        fig, ax = plt.subplots(figsize=(4.5, 4))
        disp.plot(ax=ax, cmap='Blues', colorbar=False)
        ax.set_title(f'Matriz de Confusión - Año {year}', fontweight='bold')
        plt.tight_layout()
        plt.savefig(os.path.join(ruta_salida, f"Matriz_Confusion_{year}.png"), dpi=300)
        plt.close()

    try:
        acc = accuracy_score(y_true, y_pred)
        prec = precision_score(y_true, y_pred, zero_division=0)
        rec = recall_score(y_true, y_pred, zero_division=0)
        f1 = f1_score(y_true, y_pred, zero_division=0)
        roc_auc = roc_auc_score(y_true, y_scores) if len(np.unique(y_true)) > 1 else np.nan

        resultados_globales.append({
            'Año': year, 'Pozos': len(y_true), 'Accuracy': acc,
            'Precision': prec, 'Recall (Sensibilidad)': rec,
            'F1-Score': f1, 'ROC-AUC': roc_auc
        })
    except Exception as e:
        print(f"   [{year}] Error: {e}")

# ==========================================
# 4. EXPORTAR REPORTE Y GRÁFICA
# ==========================================
df_metricas = pd.DataFrame(resultados_globales)
df_metricas.to_csv(os.path.join(ruta_salida, "Reporte_Metricas_Desempeno.csv"), index=False)

sns.set_theme(style="whitegrid")
fig, ax = plt.subplots(figsize=(10, 6))
df_plot = df_metricas.dropna(subset=['ROC-AUC'])

ax.plot(df_plot['Año'], df_plot['Recall (Sensibilidad)'], marker='o', color='red', label='Sensibilidad (Tasa de Detección)', linewidth=2)
ax.plot(df_plot['Año'], df_plot['ROC-AUC'], marker='s', color='blue', label='ROC-AUC (Capacidad Discriminatoria)', linewidth=2, linestyle='--')
ax.plot(df_plot['Año'], df_plot['F1-Score'], marker='^', color='green', label='F1-Score (Equilibrio global)', linewidth=2)

ax.set_title('Métricas de Desempeño del Modelo de Susceptibilidad Kárstica', fontsize=14, fontweight='bold')
ax.set_xlabel('Año de Evaluación', fontsize=12)
ax.set_ylabel('Valor de la Métrica (0 a 1)', fontsize=12)
ax.set_ylim(0, 1.1)
ax.legend(loc='lower left')
plt.xticks(df_plot['Año'], rotation=45)
plt.tight_layout()

plt.savefig(os.path.join(ruta_salida, "Grafica_Metricas_Desempeno.png"), dpi=300)
print("Proceso finalizado. Gráficas y reporte creados.")