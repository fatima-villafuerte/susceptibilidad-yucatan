import os
import glob
import geopandas as gpd
import rasterio
from rasterio.features import rasterize
import numpy as np
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
ruta_raster_referencia = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")
ruta_salida = os.path.join(base_dir, r"Datos\02_Procesados\suelo_categorizado.tif")

def buscar_archivo_shp(directorio_base):
    print("Buscando el archivo de Edafología (.shp)...")
    patron = os.path.join(directorio_base, "Datos", "01_Crudos", "**", "cdv_edaf_esc_250k_serie II_cont_nac.shp")
    resultados = glob.glob(patron, recursive=True)
    return resultados[0] if resultados else None

def rasterizar_suelo_inegi():
    ruta_shape = buscar_archivo_shp(base_dir)
    if not ruta_shape:
        print("ERROR: No se encontró el archivo cdv_edaf_esc_250k_serie II_cont_nac.shp")
        return

    print(f"1. Leyendo Shapefile de Edafología...")
    gdf = gpd.read_file(ruta_shape)

    columna_suelo = 'GRUPO1' if 'GRUPO1' in gdf.columns else 'CLAVE_WRB'
    print(f"2. Evaluando vulnerabilidad según diccionarios INEGI (Columna {columna_suelo})...")

    def clasificar_vulnerabilidad(codigo):
        if not isinstance(codigo, str): return 1
        cod = codigo.upper()
        # EXTREMA (3): Leptosoles (Roca a <25cm), Arenosoles
        if 'LP' in cod or 'AR' in cod: return 3
        # ALTA (2): Cambisoles, Fluvisoles, Phaeozem, Chernozem
        elif 'CM' in cod or 'FL' in cod or 'PH' in cod or 'CH' in cod: return 2
        # BAJA/MEDIA (1): Vertisoles, Luvisoles, Acrisoles, Gleysoles, Nitisoles
        elif 'VR' in cod or 'LV' in cod or 'AC' in cod or 'GL' in cod or 'NT' in cod: return 1
        else: return 2

    gdf['vulnerabilidad'] = gdf[columna_suelo].apply(clasificar_vulnerabilidad)

    print("3. Validando proyección cartográfica...")
    # SOLUCIÓN AL ERROR: INEGI usa Cónica Conforme de Lambert (EPSG:6372)
    if gdf.crs is None:
        print("   -> El archivo no tiene CRS. Asignando EPSG:6372 (LCC México)...")
        gdf.set_crs(epsg=6372, inplace=True)

    with rasterio.open(ruta_raster_referencia) as ref:
        meta = ref.meta.copy()
        transform = ref.transform
        width, height = ref.width, ref.height
        
        print(f"   -> Reproyectando polígonos al CRS del DEM ({ref.crs})...")
        gdf = gdf.to_crs(ref.crs)

        print("4. Rasterizando polígonos...")
        shapes = ((geom, value) for geom, value in zip(gdf.geometry, gdf['vulnerabilidad']))
        raster_suelo = rasterize(
            shapes=shapes,
            out_shape=(height, width),
            transform=transform,
            fill=-1,
            dtype=rasterio.int16
        )

        print("5. Exportando TIF...")
        meta.update(dtype=rasterio.int16, count=1, nodata=-1)
        with rasterio.open(ruta_salida, 'w', **meta) as out:
            out.write(raster_suelo, 1)

    print(f"¡Listo! Suelo guardado en: {ruta_salida}")

if __name__ == "__main__":
    rasterizar_suelo_inegi()