import geopandas as gpd
import fiona

# Habilitar soporte para leer KML
fiona.drvsupport.supported_drivers['KML'] = 'rw'
fiona.drvsupport.supported_drivers['kml'] = 'rw'

ruta_geo = r"C:\Users\DELL\Documents\Maestría\Tesis Fatima\Datos\01_Crudos\geologia\Geologia_SGM.kml"

print("--- INICIANDO DIAGNÓSTICO DEL KML DE GEOLOGÍA ---\n")

try:
    gdf_g = gpd.read_file(ruta_geo, driver='KML')
    
    print(f"1. Columnas detectadas: {list(gdf_g.columns)}")
    print(f"2. Sistema de coordenadas original (CRS): {gdf_g.crs}")
    print(f"3. Número total de polígonos (registros): {len(gdf_g)}\n")
    
    print("--- MUESTRA DE LOS PRIMEROS 5 REGISTROS ---")
    # Quitamos la columna geometry temporalmente solo para imprimir la tabla limpia en consola
    df_imprimir = gdf_g.drop(columns=['geometry']).head()
    print(df_imprimir.to_string())
    
    print("\n--- VALORES ÚNICOS POR COLUMNA ---")
    for col in gdf_g.columns:
        if col != 'geometry':
            unicos = gdf_g[col].dropna().unique()
            print(f"-> Columna '{col}' (Mostrando max 10 valores únicos):")
            print(f"   {unicos[:10]}\n")
            
except Exception as e:
    print(f"Error al leer el archivo KML: {e}")