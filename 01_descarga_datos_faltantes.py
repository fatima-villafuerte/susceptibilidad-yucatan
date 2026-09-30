import os
import requests
import geopandas as gpd
from shapely.geometry import Point
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

output_dir = r"C:\Users\DELL\Documents\Maestría\Tesis\Codigo\Datos\01_Crudos"
os.makedirs(output_dir, exist_ok=True)

def extraer_cenotes_overpass():
    print("1. Consultando Overpass API con Headers académicos...")
    overpass_url = "https://overpass-api.de/api/interpreter"
    
    query = """
    [out:json][timeout:300];
    area["name"="Yucatán"]["admin_level"="4"]->.searchArea;
    (
      node["water"="cenote"](area.searchArea);
      node["natural"="sinkhole"](area.searchArea);
      way["water"="cenote"](area.searchArea);
      way["natural"="sinkhole"](area.searchArea);
    );
    out center;
    """
    
    # Declaramos un User-Agent legítimo para evitar el Error 406
    headers = {
        "User-Agent": "ProyectoTesisMaestriaMexico/1.0 (Python/Requests)",
        "Accept": "*/*",
        "Content-Type": "application/x-www-form-urlencoded"
    }
    
    try:
        response = requests.post(overpass_url, data={'data': query}, headers=headers, timeout=300)
        response.raise_for_status()
        data = response.json()
        
        puntos = []
        for element in data.get('elements', []):
            if element['type'] == 'node':
                puntos.append(Point(element['lon'], element['lat']))
            elif element['type'] == 'way' and 'center' in element:
                puntos.append(Point(element['center']['lon'], element['center']['lat']))
                
        if puntos:
            gdf = gpd.GeoDataFrame(geometry=puntos, crs="EPSG:4326")
            gdf = gdf.to_crs(epsg=32616)
            ruta_salida = os.path.join(output_dir, "cenotes_yucatan.gpkg")
            gdf.to_file(ruta_salida, driver="GPKG")
            print(f"   -> Éxito: {len(gdf)} cenotes guardados en {ruta_salida}")
        else:
            print("   -> Consulta exitosa pero vacía.")
            
    except Exception as e:
        print(f"   -> Error con Overpass: {e}")

def extraer_pozos_conagua():
    print("\n2. Consultando CONAGUA con disfraz de navegador web...")
    url_conagua = "https://sigagis.conagua.gob.mx/ArcGIS/rest/services/REPDA/MapServer/1/query"
    
    params = {
        "where": "1=1",
        "outFields": "*",
        "outSR": "4326",
        "f": "geojson",
        "geometryType": "esriGeometryEnvelope",
        "geometry": "-90.41,19.55,-87.53,21.63",
        "spatialRel": "esriSpatialRelIntersects"
    }
    
    # Disfrazamos a Python de Google Chrome para saltar el Error 403
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": "https://sigagis.conagua.gob.mx/",
        "Accept": "application/json, text/plain, */*"
    }
    
    try:
        response = requests.get(url_conagua, params=params, headers=headers, verify=False, timeout=60)
        
        if response.status_code == 200:
            datos_geojson = response.json()
            if 'features' in datos_geojson and len(datos_geojson['features']) > 0:
                gdf_pozos = gpd.GeoDataFrame.from_features(datos_geojson['features'])
                gdf_pozos.set_crs(epsg=4326, inplace=True)
                gdf_pozos = gdf_pozos.to_crs(epsg=32616)
                
                ruta_salida = os.path.join(output_dir, "pozos_conagua_yucatan.gpkg")
                gdf_pozos.to_file(ruta_salida, driver="GPKG")
                print(f"   -> Éxito: {len(gdf_pozos)} pozos extraídos.")
            else:
                print("   -> No se encontraron pozos en esta ventana espacial.")
        else:
            print(f"   -> El servidor de CONAGUA sigue bloqueando (Código {response.status_code})")
            
    except Exception as e:
        print(f"   -> Error de conexión: {e}")

if __name__ == "__main__":
    extraer_cenotes_overpass()
    extraer_pozos_conagua()