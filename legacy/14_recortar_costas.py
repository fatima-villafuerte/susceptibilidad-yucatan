import os
import rasterio
import numpy as np
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\02_Procesados")
ruta_dem = os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif")

tifs_a_limpiar = [
    "distancia_cenotes.tif",
    "densidad_fracturas.tif",
    "clima_precip_historica.tif",
    "impacto_antropico.tif",
    "suelo_categorizado.tif"
]

def recortar_costas():
    print("1. Analizando el DEM para extraer la máscara de tierra firme...")
    with rasterio.open(ruta_dem) as src_dem:
        dem = src_dem.read(1)
        mascara = (dem > -500)

    for archivo in tifs_a_limpiar:
        ruta = os.path.join(dir_procesados, archivo)
        if not os.path.exists(ruta):
            continue
            
        print(f"2. Recortando el océano en: {archivo}...")
        with rasterio.open(ruta) as src:
            meta = src.meta.copy()
            # SOLUCIÓN: Forzar conversión a float32 para que el -9999 quepa sin problemas
            data = src.read(1).astype(np.float32) 
            
        data_limpia = np.where(mascara, data, -9999.0)
        
        meta.update(dtype=rasterio.float32, nodata=-9999.0)
        with rasterio.open(ruta, 'w', **meta) as out:
            out.write(data_limpia, 1)

    print("\n¡Todas las capas han sido recortadas con la silueta de Yucatán!")

if __name__ == "__main__":
    recortar_costas()