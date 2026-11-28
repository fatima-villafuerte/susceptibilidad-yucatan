import os
import rasterio
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from mpl_toolkits.axes_grid1 import make_axes_locatable
import warnings

warnings.filterwarnings("ignore")

base_dir = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima"
dir_procesados = os.path.join(base_dir, r"Datos\02_Procesados")
dir_salida = os.path.join(base_dir, r"Datos\03_Resultados_Insumos")

os.makedirs(dir_salida, exist_ok=True)

# Diccionario con [Ruta, Nombre del Colormap, Título para el PNG]
archivos_insumos = {
    "DEM_Elevacion": [
        os.path.join(base_dir, r"Datos\01_Crudos\inegi_dem\31_Yucatán_r15m_v4.tif"),
        "terrain", "Elevación del Terreno (msnm)"
    ],
    "Cenotes_Distancia": [
        os.path.join(dir_procesados, "distancia_cenotes.tif"),
        "Blues_r", "Distancia a Cenotes (metros)"
    ],
    "Fracturas_Densidad": [
        os.path.join(dir_procesados, "densidad_fracturas.tif"),
        "Reds", "Influencia de Fracturas y Lineamientos"
    ],
    "Suelo_Edafologia": [
        os.path.join(dir_procesados, "suelo_categorizado.tif"),
        ListedColormap(['#d9d9d9', '#fdae61', '#d7191c']), "Tipos de Suelo (Nivel de Permeabilidad)"
    ],
    "Precipitacion_Clima": [
        os.path.join(base_dir, r"Datos\01_Crudos\clima_anual\precip_2026.tif"),
        "YlGnBu", "Precipitación Acumulada Anual (Ej. 2026)"
    ]
}

# Paleta incrustada para el TIF de Suelo en QGIS
colormap_suelo_tif = {
    1: (217, 217, 217, 255),  # Baja permeabilidad
    2: (253, 174, 97, 255),   # Media permeabilidad
    3: (215, 25, 28, 255)     # Alta permeabilidad (Leptosoles)
}

def generar_insumos_individuales():
    print(f"Directorio de salida: {dir_salida}")
    
    # Obtener máscara maestra
    ruta_dem = archivos_insumos["DEM_Elevacion"][0]
    with rasterio.open(ruta_dem) as src_dem:
        dem_data = src_dem.read(1)
        meta_base = src_dem.meta.copy()
        mascara = dem_data > -500

    for clave, (ruta, cmap, titulo) in archivos_insumos.items():
        if not os.path.exists(ruta):
            print(f" [!] Omitiendo {clave}: Archivo no encontrado en {ruta}")
            continue
            
        print(f"\nProcesando: {titulo}...")
        with rasterio.open(ruta) as src:
            data = src.read(1).astype(np.float32)

        # ---------------------------------------------------------
        # 1. EXPORTAR EL RASTER (.TIF) PARA QGIS
        # ---------------------------------------------------------
        data_limpia = np.where(mascara, data, -9999.0)
        ruta_tif = os.path.join(dir_salida, f"Insumo_{clave}.tif")
        
        if clave == "Suelo_Edafologia":
            meta_base.update(dtype=rasterio.int16, nodata=-1)
            data_tif = np.where(mascara, data, -1).astype(np.int16)
            with rasterio.open(ruta_tif, 'w', **meta_base) as out:
                out.write(data_tif, 1)
                out.write_colormap(1, colormap_suelo_tif)
        else:
            meta_base.update(dtype=rasterio.float32, nodata=-9999.0)
            with rasterio.open(ruta_tif, 'w', **meta_base) as out:
                out.write(data_limpia, 1)
        
        print(f"  -> TIF generado: Insumo_{clave}.tif")

        # ---------------------------------------------------------
        # 2. EXPORTAR LA IMAGEN (.PNG) DE ALTA CALIDAD
        # ---------------------------------------------------------
        ruta_png = os.path.join(dir_salida, f"Insumo_{clave}.png")
        
        fig, ax = plt.subplots(figsize=(10, 8))
        plot_data = np.ma.masked_where(~mascara, data)
        
        # Ajustar límites de color para ignorar valores anómalos
        vmin, vmax = None, None
        if clave != "Suelo_Edafologia":
            validos = plot_data.compressed()
            if len(validos) > 0:
                vmin, vmax = np.percentile(validos, 2), np.percentile(validos, 98)

        im = ax.imshow(plot_data, cmap=cmap, vmin=vmin, vmax=vmax)
        ax.set_title(titulo, fontsize=15, fontweight='bold', pad=15)
        ax.axis('off')

        # Agregar barra de color proporcional
        if clave != "Suelo_Edafologia":
            divider = make_axes_locatable(ax)
            cax = divider.append_axes("right", size="3%", pad=0.1)
            cbar = fig.colorbar(im, cax=cax)
            cbar.ax.tick_params(labelsize=10)

        plt.savefig(ruta_png, dpi=300, bbox_inches='tight', facecolor='white')
        plt.close()
        print(f"  -> PNG generado: Insumo_{clave}.png")

    print(f"\n¡Listo! Todos los insumos exportados en: {dir_salida}")

if __name__ == "__main__":
    generar_insumos_individuales()