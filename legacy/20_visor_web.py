import streamlit as st
import os
import glob
from PIL import Image

st.set_page_config(page_title="Vulnerabilidad Kárstica Yucatán", layout="wide")

st.title("🗺️ Sistema de Soporte de Decisiones: Vulnerabilidad Kárstica")
st.markdown("Plataforma interactiva para la comparación de métodos heurísticos y de Inteligencia Artificial.")

# Menú lateral
st.sidebar.header("Filtros del Modelo")
base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima\Datos\02_Procesados\Modelos_Anuales"

if not os.path.exists(base_dir):
    st.error("No se encontraron los resultados. Ejecuta primero el script 19.")
    st.stop()

# Lista de modelos generados
modelos = sorted([d for d in os.listdir(base_dir) if os.path.isdir(os.path.join(base_dir, d))])
modelo_sel = st.sidebar.selectbox("1. Selecciona el Modelo Metodológico", modelos)

# Leer años disponibles según las imágenes PNG generadas
ruta_modelo = os.path.join(base_dir, modelo_sel)
archivos_png = sorted(glob.glob(os.path.join(ruta_modelo, "*.png")))
años = sorted(list(set([os.path.basename(f).split('_')[-1].split('.')[0] for f in archivos_png])))

if not años:
    st.warning("Aún no hay mapas generados para este modelo.")
    st.stop()

año_sel = st.sidebar.select_slider("2. Selecciona el Año Climático", options=años)

# Diseño principal de 2 columnas
col1, col2 = st.columns([3, 1])

with col1:
    # Buscar y mostrar la imagen correspondiente
    img_path = next((f for f in archivos_png if año_sel in f), None)
    if img_path:
        img = Image.open(img_path)
        st.image(img, use_container_width=True)

with col2:
    st.markdown("### Simbología Ponderada")
    st.markdown("🟢 **Baja (0):** Zonas de alta protección freática y baja recarga.")
    st.markdown("🟡 **Media (1):** Vulnerabilidad moderada, sujeta a lluvias extremas.")
    st.markdown("🟠 **Alta (2):** Zonas de precaución con conectividad secundaria.")
    st.markdown("🔴 **Extrema (3):** Contacto directo y rápido con el acuífero kárstico (anillo de cenotes, fracturas, suelo desnudo).")
    
    st.markdown("---")
    st.info("💡 **Integración GIS:** Los archivos `.tif` generados en el backend ya contienen esta paleta incrustada nativamente. Al arrastrarlos a QGIS o ArcGIS, conservarán automáticamente los umbrales de color y los valores de clasificación estadística.")