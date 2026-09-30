import os
import numpy as np
import rasterio
from sklearn.cluster import KMeans
from sklearn.preprocessing import MinMaxScaler
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\02_Procesados")

# Definir el orden exacto de las capas a ingresar al modelo
archivos_capas = [
    os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif"), # 1. Profundidad Freática (DEM)
    os.path.join(dir_procesados, "distancia_cenotes.tif"),                       # 2. Geomorfología Kárstica
    os.path.join(dir_procesados, "suelo_categorizado.tif"),                      # 3. Suelo (Atenuación)
    os.path.join(dir_procesados, "densidad_fracturas.tif"),                      # 4. Geología (Fracturas)
    os.path.join(dir_procesados, "impacto_antropico.tif"),                       # 5. Uso de Suelo (Impacto)
    os.path.join(dir_procesados, "clima_precip_historica.tif")                   # 6. Precipitación (Recarga)
]

ruta_mapa_final = os.path.join(dir_procesados, "vulnerabilidad_opcionC_kmeans.tif")

def ejecutar_modelo_clustering():
    print("1. Apilando capas ráster y construyendo la Matriz de Rasgos (Feature Matrix)...")
    
    matrices = []
    meta = None
    forma_original = None
    
    for ruta in archivos_capas:
        if not os.path.exists(ruta):
            print(f"Error: Falta la capa {os.path.basename(ruta)}")
            return
            
        with rasterio.open(ruta) as src:
            # Guardamos los metadatos de la primera capa para exportar el mapa al final
            if meta is None:
                meta = src.meta.copy()
                forma_original = (src.height, src.width)
                
            # Leer datos y aplanar la matriz 2D a un vector 1D
            datos = src.read(1).astype(np.float32)
            matrices.append(datos.flatten())

    # X es nuestra tabla gigante: filas=píxeles, columnas=variables
    X = np.column_stack(matrices)
    print(f"   -> Matriz construida: {X.shape[0]} píxeles x {X.shape[1]} variables.")

    print("2. Limpieza de datos (Manejo de valores nulos o fuera de rango)...")
    # Identificar píxeles que están fuera del estado de Yucatán (NoData)
    # Asumimos que si el DEM tiene valores atípicos negativos grandes (ej. -9999), es NoData
    mascara_validos = (X[:, 0] > -500) & (X[:, 1] > -9999) & (X[:, 5] > -9999)
    X_validos = X[mascara_validos]
    
    print(f"   -> Píxeles válidos a procesar: {X_validos.shape[0]}")

    print("3. Normalización Min-Max (0 a 1)...")
    scaler = MinMaxScaler()
    X_escalado = scaler.fit_transform(X_validos)

    print("4. Ejecutando Algoritmo K-Means (Machine Learning No Supervisado)...")
    print("   Buscando 4 clústeres (Vulnerabilidad: Baja, Media, Alta, Extrema)...")
    
    # K-Means agrupa el territorio basándose en las 6 variables simultáneamente
    kmeans = KMeans(n_clusters=4, random_state=42, n_init=10)
    etiquetas = kmeans.fit_predict(X_escalado)
    
    print("5. Reconstruyendo el mapa de vulnerabilidad espacial...")
    # Crear un mapa vacío y llenarlo solo donde hay datos válidos
    mapa_vulnerabilidad = np.full(X.shape[0], fill_value=-1, dtype=np.int16)
    mapa_vulnerabilidad[mascara_validos] = etiquetas
    
    # Devolver la forma 1D a la cuadrícula original 2D (height x width)
    mapa_vulnerabilidad_2d = mapa_vulnerabilidad.reshape(forma_original)

    print("6. Exportando el resultado a TIF...")
    meta.update(dtype=rasterio.int16, count=1, nodata=-1)
    
    with rasterio.open(ruta_mapa_final, 'w', **meta) as out:
        out.write(mapa_vulnerabilidad_2d, 1)

    print(f"\n¡Éxito! Línea base generada: {ruta_mapa_final}")
    print("Nota: Abre este archivo en QGIS y aplícale una rampa de color discreta.")

if __name__ == "__main__":
    ejecutar_modelo_clustering()