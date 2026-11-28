import os
import glob
import geopandas as gpd
import rasterio
from rasterio.features import rasterize
import numpy as np
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_shp = os.path.join(base_dir, r"Datos\01_Crudos\uso de suelo\conjunto_de_datos")
dir_salida = os.path.join(base_dir, r"Datos\03_Mapas_Crudos")
os.makedirs(dir_salida, exist_ok=True)

ruta_dem = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
ruta_tif_salida = os.path.join(dir_salida, "uso_suelo_antropogenico.tif")

# Palabras clave para identificar zonas antropogénicas (impacto humano)
KEYWORDS_ANTRO = ['agricultura', 'urbano', 'urbana', 'asentamiento', 'pastizal', 'cultivado', 'acui', 'poblacion']

def preparar_uso_suelo():
    print(f"--- PREPARANDO CAPA DE USO DE SUELO ANTROPOGÉNICO ---")
    
    # 1. Cargar DEM para alinear coordenadas y tamaño de píxel
    print("1. Cargando DEM base...")
    with rasterio.open(ruta_dem) as src:
        dem_crs = src.crs
        dem_transform = src.transform
        dem_shape = src.shape
        dem_meta = src.meta.copy()
        mascara = src.read(1) > -500

    # 2. Buscar el Shapefile principal de Uso de Suelo
    archivos_shp = glob.glob(os.path.join(dir_shp, "*.shp"))
    if not archivos_shp:
        print("[!] No se encontraron archivos .shp en la ruta indicada.")
        return

    # Buscar el shapefile de polígonos más grande (suele ser la capa principal)
    mejor_shp = None
    max_filas = 0
    for shp in archivos_shp:
        try:
            gdf_temp = gpd.read_file(shp, rows=10) # Leer solo 10 filas para probar
            if gdf_temp.geom_type[0] in ['Polygon', 'MultiPolygon']:
                # Leer completo para ver tamaño
                gdf_full = gpd.read_file(shp)
                if len(gdf_full) > max_filas:
                    max_filas = len(gdf_full)
                    mejor_shp = shp
        except:
            continue

    if not mejor_shp:
        print("[!] No se detectó un shapefile de polígonos válido.")
        return

    print(f"2. Shapefile principal detectado: {os.path.basename(mejor_shp)}")
    gdf = gpd.read_file(mejor_shp)

    # 3. Asegurar CRS y reparar geometrías
    print("3. Reproyectando y limpiando topología...")
    if gdf.crs is None:
        gdf.set_crs(epsg=6372, inplace=True) # Asumimos EPSG INEGI si viene vacío
    gdf = gdf.to_crs(dem_crs)
    gdf['geometry'] = gdf.geometry.make_valid()
    gdf = gdf[gdf.is_valid & ~gdf.is_empty]

    # 4. Clasificar Uso de Suelo (Antropogénico = 1, Natural = 0)
    print("4. Clasificando zonas antropogénicas vs naturales...")
    
    # Buscar qué columna de texto tiene la descripción
    col_desc = None
    for col in gdf.columns:
        if gdf[col].dtype == 'object' and col.upper() not in ['GEOMETRY', 'CVE_UNION']:
            # Revisar si hay descripciones largas
            if gdf[col].astype(str).str.len().mean() > 5:
                col_desc = col
                break
    
    if not col_desc:
        # Fallback a la primera columna de texto
        col_desc = gdf.select_dtypes(include=['object']).columns[0]

    print(f"   -> Usando columna '{col_desc}' para clasificar.")
    
    # Crear columna binaria basada en las palabras clave
    def es_antropogenico(texto):
        if not isinstance(texto, str): return 0
        texto = texto.lower()
        return 1 if any(kw in texto for kw in KEYWORDS_ANTRO) else 0

    gdf['impacto_humano'] = gdf[col_desc].apply(es_antropogenico)

    # 5. Rasterizar
    print("5. Rasterizando al formato del DEM...")
    geoms = [(geom, val) for geom, val in zip(gdf.geometry, gdf['impacto_humano'])]
    
    raster = rasterize(shapes=geoms, out_shape=dem_shape, transform=dem_transform, fill=0, dtype='int16')
    
    # Aplicar la máscara de Yucatán (mar/afuera = -1)
    raster = np.where(mascara, raster, -1)

    # 6. Guardar TIF
    dem_meta.update(dtype=rasterio.int16, nodata=-1, count=1)
    with rasterio.open(ruta_tif_salida, 'w', **dem_meta) as out:
        out.write(raster, 1)

    print(f"\n¡ÉXITO! Capa generada en: {ruta_tif_salida}")
    print("-> Ya puedes ejecutar el archivo 19_modelos_anuales_consolidados.py")

if __name__ == "__main__":
    preparar_uso_suelo()