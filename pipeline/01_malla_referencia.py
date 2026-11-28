"""
01 · Malla de referencia (100 m, EPSG:6372) + municipios + DEM.

Todo lo demás se alinea a esta malla, así se acaban los desajustes entre capas.

Salidas (Datos/02_Procesados/00_malla):
  mascara.tif          1 = dentro de Yucatán
  municipios_id.tif    id entero del municipio por celda
  municipios.gpkg      municipios (id, cvegeo, nombre) en EPSG:6372
  dem_m.tif            elevación media por celda (m)
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
import numpy as np
import geopandas as gpd
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin

import config as C
import utils_geo as U


def encontrar_municipios():
    if C.ENTRADAS["municipios"] and C.ENTRADAS["municipios"].exists():
        return C.ENTRADAS["municipios"]
    for patron in ["*31mun*.shp", "*mun*.shp", "*municipio*.shp", "*mun*.gpkg"]:
        hallados = U.buscar(C.CRUDOS, patron)
        if hallados:
            return hallados[0]
    return None


def columna(gdf, candidatos):
    cols = {c.upper(): c for c in gdf.columns}
    for cand in candidatos:
        if cand in cols:
            return cols[cand]
    return None


def main():
    C.asegurar_carpetas()
    ruta_mun = encontrar_municipios()
    if ruta_mun is None:
        raise SystemExit(
            "[!] No encontré el shapefile de municipios.\n"
            "    Descarga el Marco Geoestadístico de INEGI (31_yucatan -> conjunto_de_datos/31mun.shp)\n"
            "    y colócalo en Datos/01_Crudos/marco_geoestadistico/ o define ENTRADAS['municipios'].")
    print(f"1. Municipios: {ruta_mun}")
    mun, crs_txt = U.leer_vector(ruta_mun)
    print(f"   CRS: {crs_txt} · {len(mun)} polígonos")

    c_ent = columna(mun, ["CVE_ENT", "CVEENT", "ENTIDAD"])
    if c_ent is not None and mun[c_ent].astype(str).nunique() > 1:
        mun = mun[mun[c_ent].astype(str).str.zfill(2) == C.CLAVE_ENTIDAD]
    c_geo = columna(mun, ["CVEGEO", "CVE_GEO"])
    c_mun = columna(mun, ["CVE_MUN", "CVEMUN"])
    c_nom = columna(mun, ["NOMGEO", "NOM_MUN", "NOMBRE", "NOM_GEO"])
    if c_geo is None:
        mun["CVEGEO"] = C.CLAVE_ENTIDAD + mun[c_mun].astype(str).str.zfill(3) if c_mun else \
            [f"{C.CLAVE_ENTIDAD}{i:03d}" for i in range(1, len(mun) + 1)]
        c_geo = "CVEGEO"
    mun = mun.to_crs(C.CRS_TRABAJO)
    mun["geometry"] = mun.geometry.make_valid()
    mun = mun.dissolve(by=c_geo, as_index=False)
    mun = gpd.GeoDataFrame({
        "id": np.arange(1, len(mun) + 1, dtype=np.int32),
        "cvegeo": mun[c_geo].astype(str).values,
        "nombre": mun[c_nom].astype(str).values if c_nom else mun[c_geo].astype(str).values,
        "geometry": mun.geometry.values,
    }, crs=C.CRS_TRABAJO).sort_values("cvegeo").reset_index(drop=True)
    mun["id"] = np.arange(1, len(mun) + 1, dtype=np.int32)
    mun["area_km2"] = mun.area / 1e6
    print(f"   {len(mun)} municipios de Yucatán · {mun.area_km2.sum():,.0f} km²")

    print("2. Construyendo malla de 100 m...")
    res = C.RESOLUCION
    minx, miny, maxx, maxy = mun.total_bounds
    minx, miny = np.floor(minx / res) * res, np.floor(miny / res) * res
    maxx, maxy = np.ceil(maxx / res) * res, np.ceil(maxy / res) * res
    ancho, alto = int((maxx - minx) / res), int((maxy - miny) / res)
    transform = from_origin(minx, maxy, res, res)
    print(f"   {ancho} x {alto} celdas ({ancho * alto / 1e6:.1f} M)")

    ids = rasterize(zip(mun.geometry, mun["id"]), out_shape=(alto, ancho),
                    transform=transform, fill=0, dtype="uint16")
    mascara = (ids > 0).astype("uint8")

    perfil = {"driver": "GTiff", "width": ancho, "height": alto, "count": 1,
              "crs": C.CRS_TRABAJO, "transform": transform, "compress": "deflate",
              "tiled": True, "blockxsize": 256, "blockysize": 256}
    with rasterio.open(C.MALLA / "mascara.tif", "w", dtype="uint8", nodata=0, **perfil) as d:
        d.write(mascara, 1)
    with rasterio.open(C.MALLA / "municipios_id.tif", "w", dtype="uint16", nodata=0, **perfil) as d:
        d.write(ids, 1)
    mun.to_file(C.MALLA / "municipios.gpkg", driver="GPKG")

    print("3. Remuestreando DEM 15 m -> 100 m (promedio)...")
    malla = U.cargar_malla()
    dem = U.remuestrear_a_malla(C.ENTRADAS["dem"], malla, "average",
                                validos=lambda a: (a > -500) & (a < 5000))
    # Celdas costeras sin DEM: rellenar con el vecino válido más cercano
    from scipy.ndimage import distance_transform_edt
    faltan = malla["mascara"] & ~np.isfinite(dem)
    if faltan.any():
        _, (ri, ci) = distance_transform_edt(~np.isfinite(dem), return_indices=True)
        dem[faltan] = dem[ri[faltan], ci[faltan]]
        print(f"   {faltan.sum():,} celdas costeras rellenadas con el vecino más cercano")
    U.guardar_tif(C.MALLA / "dem_m.tif", dem, malla, descripcion="Elevación media (m)")
    v = dem[malla["mascara"]]
    print(f"   DEM: min {np.nanmin(v):.1f} m · mediana {np.nanmedian(v):.1f} m · max {np.nanmax(v):.1f} m")
    print("\nListo. Malla en", C.MALLA)


if __name__ == "__main__":
    main()
