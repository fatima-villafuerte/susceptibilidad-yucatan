"""
02 · Precipitación anual recalibrada (lectura en streaming).

Tus parquet son una MALLA diaria (~250 m, 545 331 nodos × 6 099 días ≈ 3 300
millones de registros). No caben en memoria, así que se leen archivo por
archivo y se acumulan suma y número de días válidos por nodo y año.

Correcciones respecto a los scripts anteriores:
  1. Fechas: se usa el nombre del archivo (AAAAMMDD) o FECHA; nunca un entero
     interpretado como época Unix (de ahí salía precip_1970.tif).
  2. Total anual = media diaria × días del año, solo si el nodo tiene >= 80 %
     de días válidos; el año en curso (incompleto) se excluye.
  3. Valores diarios negativos o > 400 mm se descartan.
  4. Interpolación IDW en metros (EPSG:6372), en vez de 'nearest' sobre el
     DEM de 15 m (que generaba ~50 GB de TIF en clima_anual).
  5. Se reportan los días faltantes por año y el error de validación cruzada.

Uso:
  python 02_precipitacion.py --inspeccionar
  python 02_precipitacion.py
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
import argparse
import sys
import time

import numpy as np
import pandas as pd

import config as C
import utils_geo as U
import utils_num as N

CFG = C.CLIMA


def listar_parquets():
    d = C.ENTRADAS["clima_parquet"]
    archivos = sorted(d.rglob("*.parquet"))
    if not archivos:
        sys.exit(f"[!] No hay .parquet en {d}")
    return archivos


def resolver_columnas(archivos):
    fijas = {k: CFG[f"col_{k}"] for k in ["lon", "lat", "precip", "fecha"]}
    cols = pd.read_parquet(archivos[0]).columns.tolist()
    det = N.detectar_columnas(cols)
    res = {k: (fijas[k] if fijas[k] in cols else det[k]) for k in fijas}
    if not (res["lon"] and res["lat"] and res["precip"]):
        sys.exit(f"[!] No identifico lon/lat/precip en {cols}. Escríbelos en config.CLIMA.")
    return res


def inspeccionar(archivos):
    for f in archivos[:3]:
        df = pd.read_parquet(f)
        print(f"\n== {f.name} · {len(df)} filas")
        print(df.dtypes.to_string())
        print(df.head(5).to_string())
        print("Detección automática:", N.detectar_columnas(df.columns.tolist()))


def fecha_archivo(f, cols):
    fn = N.fecha_desde_nombre(f.name)
    if fn:
        return pd.Timestamp(fn)
    if cols["fecha"]:
        v = pd.read_parquet(f, columns=[cols["fecha"]]).iloc[:1, 0]
        d = N.parsear_fechas(v).iloc[0]
        return None if pd.isna(d) else pd.Timestamp(d).normalize()
    return None


def acumular(archivos, cols):
    """Suma y conteo de días válidos por nodo y año, sin cargar todo en memoria."""
    hoy = pd.Timestamp.today()
    anio_max = hoy.year - 1 if CFG["excluir_anio_en_curso"] else hoy.year
    ref_x = ref_y = None
    nodos = None             # dict (x,y) -> índice, solo si los archivos no comparten orden
    suma, cuenta, dias = {}, {}, {}
    vistos = set()
    omitidos = {"sin_fecha": 0, "fuera_rango": 0, "duplicado": 0, "error": 0, "reordenado": 0}
    t0 = time.time()
    for i, f in enumerate(archivos, 1):
        if i % 250 == 0:
            print(f"   {i:,}/{len(archivos):,} días · {time.time() - t0:.0f} s")
        fecha = fecha_archivo(f, cols)
        if fecha is None:
            omitidos["sin_fecha"] += 1
            continue
        if not (CFG["anio_min"] <= fecha.year <= anio_max) or (CFG["anios"] and fecha.year not in CFG["anios"]):
            omitidos["fuera_rango"] += 1
            continue
        if fecha in vistos:
            omitidos["duplicado"] += 1
            continue
        try:
            df = pd.read_parquet(f, columns=[cols["lon"], cols["lat"], cols["precip"]])
        except Exception:
            omitidos["error"] += 1
            continue
        x = df[cols["lon"]].to_numpy(np.float64)
        y = df[cols["lat"]].to_numpy(np.float64)
        p = df[cols["precip"]].to_numpy(np.float64)
        if ref_x is None:
            ref_x, ref_y = x.copy(), y.copy()
        directo = len(x) == len(ref_x) and np.array_equal(x[::499], ref_x[::499]) and np.array_equal(y[::499], ref_y[::499])
        if directo:
            idx = None
        else:   # otro orden u otros nodos: emparejar por coordenada
            omitidos["reordenado"] += 1
            if nodos is None:
                nodos = {(round(a, 1), round(b, 1)): k for k, (a, b) in enumerate(zip(ref_x, ref_y))}
            idx = np.array([nodos.get((round(a, 1), round(b, 1)), -1) for a, b in zip(x, y)])
            m = idx >= 0
            x, y, p, idx = x[m], y[m], p[m], idx[m]
        vistos.add(fecha)
        a = fecha.year
        if a not in suma:
            suma[a] = np.zeros(len(ref_x), np.float64)
            cuenta[a] = np.zeros(len(ref_x), np.int16)
            dias[a] = 0
        ok = np.isfinite(p) & (p >= 0) & (p <= CFG["max_mm_dia"])
        if directo:                       # caso normal: mismo orden de nodos en todos los días
            suma[a][ok] += p[ok]
            cuenta[a][ok] += 1
        else:
            np.add.at(suma[a], idx[ok], p[ok])
            np.add.at(cuenta[a], idx[ok], 1)
        dias[a] += 1
    print(f"   lectura terminada en {time.time() - t0:.0f} s · omitidos: {omitidos}")
    return ref_x, ref_y, suma, cuenta, dias


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inspeccionar", action="store_true")
    args = ap.parse_args()

    archivos = listar_parquets()
    print(f"1. {len(archivos):,} archivos parquet en {C.ENTRADAS['clima_parquet']}")
    if args.inspeccionar:
        inspeccionar(archivos)
        return

    from pyproj import Transformer
    import shapely
    C.asegurar_carpetas()
    malla = U.cargar_malla()
    cols = resolver_columnas(archivos)
    print(f"   columnas: {cols} · CRS de coordenadas: {CFG['crs_coords']}")

    print("2. Acumulando lluvia diaria por nodo y año (streaming)...")
    x, y, suma, cuenta, dias = acumular(archivos, cols)
    print(f"   {len(x):,} nodos · X {x.min():,.0f}–{x.max():,.0f} · Y {y.min():,.0f}–{y.max():,.0f}")

    crs_src = CFG["crs_coords"] or ("EPSG:4326" if np.abs(x).max() <= 180 else "EPSG:32616")
    xt, yt = Transformer.from_crs(crs_src, C.CRS_TRABAJO, always_xy=True).transform(x, y)
    estado = U.poligono_estado(buffer_m=20_000).geometry.iloc[0]
    zona = shapely.contains_xy(estado, xt, yt)
    print(f"   nodos dentro de Yucatán + 20 km: {zona.sum():,}")

    xc, yc, rows, cols_ = U.xy_centros(malla)
    xy_obj = np.column_stack([xc, yc])
    rng = np.random.default_rng(42)

    reporte, tabla_nodos = [], {"x": xt[zona].round(1), "y": yt[zona].round(1)}
    suma_clim = np.zeros(malla["shape"], np.float64)
    n_clim = np.zeros(malla["shape"], np.int32)
    print("3. Totales anuales + interpolación IDW + validación cruzada")
    for anio in sorted(suma):
        dias_anio = 366 if pd.Timestamp(f"{anio}-12-31").is_leap_year else 365
        compl = cuenta[anio] / dias_anio
        total = np.where(cuenta[anio] > 0, suma[anio] / np.maximum(cuenta[anio], 1) * dias_anio, np.nan)
        ok = zona & (compl >= CFG["min_completitud"]) & np.isfinite(total)
        faltan = dias_anio - dias[anio]
        if ok.sum() < CFG["min_estaciones"]:
            print(f"   {anio}: {dias[anio]} días con archivo ({faltan} faltantes) · nodos válidos {ok.sum():,} → se omite")
            continue
        xy = np.column_stack([xt[ok], yt[ok]])
        v = total[ok]
        bueno = N.filtrar_atipicos(xy, v, CFG["z_atipico"], CFG["idw_vecinos"], CFG["idw_potencia"])
        xy, v = xy[bueno], v[bueno]
        # validación cruzada en una muestra (con malla densa, el error es pequeño por construcción)
        muestra = rng.choice(len(v), size=min(5000, len(v)), replace=False)
        pred = N.idw_loo(xy, v, CFG["idw_vecinos"], CFG["idw_potencia"])[muestra]
        met = N.metricas(v[muestra], pred)

        grid = np.full(malla["shape"], np.nan, np.float32)
        grid[rows, cols_] = N.idw(xy, v, xy_obj, CFG["idw_vecinos"], CFG["idw_potencia"])
        U.guardar_tif(C.PRECIP / f"precip_anual_{anio}.tif", grid, malla,
                      descripcion=f"Precipitación anual {anio} (mm)")
        m = malla["mascara"]
        suma_clim[m] += grid[m]
        n_clim[m] += 1
        tot_col = np.full(len(x), np.nan, np.float32)
        tot_col[ok] = total[ok]
        tabla_nodos[str(anio)] = tot_col[zona].round(1)

        vals = grid[m]
        fila = {"anio": anio, "dias_con_archivo": dias[anio], "dias_faltantes": faltan,
                "nodos": int(bueno.sum()), "atipicos": int((~bueno).sum()),
                "media_estatal_mm": round(float(np.nanmean(vals)), 1),
                "p05_mm": round(float(np.nanpercentile(vals, 5)), 1),
                "p95_mm": round(float(np.nanpercentile(vals, 95)), 1),
                **{f"cv_{k}": round(val, 3) for k, val in met.items()}}
        reporte.append(fila)
        aviso = "  <-- revisar" if not (500 < fila["media_estatal_mm"] < 2000) else ""
        print(f"   {anio}: {dias[anio]} días ({faltan} faltantes) · media {fila['media_estatal_mm']:,.0f} mm "
              f"(p5 {fila['p05_mm']:,.0f} – p95 {fila['p95_mm']:,.0f}) · RMSE-CV {met['rmse']:.0f} mm{aviso}")

    if not reporte:
        sys.exit("[!] Ningún año cumplió la completitud. Revisa min_completitud o los archivos.")

    clim = np.where(n_clim > 0, suma_clim / np.maximum(n_clim, 1), np.nan).astype(np.float32)
    U.guardar_tif(C.PRECIP / "precip_climatologia.tif", clim, malla,
                  descripcion=f"Precipitación media anual {reporte[0]['anio']}–{reporte[-1]['anio']} (mm)")
    pd.DataFrame(reporte).to_csv(C.REPORTES / "precipitacion_validacion.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(tabla_nodos).to_parquet(C.PRECIP / "nodos_precip_anual.parquet", index=False)

    df = pd.DataFrame(reporte)
    print(f"\n   Climatología {df.anio.min()}–{df.anio.max()}: media estatal {np.nanmean(clim[malla['mascara']]):,.0f} mm")
    print("   Años más lluviosos: " + ", ".join(f"{r.anio} ({r.media_estatal_mm:,.0f})"
                                              for r in df.nlargest(3, "media_estatal_mm").itertuples()))
    print("   Años más secos:     " + ", ".join(f"{r.anio} ({r.media_estatal_mm:,.0f})"
                                              for r in df.nsmallest(3, "media_estatal_mm").itertuples()))
    print("\nControl de coherencia: la lluvia en Yucatán aumenta de la costa NO (~500-700 mm) al SE "
          "(~1 200-1 500 mm). Abre precip_climatologia.tif en QGIS y verifica ese gradiente.")
    print("Nota: con una malla tan densa el RMSE de validación cruzada sale bajo por construcción; mide la "
          "suavidad de la interpolación, no la exactitud del producto. Para calibrar de verdad habría que "
          "compararlo con estaciones del SMN/CONAGUA.")


if __name__ == "__main__":
    main()
