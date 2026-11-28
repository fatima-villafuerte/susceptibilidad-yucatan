"""
05 · Factores 0-1 alineados a la malla (1 = más vulnerable).

  f_dem        elevación invertida (proxy de profundidad al nivel freático; en
               Yucatán el acuífero está cerca del nivel del mar)
  f_cenotes    exp(-distancia/λ) a cenotes
  f_suelo      reclasificación explícita por grupo de suelo (config.SUELO)
  f_antro      fracción de superficie antrópica suavizada
  f_fracturas  (lo genera 03_fracturas.py)
  f_precip_*   precipitación con rango fijo para TODOS los años (comparables)
  f_ferroviario (opcional, 04_ferroviario.py)

También guarda capas en unidades reales para las estadísticas del chatbot.
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
import re
import sys

import numpy as np
import geopandas as gpd
from rasterio.features import rasterize
from scipy.ndimage import distance_transform_edt, gaussian_filter

import config as C
import utils_geo as U


def valor_suelo(txt):
    t = U.sin_acentos(txt)
    vals = C.SUELO["valores"]
    for k, v in vals.items():
        if len(k) > 2 and k in t:
            return v
    m = re.match(r"^([a-z]{2})", t)
    if m and m.group(1) in vals:
        return vals[m.group(1)]
    return None


def factor_suelo(malla, meta):
    ruta = C.ENTRADAS["edafologia_shp"]
    if ruta is None:
        hall = U.buscar(C.CRUDOS, "*edaf*.shp")
        ruta = hall[0] if hall else None
    if ruta is None:
        sys.exit("[!] No encontré la edafología (*edaf*.shp). Define ENTRADAS['edafologia_shp'].")
    print(f"   edafología: {ruta.name}")
    estado = U.poligono_estado(buffer_m=2_000)
    try:   # archivo nacional: leer solo lo que toca Yucatán
        g = gpd.read_file(ruta, mask=estado)
    except Exception:
        g = gpd.read_file(ruta)
    g, crs_txt = U.adivinar_crs(g)
    g["geometry"] = g.geometry.make_valid()
    g = gpd.clip(g.to_crs(C.CRS_TRABAJO), estado)
    campo = C.SUELO["campo"] if C.SUELO["campo"] in g.columns else \
        next((c for c in g.columns if "grupo" in c.lower()), None)
    if campo is None:
        sys.exit(f"[!] No encuentro la columna de grupo de suelo. Columnas: {list(g.columns)}")
    g["f"] = g[campo].map(valor_suelo)
    sin = g[g.f.isna()][campo].astype(str).value_counts()
    if len(sin):
        print(f"   [!] grupos sin regla (se usa {C.SUELO['default']}): {dict(sin.head(10))}")
    g["f"] = g.f.fillna(C.SUELO["default"])
    resumen = g.assign(a=g.area / 1e6).groupby(campo).agg(km2=("a", "sum"), factor=("f", "first"))
    print("   superficie por grupo de suelo:\n" + resumen.sort_values("km2", ascending=False).round(2).head(12).to_string())
    meta["suelo"] = {"campo": campo, "grupos": resumen.round(3).reset_index().to_dict("records")}
    arr = rasterize(zip(g.geometry, g.f), out_shape=malla["shape"], transform=malla["transform"],
                    fill=np.nan, dtype="float32")
    # huecos (cuerpos de agua, zonas urbanas sin dato): vecino más cercano
    falt = malla["mascara"] & ~np.isfinite(arr)
    if falt.any() and np.isfinite(arr).any():
        _, (ri, ci) = distance_transform_edt(~np.isfinite(arr), return_indices=True)
        arr[falt] = arr[ri[falt], ci[falt]]
    arr[~malla["mascara"]] = np.nan
    return arr


def cargar_cenotes():
    """Une todas las fuentes de cenotes y elimina duplicados a menos de N metros."""
    import pandas as pd
    from scipy.spatial import cKDTree
    partes = []
    for ruta in C.ENTRADAS["cenotes"]:
        if not ruta.exists():
            continue
        g, crs_txt = U.leer_vector(ruta)
        g = g.to_crs(C.CRS_TRABAJO)
        g["geometry"] = g.geometry.representative_point()   # por si hay polígonos
        g["fuente"] = ruta.stem
        partes.append(g[["fuente", "geometry"]])
        print(f"   {ruta.name}: {len(g):,} cenotes · {crs_txt}")
    if not partes:
        sys.exit("[!] No encontré ninguna fuente de cenotes (config.ENTRADAS['cenotes']).")
    cen = gpd.GeoDataFrame(pd.concat(partes, ignore_index=True), crs=C.CRS_TRABAJO)
    xy = np.column_stack([cen.geometry.x, cen.geometry.y])
    pares = cKDTree(xy).query_pairs(C.FACTOR_PARAMS["dedup_cenotes_m"], output_type="ndarray")
    quitar = set(pares[:, 1].tolist()) if len(pares) else set()
    cen = cen.drop(index=list(quitar)).reset_index(drop=True)
    print(f"   combinados: {len(cen):,} (se quitaron {len(quitar):,} duplicados a < {C.FACTOR_PARAMS['dedup_cenotes_m']} m)")
    cen.to_file(C.FACTORES / "cenotes_unificados.gpkg", driver="GPKG")
    return cen


def antro_desde_marco(malla):
    """Fracción de cada celda ocupada por localidades (polígonos) + buffer de localidades rurales."""
    import rasterio
    from rasterio.features import rasterize as rz
    from affine import Affine
    loc, _ = U.leer_vector(C.ENTRADAS["localidades_poligono"])
    loc = loc.to_crs(C.CRS_TRABAJO)
    geoms = list(loc.geometry)
    if C.ENTRADAS["localidades_punto"].exists():
        pts, _ = U.leer_vector(C.ENTRADAS["localidades_punto"])
        pts = pts.to_crs(C.CRS_TRABAJO)
        geoms += list(pts.geometry.buffer(C.FACTOR_PARAMS["buffer_localidad_rural_m"]))
        print(f"   {len(loc):,} localidades amanzanadas + {len(pts):,} localidades rurales puntuales")
    # fracción de cobertura: rasterizar a 10 m y promediar a 100 m
    f = 10
    t = malla["transform"]
    t_fino = Affine(t.a / f, 0, t.c, 0, t.e / f, t.f)
    alto, ancho = malla["shape"]
    frac = np.zeros(malla["shape"], np.float32)
    bloque = 256   # filas de la malla por bloque (para no usar mucha memoria)
    for r0 in range(0, alto, bloque):
        r1 = min(alto, r0 + bloque)
        tb = Affine(t_fino.a, 0, t_fino.c, 0, t_fino.e, t_fino.f + r0 * t.e)
        fino = rz(((g, 1) for g in geoms), out_shape=((r1 - r0) * f, ancho * f), transform=tb,
                  fill=0, dtype="uint8")
        frac[r0:r1] = fino.reshape(r1 - r0, f, ancho, f).mean(axis=(1, 3))
    return frac


def main():
    C.asegurar_carpetas()
    malla = U.cargar_malla()
    m = malla["mascara"]
    res = malla["res"]
    P = C.FACTOR_PARAMS
    meta = {"crs": C.CRS_TRABAJO, "resolucion_m": res, "factores": {}}

    print("1. Elevación")
    dem = U.leer_tif_malla(C.MALLA / "dem_m.tif", malla)
    f, rng = U.norm_pct(dem, 2, 98, inv=True)
    U.guardar_tif(C.FACTORES / "f_dem.tif", f, malla)
    meta["factores"]["dem"] = {"unidad": "m", "rango_norm": rng, "sentido": "menor elevación = más vulnerable"}

    print("2. Cenotes")
    cen = cargar_cenotes()
    r, c = U.rc_desde_xy(malla["transform"], cen.geometry.x.values, cen.geometry.y.values)
    ok = (r >= 0) & (r < malla["shape"][0]) & (c >= 0) & (c < malla["shape"][1])
    conteo = np.zeros(malla["shape"], np.uint16)
    np.add.at(conteo, (r[ok], c[ok]), 1)
    dist = distance_transform_edt(conteo == 0).astype(np.float32) * res
    dist[~m] = np.nan
    f = np.exp(-dist / P["lambda_cenotes_m"]).astype(np.float32)
    U.guardar_tif(C.FACTORES / "cenotes_distancia_m.tif", dist, malla)
    U.guardar_tif(C.FACTORES / "cenotes_conteo.tif", conteo, malla, dtype="uint16", nodata=None)
    U.guardar_tif(C.FACTORES / "f_cenotes.tif", f, malla)
    print(f"   {int(ok.sum()):,} cenotes · distancia mediana {np.nanmedian(dist[m]):,.0f} m")
    meta["factores"]["cenotes"] = {"unidad": "m", "lambda_m": P["lambda_cenotes_m"], "n": int(ok.sum())}

    print("3. Suelo")
    f = factor_suelo(malla, meta)
    U.guardar_tif(C.FACTORES / "f_suelo.tif", f, malla)

    print("4. Uso de suelo antrópico")
    if P["fuente_antro"] == "marco" and C.ENTRADAS["localidades_poligono"].exists():
        antro = antro_desde_marco(malla)
        meta["factores"]["antro_fuente"] = "Marco Geoestadístico 2025 (localidades)"
    else:
        print("   usando uso_suelo_antropogenico.tif (uso POTENCIAL; considera el Marco o la Serie VII)")
        antro = U.remuestrear_a_malla(C.ENTRADAS["uso_suelo_raster"], malla, "average",
                                      validos=lambda a: (a >= 0) & (a <= 1))
        meta["factores"]["antro_fuente"] = "uso_suelo_antropogenico.tif (22b)"
    antro = np.nan_to_num(antro, nan=0.0)
    antro_s = gaussian_filter(antro, sigma=P["suavizado_antro_m"] / res)
    antro_s = np.clip(antro_s, 0, 1).astype(np.float32)
    antro_s[~m] = np.nan
    antro[~m] = np.nan
    U.guardar_tif(C.FACTORES / "antro_fraccion.tif", antro.astype(np.float32), malla)
    U.guardar_tif(C.FACTORES / "f_antro.tif", antro_s, malla)
    print(f"   {np.nanmean(antro[m]) * 100:.1f} % del estado con uso antrópico")
    meta["factores"]["antro"] = {"unidad": "fracción", "suavizado_m": P["suavizado_antro_m"]}

    print("5. Precipitación (rango común a todos los años)")
    archivos = sorted(C.PRECIP.glob("precip_anual_*.tif"))
    clim = C.PRECIP / "precip_climatologia.tif"
    if not archivos or not clim.exists():
        sys.exit("[!] Ejecuta primero 02_precipitacion.py")
    lo, hi = [], []
    capas = {}
    for a in archivos + [clim]:
        arr = U.leer_tif_malla(a, malla)
        capas[a] = arr
        v = arr[m & np.isfinite(arr)]
        lo.append(np.percentile(v, 2))
        hi.append(np.percentile(v, 98))
    vmin, vmax = float(min(lo)), float(max(hi))
    periodos = []
    for a, arr in capas.items():
        periodo = "climatologia" if a == clim else a.stem.split("_")[-1]
        f, _ = U.norm_pct(arr, vmin=vmin, vmax=vmax)
        U.guardar_tif(C.FACTORES / f"f_precip_{periodo}.tif", f, malla)
        periodos.append(periodo)
    print(f"   rango fijo {vmin:.0f}–{vmax:.0f} mm · periodos: {', '.join(periodos)}")
    meta["factores"]["precip"] = {"unidad": "mm/año", "rango_norm": [vmin, vmax]}
    meta["periodos"] = sorted(p for p in periodos if p != "climatologia") + ["climatologia"]

    if not (C.FACTORES / "f_fracturas.tif").exists():
        print("[!] Falta f_fracturas.tif: ejecuta 03_fracturas.py")
    meta["factores"]["fracturas"] = {"unidad": "km/km² y m", **C.FRACTURAS}
    U.guardar_json(C.FACTORES / "factores_meta.json", meta)
    print("\nListo. Factores en", C.FACTORES)


if __name__ == "__main__":
    main()
