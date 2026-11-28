"""
03 · Fracturas recalibradas: densidad lineal real (km/km²) + distancia.

Problemas que corrige (00_procesar_fracturas, 22c, y la función dentro de 01):
  * Había 3 versiones distintas: una binaria (presencia), una de distancia y otra
    que tomaba CUALQUIER .shp con 'lg' en el nombre dentro de 01_Crudos, sin
    filtrar contactos geológicos (y que ahora también atraparía otras capas).
  * CRS asumido distinto en cada script (4326 en uno, 6372 en otro).
  * Distancia normalizada en píxeles (dependía de la resolución) y llamada
    "densidad" sin serlo.
  * Recorte con el rectángulo del DEM: las fracturas justo fuera del estado no
    contaban (efecto borde).

Ahora:
  1. Lee solo Datos/01_Crudos/Fracturas/**/*lg.shp, reporta atributos.
  2. Filtra por palabras clave configurables (incluir / excluir).
  3. Usa fracturas hasta 10 km fuera del estado.
  4. Densidad = longitud de fracturas dentro de un radio de 2.5 km / área (km/km²).
  5. Distancia euclidiana en metros a la fractura más cercana.
  6. Factor 0-1 = 0.5·densidad_normalizada + 0.5·exp(-distancia/3 km).

Salidas en Datos/02_Procesados/fracturas/
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
import sys

import numpy as np
import pandas as pd
import geopandas as gpd
from scipy.ndimage import distance_transform_edt
from affine import Affine

import config as C
import utils_geo as U

CFG = C.FRACTURAS


def reporte_atributos(gdfs):
    filas = []
    for nombre, g in gdfs:
        for col in U.columnas_texto(g):
            vc = g[col].astype(str).value_counts()
            if 1 < len(vc) <= 60:
                for val, n in vc.items():
                    filas.append({"archivo": nombre, "columna": col, "valor": val, "n": n})
    df = pd.DataFrame(filas)
    df.to_csv(C.REPORTES / "fracturas_atributos.csv", index=False, encoding="utf-8-sig")
    return df


def cobertura(archivos_lg):
    """Qué parte del estado cubren las cartas (con los polígonos *pg.shp de cada una).

    Si falta una carta, esa zona sale SIN fracturas y su vulnerabilidad se
    subestima: hay que saberlo antes de interpretar el mapa.
    """
    import shapely
    estado = U.poligono_estado()
    area_estado = estado.area.iloc[0]
    huellas = []
    for lg in archivos_lg:
        pg = lg.with_name(lg.name[:-6] + "pg.shp")
        try:
            g, _ = U.leer_vector(pg if pg.exists() else lg)
            g = g.to_crs(C.CRS_TRABAJO)
            huellas.append(g.union_all().envelope if not pg.exists() else g.union_all())
        except Exception as e:
            print(f"   [!] no pude leer la huella de {lg.name}: {e}")
    if not huellas:
        return
    cubierto = shapely.union_all(huellas).buffer(500).intersection(estado.geometry.iloc[0])
    pct = cubierto.area / area_estado * 100
    print(f"   cobertura de las cartas sobre Yucatán: {pct:.1f} %")
    if pct < 97:
        mun = gpd.read_file(C.MALLA / "municipios.gpkg")
        mun["pct_sin_carta"] = 100 - mun.geometry.intersection(cubierto).area / mun.area * 100
        faltan = mun[mun.pct_sin_carta > 20].sort_values("pct_sin_carta", ascending=False)
        faltan[["cvegeo", "nombre", "pct_sin_carta"]].round(1).to_csv(
            C.REPORTES / "fracturas_municipios_sin_carta.csv", index=False, encoding="utf-8-sig")
        print(f"   [!] {len(faltan)} municipios con >20 % fuera de las cartas (ver fracturas_municipios_sin_carta.csv).")
        print("       Ahí la densidad de fracturas será 0 por falta de datos, no por ausencia de fracturas.")
        print("       Descarga las cartas faltantes (INEGI Geología 1:250 000) y colócalas en Fracturas/.")
        gpd.GeoDataFrame(geometry=[cubierto], crs=C.CRS_TRABAJO).to_file(C.FRACT / "cobertura_cartas.gpkg", driver="GPKG")


def main():
    C.asegurar_carpetas()
    malla = U.cargar_malla()
    res = malla["res"]

    archivos = U.buscar(C.ENTRADAS["fracturas_dir"], CFG["patron_shp"])
    if not archivos:
        sys.exit(f"[!] No hay {CFG['patron_shp']} en {C.ENTRADAS['fracturas_dir']}")
    # misma carta en dos carpetas -> se usa una sola vez
    unicos = {}
    for a in archivos:
        unicos.setdefault(a.stem.lower(), a)
    if len(unicos) < len(archivos):
        print(f"   [!] {len(archivos) - len(unicos)} cartas duplicadas ignoradas")
    archivos = list(unicos.values())
    print(f"1. {len(archivos)} cartas geológicas: {', '.join(a.stem[:-2].upper() for a in archivos)}")
    cobertura(archivos)

    gdfs = []
    for shp in archivos:
        g, crs_txt = U.leer_vector(shp)
        g = g[g.geom_type.isin(["LineString", "MultiLineString"])]
        if g.empty:
            continue
        print(f"   {shp.parent.parent.name}/{shp.name}: {len(g)} líneas · {crs_txt}")
        gdfs.append((shp.name, g.to_crs(C.CRS_TRABAJO)))
    atributos = reporte_atributos(gdfs)

    todas = gpd.GeoDataFrame(pd.concat([g for _, g in gdfs], ignore_index=True), crs=C.CRS_TRABAJO)
    txt_cols = U.columnas_texto(todas)
    if not txt_cols:
        print("[!] Las líneas no tienen atributos de texto: se usarán TODAS como fracturas.")
        todas["_t"] = "fractura"
        txt_cols = ["_t"]
    texto = todas[txt_cols].astype(str).apply(lambda s: s.map(U.sin_acentos)).agg(" ".join, axis=1)
    inc = texto.str.contains("|".join(CFG["incluir"]))
    exc = texto.str.contains("|".join(CFG["excluir"])) if CFG["excluir"] else False
    fract = todas[inc & ~exc].copy()
    print(f"2. Filtro: {len(fract):,} de {len(todas):,} líneas son fallas/fracturas")
    if fract.empty:
        print("[!] Ninguna línea coincide. Valores encontrados (ver reportes/fracturas_atributos.csv):")
        print(atributos.groupby(["columna", "valor"]).n.sum().sort_values(ascending=False).head(30).to_string())
        sys.exit("    Ajusta config.FRACTURAS['incluir'] con los valores correctos.")

    zona = U.poligono_estado(buffer_m=CFG["buffer_m"])
    fract = gpd.clip(fract, zona)
    fract = fract.explode(index_parts=False)
    fract = fract[fract.geom_type == "LineString"]
    print(f"   {len(fract):,} segmentos en Yucatán + {CFG['buffer_m'] / 1000:.0f} km · "
          f"{fract.length.sum() / 1000:,.0f} km de traza")

    # Malla ampliada para no perder fracturas del borde en la densidad
    pad = int(np.ceil(max(CFG["buffer_m"], CFG["radio_densidad_m"]) / res))
    t = malla["transform"]
    t_pad = Affine(t.a, 0, t.c - pad * res, 0, t.e, t.f + pad * res)
    shape_pad = (malla["shape"][0] + 2 * pad, malla["shape"][1] + 2 * pad)

    print("3. Longitud por celda y densidad lineal...")
    largo = U.rasterizar_longitud(fract.geometry.values, t_pad, shape_pad)
    dens = U.densidad_lineal(largo, res, CFG["radio_densidad_m"])
    dist = distance_transform_edt(largo == 0).astype(np.float32) * res

    sl = (slice(pad, pad + malla["shape"][0]), slice(pad, pad + malla["shape"][1]))
    largo, dens, dist = largo[sl], dens[sl], dist[sl]
    m = malla["mascara"]
    for a in (dens, dist):
        a[~m] = np.nan
    largo[~m] = 0

    dens_n, rango = U.norm_pct(dens, 0, 98)
    f = CFG["peso_densidad"] * dens_n + (1 - CFG["peso_densidad"]) * np.exp(-dist / CFG["lambda_distancia_m"])
    f[~m] = np.nan

    U.guardar_tif(C.FRACT / "fracturas_densidad_km_km2.tif", dens, malla, descripcion="Densidad de fracturas (km/km²)")
    U.guardar_tif(C.FRACT / "fracturas_distancia_m.tif", dist, malla, descripcion="Distancia a fractura (m)")
    U.guardar_tif(C.FRACT / "fracturas_longitud_m.tif", largo, malla, nodata=None, descripcion="Metros de fractura por celda")
    U.guardar_tif(C.FACTORES / "f_fracturas.tif", f.astype(np.float32), malla, descripcion="Factor fracturas 0-1")
    fract[["geometry"]].to_file(C.FRACT / "fracturas_yucatan.gpkg", driver="GPKG")

    v = dens[m]
    print(f"   densidad: mediana {np.nanmedian(v):.3f} · p98 {rango[1]:.3f} km/km² · "
          f"{(v > 0).mean():.0%} del estado con fracturas en {CFG['radio_densidad_m'] / 1000:.1f} km")
    print(f"   distancia: mediana {np.nanmedian(dist[m]) / 1000:.1f} km")
    print("\nListo. Revisa reportes/fracturas_atributos.csv para confirmar que el filtro es correcto.")


if __name__ == "__main__":
    main()
