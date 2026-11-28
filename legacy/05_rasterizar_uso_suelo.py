import os
import glob
import geopandas as gpd
import pandas as pd
import rasterio
from rasterio.features import rasterize
import warnings

warnings.filterwarnings("ignore", category=UserWarning)

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_raster_referencia = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
ruta_salida = os.path.join(base_dir, r"Datos\02_Procesados\impacto_antropico.tif")

def buscar_archivos(nombres_base, directorio_base):
    print("Buscando shapefiles de uso de suelo en tu disco...")
    archivos_encontrados = []
    for nombre in nombres_base:
        patron = os.path.join(directorio_base, "**", f"*{nombre}*.shp")
        resultados = glob.glob(patron, recursive=True)
        if resultados:
            archivos_encontrados.append(resultados[0])
            print(f"   -> Encontrado: {os.path.basename(resultados[0])}")
    return archivos_encontrados

def procesar_uso_suelo():
    # Buscamos los archivos que mencionaste tener
    nombres_busqueda = ['USOP_AGR', 'USOP_PEC', 'USOP_FOR'] 
    rutas_uso_suelo = buscar_archivos(nombres_busqueda, base_dir)
    
    if not rutas_uso_suelo:
        print("Error: No encontré los archivos de uso de suelo (USOP_AGR, USOP_PEC, etc.)")
        return

    print("1. Cargando y fusionando shapefiles de Uso de Suelo...")
    geometrias = []
    
    # Cargamos cada archivo y le asignamos un peso de impacto (vulnerabilidad al acuífero)
    for ruta in rutas_uso_suelo:
        gdf = gpd.read_file(ruta)
        
        # Asignar peso (3 = Alto impacto/extracción, 1 = Bajo impacto)
        if 'AGR' in ruta.upper():
            peso = 3 # Agrícola (Alto uso de agua y agroquímicos)
        elif 'PEC' in ruta.upper():
            peso = 3 # Pecuario (Alta contaminación y extracción)
        else:
            peso = 1 # Forestal/Vegetación (Protección natural)
            
        gdf['vuln_num'] = peso
        geometrias.append(gdf[['geometry', 'vuln_num']])
    
    # Unir todos los shapefiles en uno solo
    uso_total = gpd.GeoDataFrame(pd.concat(geometrias, ignore_index=True))

    print("2. Validando el Sistema de Coordenadas Original (CRS)...")
    if uso_total.crs is None:
        uso_total.set_crs(epsg=6372, inplace=True) # Asumimos proyección INEGI por defecto

    print("3. Abriendo el DEM como molde...")
    with rasterio.open(ruta_raster_referencia) as ref:
        meta = ref.meta.copy()
        transform = ref.transform
        width = ref.width
        height = ref.height
        crs_ref = ref.crs

    print("4. Reproyectando polígonos al DEM...")
    uso_total = uso_total.to_crs(crs_ref)

    print("5. Rasterizando (Convirtiendo polígonos a píxeles)...")
    geom_y_valores = ((geom, valor) for geom, valor in zip(uso_total.geometry, uso_total['vuln_num']))
    
    imagen_rasterizada = rasterize(
        shapes=geom_y_valores,
        out_shape=(height, width),
        transform=transform,
        fill=0, # Zonas sin datos tendrán valor 0
        dtype=rasterio.uint8
    )

    print("6. Exportando el mapa de impacto antrópico...")
    os.makedirs(os.path.dirname(ruta_salida), exist_ok=True)
    meta.update(dtype=rasterio.uint8, count=1, nodata=0)
    with rasterio.open(ruta_salida, 'w', **meta) as out:
        out.write(imagen_rasterizada, 1)
        
    print(f"¡Éxito! Matriz de uso de suelo guardada en {ruta_salida}")

if __name__ == "__main__":
    procesar_uso_suelo()