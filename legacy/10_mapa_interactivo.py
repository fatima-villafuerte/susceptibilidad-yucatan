import os
import rasterio
from rasterio.warp import calculate_default_transform, reproject, Resampling
import numpy as np
import folium
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
import warnings

warnings.filterwarnings("ignore")

# 1. Ignorar temporalmente el PROJ de PostgreSQL para evitar tu error de consola
if "PROJ_LIB" in os.environ:
    del os.environ["PROJ_LIB"]

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_tif = os.path.join(base_dir, r"Datos\02_Procesados\vulnerabilidad_opcionC_kmeans.tif")
ruta_html = os.path.join(base_dir, r"Datos\02_Procesados\mapa_interactivo.html")

def crear_mapa_html():
    print("1. Leyendo el mapa de vulnerabilidad...")
    with rasterio.open(ruta_tif) as src:
        # Folium (y la web en general) requiere coordenadas globales WGS84 (EPSG:4326)
        # Necesitamos reproyectar el TIF en memoria antes de mandarlo al HTML
        transform, width, height = calculate_default_transform(
            src.crs, 'EPSG:4326', src.width, src.height, *src.bounds)
        
        datos_reproyectados = np.empty((height, width), dtype=np.int16)
        
        reproject(
            source=rasterio.band(src, 1),
            destination=datos_reproyectados,
            src_transform=src.transform,
            src_crs=src.crs,
            dst_transform=transform,
            dst_crs='EPSG:4326',
            resampling=Resampling.nearest
        )
        bounds = src.bounds

    print("2. Aplicando colores y transparencia (quitando el mar)...")
    # Identificar las esquinas (Bounding Box) para decirle al HTML dónde colocar la imagen
    min_lon, min_lat, max_lon, max_lat = transform * (0, height) + transform * (width, 0)
    
    # 0=Baja, 1=Media, 2=Alta, 3=Extrema. -1=NoData
    colores_hex = ['#2b83ba', '#abdda4', '#fdae61', '#d7191c']
    cmap = ListedColormap(colores_hex)
    
    # Convertir la matriz de categorías (0-3) a una imagen de colores RGBA (con canal de transparencia)
    # 1. Normalizar datos entre 0 y 1 para el mapa de color
    datos_norm = np.where(datos_reproyectados == -1, np.nan, datos_reproyectados) / 3.0
    imagen_rgba = cmap(datos_norm)
    
    # 2. Hacer totalmente transparentes los píxeles sin datos (el mar)
    imagen_rgba[datos_reproyectados == -1, 3] = 0.0 
    
    # Reducir la transparencia general al 60% para poder ver las ciudades de fondo
    imagen_rgba[datos_reproyectados != -1, 3] = 0.6 

    print("3. Construyendo el lienzo HTML con Folium...")
    # Centrar el mapa en Yucatán
    centro_lat = (min_lat + max_lat) / 2
    centro_lon = (min_lon + max_lon) / 2
    
    m = folium.Map(location=[centro_lat, centro_lon], zoom_start=8, control_scale=True)
    
    # Añadir diferentes mapas de fondo
    folium.TileLayer('cartodbpositron', name="Mapa Claro").add_to(m)
    folium.TileLayer(
        tiles='https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
        attr='Esri',
        name='Satélite (Esri)',
        overlay=False,
        control=True
    ).add_to(m)

    # Añadir nuestra capa de vulnerabilidad
    folium.raster_layers.ImageOverlay(
        image=imagen_rgba,
        bounds=[[min_lat, min_lon], [max_lat, max_lon]],
        opacity=1.0, # La transparencia ya se la dimos al canal Alpha del RGBA
        name="Vulnerabilidad K-Means (Opción C)",
    ).add_to(m)

    # Añadir control para prender/apagar capas
    folium.LayerControl().add_to(m)

    print("4. Guardando archivo web...")
    m.save(ruta_html)
    print(f"\n¡Éxito! Haz doble clic en el siguiente archivo para abrirlo en tu navegador web:\n{ruta_html}")

if __name__ == "__main__":
    crear_mapa_html()