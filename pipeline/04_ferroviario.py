"""
04 · Capa ferroviaria nacional -> Yucatán (capa nueva).

Como no hay metadatos, el script primero DOCUMENTA cada shapefile
(geometría, CRS, campos, valores de ejemplo) y luego:
  1. Repara/asigna CRS, reproyecta a EPSG:6372.
  2. Recorta al polígono del estado (no al rectángulo).
  3. Calcula longitud de vía por municipio.
  4. Genera distancia a la vía (m) y un factor opcional de presión ferroviaria.
  5. Exporta GeoJSON (EPSG:4326, simplificado) para la web.

Salidas:
  Datos/02_Procesados/ferroviario/<capa>_yucatan.gpkg
  Datos/02_Procesados/ferroviario/ferroviario_distancia_m.tif
  Datos/04_Resultados/reportes/ferroviario_metadatos.md   <- tus "metadatos"
  Datos/04_Resultados/reportes/ferroviario_por_municipio.csv
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
import sys

import numpy as np
import pandas as pd
import geopandas as gpd
from scipy.ndimage import distance_transform_edt

import config as C
import utils_geo as U

CFG = C.FERROVIARIO
TIPO = {"LineString": "lineas", "MultiLineString": "lineas", "Point": "puntos",
        "MultiPoint": "puntos", "Polygon": "poligonos", "MultiPolygon": "poligonos"}


def describir(nombre, gdf, crs_txt, md):
    md.append(f"## {nombre}\n")
    md.append(f"- Registros leídos (recuadro de Yucatán): {len(gdf):,}")
    md.append(f"- Geometría: {', '.join(gdf.geom_type.value_counts().index)}")
    md.append(f"- CRS: {crs_txt}")
    b = gdf.to_crs(4326).total_bounds
    md.append(f"- Extensión (lon/lat): {b[0]:.3f}, {b[1]:.3f} — {b[2]:.3f}, {b[3]:.3f}\n")
    md.append("| Campo | Tipo | Únicos | Ejemplos |\n|---|---|---|---|")
    for col in gdf.columns.drop("geometry"):
        s = gdf[col]
        ej = ", ".join(map(str, s.dropna().astype(str).value_counts().index[:5]))
        md.append(f"| {col} | {s.dtype} | {s.nunique()} | {ej[:120]} |")
    md.append("")


def campos_web(gdf, max_unicos=80):
    """Campos que vale la pena mostrar en la web (texto con pocos valores o nombres)."""
    keep = []
    for col in gdf.columns.drop("geometry"):
        n = U.sin_acentos(col)
        if any(k in n for k in ["nom", "tipo", "estat", "status", "oper", "concesion",
                                "linea", "via", "clase", "jurisd", "condic", "escala"]):
            keep.append(col)
        elif U.es_texto(gdf[col]) and gdf[col].nunique() <= max_unicos:
            keep.append(col)
    return keep[:8]


def main():
    C.asegurar_carpetas()
    d = C.ENTRADAS["ferroviario_dir"]
    archivos = U.buscar(d, "*.shp")
    if not archivos:
        sys.exit(f"[!] No hay .shp en {d}")
    print(f"1. {len(archivos)} shapefiles en {d}")

    malla = U.cargar_malla()
    estado = U.poligono_estado()
    mun = gpd.read_file(C.MALLA / "municipios.gpkg")

    md = ["# Capa ferroviaria — documentación generada automáticamente\n",
          f"Origen: `{d}`\n", "Recorte: polígono del estado de Yucatán (Marco Geoestadístico INEGI).\n"]
    capas, longitudes = [], []
    largo_total = np.zeros(malla["shape"], np.float32)

    for shp in archivos:
        try:
            g, crs_txt = U.leer_vector(shp, mask=estado.buffer(1000))
        except Exception as e:
            print(f"   [x] {shp.name}: {e}")
            continue
        describir(shp.stem, g, crs_txt, md)
        g = g.to_crs(C.CRS_TRABAJO)
        g["geometry"] = g.geometry.make_valid()
        g = gpd.clip(g, estado)
        g = g[~g.geometry.is_empty]
        print(f"   {shp.stem}: {len(g):,} elementos en Yucatán · {crs_txt}")
        md.append(f"**En Yucatán: {len(g):,} elementos.**\n")
        if g.empty:
            continue

        tipo = TIPO.get(g.geom_type.mode().iloc[0], "otros")
        nombre = U.sin_acentos(shp.stem).replace(" ", "_")
        es_via = shp.stem.lower() == CFG["capa_vias"].lower()
        if es_via and CFG["filtro_vias"]:
            antes = len(g)
            for campo, valores in CFG["filtro_vias"].items():
                g = g[g[campo].astype(str).str.upper().isin([v.upper() for v in valores])]
            print(f"      filtro {CFG['filtro_vias']}: {len(g)} de {antes} tramos")
            md.append(f"Filtro aplicado: `{CFG['filtro_vias']}` → {len(g)} tramos.\n")
        g.to_file(C.FERRO / f"{nombre}_yucatan.gpkg", driver="GPKG")

        cols = campos_web(g)
        web = g[cols + ["geometry"]].copy()
        if tipo == "lineas":
            web["geometry"] = web.geometry.simplify(CFG["simplificar_m"])
            web["longitud_km"] = (g.length / 1000).round(3)
        if tipo == "lineas" and es_via:
            largo_total += U.rasterizar_longitud(g.explode(index_parts=False).geometry.values,
                                                 malla["transform"], malla["shape"])
            inter = gpd.overlay(g[["geometry"]], mun[["cvegeo", "nombre", "geometry"]],
                                how="intersection", keep_geom_type=True)
            inter["km"] = inter.length / 1000
            inter["capa"] = nombre
            longitudes.append(inter.groupby(["cvegeo", "nombre", "capa"], as_index=False).km.sum())
        for c in web.columns.drop("geometry"):
            if U.es_texto(web[c]):
                web[c] = web[c].astype(str).replace({"None": "", "nan": ""})
        web.to_crs(4326).to_file(C.FERRO / f"{nombre}_yucatan.geojson", driver="GeoJSON",
                                 COORDINATE_PRECISION=5)
        capas.append({"id": nombre, "nombre": shp.stem, "tipo": tipo, "n": int(len(g)), "campos": cols,
                      "archivo": f"{nombre}_yucatan.geojson", "es_via": es_via,
                      "visible": shp.stem in CFG["visibles_web"]})

    (C.REPORTES / "ferroviario_metadatos.md").write_text("\n".join(md), encoding="utf-8")
    U.guardar_json(C.FERRO / "capas_ferroviarias.json", capas)

    if not any(c["es_via"] for c in capas):
        print(f"[!] No encontré la capa de vías '{CFG['capa_vias']}' en Yucatán; revisa config.FERROVIARIO['capa_vias'].")
    if longitudes:
        df = pd.concat(longitudes).round(3)
        df.to_csv(C.REPORTES / "ferroviario_por_municipio.csv", index=False, encoding="utf-8-sig")
        print("\n   Km de vía por municipio (top 10):")
        print(df.groupby("nombre").km.sum().sort_values(ascending=False).head(10).round(1).to_string())

        U.guardar_tif(C.FERRO / "ferroviario_longitud_m.tif", largo_total, malla, nodata=None,
                      descripcion="Metros de vía por celda")
        dist = distance_transform_edt(largo_total == 0).astype(np.float32) * malla["res"]
        dist[~malla["mascara"]] = np.nan
        U.guardar_tif(C.FERRO / "ferroviario_distancia_m.tif", dist, malla, descripcion="Distancia a vía férrea (m)")
        f = np.exp(-dist / CFG["lambda_distancia_m"]).astype(np.float32)
        U.guardar_tif(C.FACTORES / "f_ferroviario.tif", f, malla, descripcion="Presión ferroviaria 0-1 (opcional)")

    print(f"\nListo. Documentación de la capa en {C.REPORTES / 'ferroviario_metadatos.md'}")


if __name__ == "__main__":
    main()
