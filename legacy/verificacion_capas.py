import geopandas as gpd
gdf = gpd.read_file(r"C:\Users\DELL\Documents\Maestría\Tesis Fatima\Datos\01_Crudos\uso de suelo\conjunto_de_datos\USOP_FOR_1M.shp")

# Veamos qué texto guardan estas columnas
print("CLASE_FOR:", gdf['CLASE_FOR'].unique()[:5])
print("COND_VEG:", gdf['COND_VEG'].unique()[:5])
print("PRODUCTO:", gdf['PRODUCTO'].unique()[:5])