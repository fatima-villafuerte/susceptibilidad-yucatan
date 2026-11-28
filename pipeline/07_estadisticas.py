"""
07 · Estadísticas por municipio y malla de resumen de 1 km (alimentan la web
y el chatbot).

Salidas en Datos/05_Web/stats/:
  municipios.json   % de superficie por clase (modelo × periodo), factores en
                    unidades reales, km de vía férrea y su exposición, pozos.
  malla_1km.json    clase dominante y factores por celda de 1 km, para calcular
                    en el navegador el resumen de una zona dibujada.
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
from datetime import date

import numpy as np
import pandas as pd
import geopandas as gpd

import config as C
import utils_geo as U
import utils_num as N


def bincount_media(ids, valores, n):
    ok = np.isfinite(valores) & (ids > 0)
    s = np.bincount(ids[ok], weights=valores[ok], minlength=n + 1)
    c = np.bincount(ids[ok], minlength=n + 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return s / c, s, c


def agregar_bloques(arr, f, func="mean"):
    """Agrega una matriz en bloques f×f (rellena bordes con NaN)."""
    ny, nx = arr.shape
    py, px = (-ny) % f, (-nx) % f
    a = np.pad(arr.astype(np.float64), ((0, py), (0, px)), constant_values=np.nan)
    b = a.reshape(a.shape[0] // f, f, a.shape[1] // f, f)
    with np.errstate(invalid="ignore"):
        if func == "mean":
            return np.nanmean(b, axis=(1, 3))
        if func == "sum":
            return np.nansum(b, axis=(1, 3))
    raise ValueError(func)


def moda_bloques(clases, f, kmax):
    ny, nx = clases.shape
    py, px = (-ny) % f, (-nx) % f
    a = np.pad(clases, ((0, py), (0, px)), constant_values=0)
    b = a.reshape(a.shape[0] // f, f, a.shape[1] // f, f)
    cuentas = np.stack([(b == k).sum(axis=(1, 3)) for k in range(1, kmax + 1)])
    moda = cuentas.argmax(0) + 1
    moda[cuentas.sum(0) == 0] = 0
    return moda.astype(np.uint8)


def main():
    C.asegurar_carpetas()
    malla = U.cargar_malla()
    m = malla["mascara"]
    res = malla["res"]
    km2_celda = res * res / 1e6
    out_dir = C.WEB / "stats"
    out_dir.mkdir(parents=True, exist_ok=True)

    mun = gpd.read_file(C.MALLA / "municipios.gpkg").sort_values("id")
    ids = np.nan_to_num(U.leer_tif_malla(C.MALLA / "municipios_id.tif"), nan=0).astype(np.int64)
    ids[~m] = 0
    n = int(mun.id.max())
    meta_mod = U.leer_json(C.VULN / "modelos_meta.json")
    modelos = list(meta_mod["modelos"].keys())
    periodos = meta_mod["periodos"]
    ref = meta_mod["periodo_referencia"]

    print("1. Capas en unidades reales")
    leer = lambda p: U.leer_tif_malla(p, malla) if p.exists() else None
    capas = {
        "elevacion_m": leer(C.MALLA / "dem_m.tif"),
        "dist_cenote_m": leer(C.FACTORES / "cenotes_distancia_m.tif"),
        "dens_fracturas_km_km2": leer(C.FRACT / "fracturas_densidad_km_km2.tif"),
        "antropico_pct": None if (a := leer(C.FACTORES / "antro_fraccion.tif")) is None else a * 100,
        "lluvia_mm": leer(C.PRECIP / "precip_climatologia.tif"),
    }
    cen_n = leer(C.FACTORES / "cenotes_conteo.tif")
    frac_m = leer(C.FRACT / "fracturas_longitud_m.tif")
    ferro_m = leer(C.FERRO / "ferroviario_longitud_m.tif")
    lluvia_p = {p: leer(C.PRECIP / f"precip_anual_{p}.tif") for p in periodos if p != "climatologia"}

    pozos = None
    if (C.REPORTES / "pozos_nitratos_usados.csv").exists():
        pozos = pd.read_csv(C.REPORTES / "pozos_nitratos_usados.csv")
        pos_id = ids[m][pozos.idx.values]
        pozos["mid"] = pos_id

    print("2. Estadísticas por municipio")
    celdas = np.bincount(ids[m], minlength=n + 1)
    bb = mun.to_crs(4326).bounds.round(4).values.tolist()
    res_mun = {int(i): {"cvegeo": cv, "nombre": nom, "area_km2": round(float(celdas[i] * km2_celda), 1),
                        "bbox": b, "clases": {}, "factores": {}, "lluvia_anual_mm": {}, "ferrocarril": {}}
               for i, cv, nom, b in zip(mun.id, mun.cvegeo, mun.nombre, bb)}
    estado = {"cvegeo": C.CLAVE_ENTIDAD, "nombre": "Estado de Yucatán",
              "area_km2": round(float(m.sum() * km2_celda), 1),
              "clases": {}, "factores": {}, "lluvia_anual_mm": {}, "ferrocarril": {}}

    for k, arr in capas.items():
        if arr is None:
            continue
        media, _, _ = bincount_media(ids, arr, n)
        for i in res_mun:
            res_mun[i]["factores"][k] = None if not np.isfinite(media[i]) else round(float(media[i]), 2)
        estado["factores"][k] = round(float(np.nanmean(arr[m])), 2)
    for p, arr in lluvia_p.items():
        if arr is None:
            continue
        media, _, _ = bincount_media(ids, arr, n)
        for i in res_mun:
            res_mun[i]["lluvia_anual_mm"][p] = round(float(media[i]), 0) if np.isfinite(media[i]) else None
        estado["lluvia_anual_mm"][p] = round(float(np.nanmean(arr[m])), 0)
    if cen_n is not None:
        c = np.bincount(ids[m], weights=np.nan_to_num(cen_n[m]), minlength=n + 1)
        for i in res_mun:
            res_mun[i]["factores"]["cenotes_n"] = int(c[i])
        estado["factores"]["cenotes_n"] = int(np.nansum(cen_n[m]))
    if frac_m is not None:
        c = np.bincount(ids[m], weights=np.nan_to_num(frac_m[m]), minlength=n + 1) / 1000
        for i in res_mun:
            res_mun[i]["factores"]["fracturas_km"] = round(float(c[i]), 1)
        estado["factores"]["fracturas_km"] = round(float(np.nansum(frac_m[m]) / 1000), 1)

    clases_cache = {}
    for mod in modelos:
        for i in res_mun:
            res_mun[i]["clases"][mod] = {}
        estado["clases"][mod] = {}
        for p in periodos:
            cls = np.nan_to_num(U.leer_tif_malla(C.VULN / mod / f"{mod}_{p}.tif"), nan=0).astype(np.int64)
            clases_cache[(mod, p)] = cls
            cnt = np.bincount(ids[m] * 5 + cls[m], minlength=(n + 1) * 5).reshape(n + 1, 5)
            tot = cnt[:, 1:].sum(1, keepdims=True)
            pct = np.where(tot > 0, cnt[:, 1:] / np.maximum(tot, 1) * 100, 0)
            for i in res_mun:
                res_mun[i]["clases"][mod][p] = [round(float(v), 1) for v in pct[i]]
            e = np.bincount(cls[m], minlength=5)[1:]
            estado["clases"][mod][p] = [round(float(v), 1) for v in e / e.sum() * 100]
            # ranking por % alta + muy alta
            orden = sorted(res_mun, key=lambda i: -(res_mun[i]["clases"][mod][p][2] + res_mun[i]["clases"][mod][p][3]))
            for r, i in enumerate(orden, 1):
                res_mun[i].setdefault("ranking_alta", {}).setdefault(mod, {})[p] = r

            if ferro_m is not None:
                w = np.nan_to_num(ferro_m[m])
                cntf = np.bincount(ids[m] * 5 + cls[m], weights=w, minlength=(n + 1) * 5).reshape(n + 1, 5)
                for i in res_mun:
                    t = cntf[i, 1:].sum()
                    if t > 0:
                        res_mun[i]["ferrocarril"].setdefault("pct_via_por_clase", {}).setdefault(mod, {})[p] = \
                            [round(float(v / t * 100), 1) for v in cntf[i, 1:]]
                te = np.bincount(cls[m], weights=w, minlength=5)[1:]
                if te.sum() > 0:
                    estado["ferrocarril"].setdefault("pct_via_por_clase", {}).setdefault(mod, {})[p] = \
                        [round(float(v / te.sum() * 100), 1) for v in te]

    if ferro_m is not None:
        km = np.bincount(ids[m], weights=np.nan_to_num(ferro_m[m]), minlength=n + 1) / 1000
        for i in res_mun:
            res_mun[i]["ferrocarril"]["km_via"] = round(float(km[i]), 2)
        estado["ferrocarril"]["km_via"] = round(float(km.sum()), 1)

    if pozos is not None:
        for i in res_mun:
            sel = pozos[pozos.mid == i]
            res_mun[i]["nitratos"] = {"pozos": int(len(sel)),
                                      "n_no3_media_mg_l": round(float(sel.N_NO3.mean()), 2) if len(sel) else None,
                                      "n_no3_max_mg_l": round(float(sel.N_NO3.max()), 2) if len(sel) else None}
        estado["nitratos"] = {"pozos": int(len(pozos)), "n_no3_media_mg_l": round(float(pozos.N_NO3.mean()), 2),
                              "n_no3_max_mg_l": round(float(pozos.N_NO3.max()), 2)}

    salida = {
        "meta": {
            "generado": date.today().isoformat(), "resolucion_m": res, "crs": C.CRS_TRABAJO,
            "periodos": periodos, "periodo_referencia": ref,
            "clases": [v["nombre"] for v in C.CLASES.values()],
            "modelos": {k: {"nombre": v["nombre"], "pesos": v.get("pesos")} for k, v in meta_mod["modelos"].items()},
            "calibracion": meta_mod.get("calibracion"),
            "metricas": meta_mod.get("metricas"),
            "n_municipios": n,
        },
        "estado": estado,
        "municipios": {v["cvegeo"]: v for v in res_mun.values()},
    }
    U.guardar_json(out_dir / "municipios.json", salida, compacto=True)
    print(f"   {n} municipios -> {out_dir / 'municipios.json'}")

    print("3. Malla de resumen de 1 km")
    f = int(C.WEB_CFG["malla_resumen_m"] // res)
    ncel = agregar_bloques(m.astype(float), f, "sum")
    valido = ncel > 0
    t = malla["transform"]
    jj, ii = np.nonzero(valido)
    bx = t.c + (ii + 0.5) * f * res
    by = t.f + (jj + 0.5) * f * t.e
    from pyproj import Transformer
    lon, lat = Transformer.from_crs(C.CRS_TRABAJO, 4326, always_xy=True).transform(bx, by)
    mun_moda = moda_bloques(np.where(m, ids, 0), f, n).astype(np.int64) if n < 256 else None
    if mun_moda is None:  # más de 255 municipios no aplica a Yucatán (106), pero por si acaso
        mun_moda = agregar_bloques(np.where(m, ids, np.nan), f, "mean").round().astype(np.int64)
    id2cve = dict(zip(mun.id, mun.cvegeo))

    malla_json = {
        "resolucion_m": f * res, "n": int(valido.sum()),
        "lon": np.round(lon, 4).tolist(), "lat": np.round(lat, 4).tolist(),
        "area_km2": np.round(ncel[valido] * km2_celda, 3).tolist(),
        "municipio": [id2cve.get(int(v), "") for v in mun_moda[valido]],
        "clases": {}, "valores": {},
    }
    for (mod, p), cls in clases_cache.items():
        mo = moda_bloques(np.where(m, cls, 0).astype(np.uint8), f, 4)
        malla_json["clases"][f"{mod}|{p}"] = N.clases_a_texto(mo[valido])
    for k, arr in capas.items():
        if arr is not None:
            malla_json["valores"][k] = np.round(np.nan_to_num(agregar_bloques(arr, f)[valido]), 1).tolist()
    for k, arr in {"cenotes_n": cen_n, "fracturas_m": frac_m, "via_ferrea_m": ferro_m}.items():
        if arr is not None:
            malla_json["valores"][k] = np.round(agregar_bloques(np.nan_to_num(arr), f, "sum")[valido]).astype(int).tolist()
    U.guardar_json(out_dir / "malla_1km.json", malla_json, compacto=True)
    print(f"   {malla_json['n']:,} celdas -> {out_dir / 'malla_1km.json'}")


if __name__ == "__main__":
    main()
