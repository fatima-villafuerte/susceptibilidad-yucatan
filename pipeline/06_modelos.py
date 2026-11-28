"""
06 · Modelos de vulnerabilidad con umbrales FIJOS y validación con nitratos.

Cambios de fondo respecto a 01_Modelos_Vulnerabilidad.py y 19_...:
  * Antes cada año se clasificaba por sus propios cuartiles: siempre salía 25 %
    en cada clase, así que comparar años no tenía sentido. Ahora los umbrales se
    fijan con el periodo de referencia (climatología) y se aplican a todos los
    años: si un año llueve más, crece de verdad la superficie en clase alta.
  * La calibración con nitratos se valida con k-fold (correlación de Spearman
    en pozos NO usados para ajustar), no con los mismos pozos del ajuste.
  * Salidas homogéneas: vulnerabilidad/<modelo>/<modelo>_<periodo>.tif
    (uint8: 1 Baja · 2 Media · 3 Alta · 4 Muy alta · 0 sin dato).

Los modelos de clustering (GA/DE + KMeans del script 19) no se portaron:
optimizan la separación de grupos (silhouette), no la vulnerabilidad, y sus
etiquetas dependen de un orden arbitrario de centroides. Si los necesitas para
la tesis, sus TIF se pueden publicar igual: ver 08_exportar_web.py (--extra).
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
import numpy as np
import pandas as pd
from scipy.optimize import differential_evolution
from scipy.stats import spearmanr

import config as C
import utils_geo as U
import utils_num as N

FACT = ["dem", "cenotes", "fracturas", "suelo", "antro", "precip"]


def cargar(malla, periodos):
    m = malla["mascara"]
    leer = lambda p: U.leer_tif_malla(p, malla)[m]
    est = {k: leer(C.FACTORES / f"f_{k}.tif") for k in FACT if k != "precip"}
    if C.FERROVIARIO["usar_en_modelos"]:
        est["ferroviario"] = leer(C.FACTORES / "f_ferroviario.tif")
    precip_f = {p: leer(C.FACTORES / f"f_precip_{p}.tif") for p in periodos}
    crudos = {
        "dem_m": leer(C.MALLA / "dem_m.tif"),
        "dcen_m": leer(C.FACTORES / "cenotes_distancia_m.tif"),
        "dfrac_m": leer(C.FRACT / "fracturas_distancia_m.tif"),
        "precip_mm": {p: leer(C.PRECIP / (f"precip_anual_{p}.tif" if p != "climatologia"
                                          else "precip_climatologia.tif")) for p in periodos},
    }
    return est, precip_f, crudos


# ---------------------------------------------------------------------------
# Definición de modelos: cada uno devuelve un índice continuo
# ---------------------------------------------------------------------------
def m_ponderado(F, pesos):
    tot = sum(pesos.values())
    return sum(F[k] * (w / tot) for k, w in pesos.items())


def m_fuzzy(F):
    return np.clip(np.maximum.reduce([F["cenotes"], F["fracturas"], F["antro"]]) * 0.6
                   + (F["suelo"] * F["precip"] * F["dem"]) * 0.4, 0, 1)


def m_cop(F, R, periodo, p95_ref):
    """COP adaptado (Vías et al. 2006): valores BAJOS = más vulnerable."""
    c = np.clip(np.minimum(R["dcen_m"], R["dfrac_m"]) / 5000.0, 0.1, 1.0)
    o = (1.0 - 0.8 * F["suelo"]) * np.clip(R["dem_m"] / 30.0, 0.2, 1.0) * (1.1 - F["antro"])
    p = 1.0 - np.clip(R["precip_mm"][periodo] / p95_ref, 0.1, 0.9)
    return c * o * p


# ---------------------------------------------------------------------------
# Pozos de nitratos
# ---------------------------------------------------------------------------
def cargar_pozos(malla):
    ruta = C.ENTRADAS["nitratos_excel"]
    if not ruta.exists():
        print("   [!] No está el Excel de calidad del agua; se omite calibración/validación.")
        return None
    sit = pd.read_excel(ruta, sheet_name="SITIOS")
    resu = pd.read_excel(ruta, sheet_name="RESULTADOS")
    resu["N_NO3"] = pd.to_numeric(resu["N_NO3"], errors="coerce")
    df = resu[["CLAVE SITIO", "N_NO3"]].merge(sit[["CLAVE SITIO", "LATITUD", "LONGITUD"]], on="CLAVE SITIO")
    df = df.dropna().groupby("CLAVE SITIO").agg(N_NO3=("N_NO3", "mean"), n=("N_NO3", "size"),
                                                lat=("LATITUD", "first"), lon=("LONGITUD", "first")).reset_index()
    from pyproj import Transformer
    x, y = Transformer.from_crs(4326, C.CRS_TRABAJO, always_xy=True).transform(df.lon.values, df.lat.values)
    r, c = U.rc_desde_xy(malla["transform"], x, y)
    ok = (r >= 0) & (r < malla["shape"][0]) & (c >= 0) & (c < malla["shape"][1])
    ok[ok] &= malla["mascara"][r[ok], c[ok]]
    df = df[ok].copy()
    # índice 1D (posición dentro de la máscara) de cada pozo
    pos = np.full(malla["shape"], -1, np.int64)
    pos[malla["mascara"]] = np.arange(malla["mascara"].sum())
    df["idx"] = pos[r[ok], c[ok]]
    print(f"   {len(df)} sitios con N-NO3 dentro del estado (media {df.N_NO3.mean():.2f} mg/L)")
    return df


def calibrar(F, pozos, semilla=42):
    """Pesos que maximizan Spearman(índice, N-NO3). Validación 5-fold."""
    claves = list(F.keys())
    X = np.column_stack([F[k][pozos.idx.values] for k in claves])
    y = pozos.N_NO3.values
    lim = [(0.05, 0.40)] * len(claves)

    def ajustar(Xa, ya):
        def obj(w):
            s = spearmanr(Xa @ (w / w.sum()), ya).statistic
            return 1.0 if np.isnan(s) else -s
        r = differential_evolution(obj, lim, seed=semilla, maxiter=60, popsize=15, tol=1e-6, polish=False)
        return r.x / r.x.sum()

    rng = np.random.default_rng(semilla)
    folds = np.array_split(rng.permutation(len(y)), 5)
    cv = []
    for k in range(5):
        te = folds[k]
        tr = np.concatenate([folds[j] for j in range(5) if j != k])
        w = ajustar(X[tr], y[tr])
        cv.append(spearmanr(X[te] @ w, y[te]).statistic)
    w = ajustar(X, y)
    return dict(zip(claves, map(float, w))), {
        "spearman_ajuste": float(spearmanr(X @ w, y).statistic),
        "spearman_cv_media": float(np.nanmean(cv)), "spearman_cv_folds": [float(v) for v in cv],
        "n_pozos": int(len(y)),
    }


# ---------------------------------------------------------------------------
def main():
    C.asegurar_carpetas()
    malla = U.cargar_malla()
    m = malla["mascara"]
    meta_f = U.leer_json(C.FACTORES / "factores_meta.json")
    periodos = meta_f["periodos"]
    ref = C.PERIODO_REFERENCIA
    print(f"1. Cargando factores · periodos: {', '.join(periodos)}")
    est, precip_f, crudos = cargar(malla, periodos)
    p95_ref = float(np.nanpercentile(crudos["precip_mm"][ref], 95))
    pozos = cargar_pozos(malla)

    pesos_ahp = dict(C.PESOS_AHP)
    if C.FERROVIARIO["usar_en_modelos"]:
        pesos_ahp.setdefault("ferroviario", 0.10)

    meta = {"periodo_referencia": ref, "periodos": periodos, "modelos": {}}
    activos = {k: v for k, v in C.MODELOS.items() if v["activo"]}

    if "calibrado" in activos:
        if pozos is None or len(pozos) < 15:
            print("   [!] Menos de 15 pozos: se omite el modelo calibrado.")
            activos.pop("calibrado")
        else:
            print("2. Calibrando pesos con nitratos (evolución diferencial, 5-fold)...")
            F_ref = {**est, "precip": precip_f[ref]}
            pesos_cal, cv = calibrar(F_ref, pozos)
            print("   pesos: " + ", ".join(f"{k} {v:.2f}" for k, v in pesos_cal.items()))
            print(f"   Spearman ajuste {cv['spearman_ajuste']:.2f} · validación cruzada {cv['spearman_cv_media']:.2f}")
            meta["calibracion"] = {"pesos": pesos_cal, **cv}

    def indice(modelo, periodo):
        F = {**est, "precip": precip_f[periodo]}
        if modelo == "ahp":
            return m_ponderado(F, pesos_ahp)
        if modelo == "calibrado":
            return m_ponderado(F, meta["calibracion"]["pesos"])
        if modelo == "fuzzy":
            return m_fuzzy(F)
        if modelo == "cop":
            return m_cop(F, crudos, periodo, p95_ref)
        raise ValueError(modelo)

    print("3. Generando mapas...")
    filas = []
    cm = U.colormap_clases()
    for modelo, info in activos.items():
        inv = modelo == "cop"
        idx_ref = indice(modelo, ref)
        umbrales = np.nanpercentile(idx_ref, [25, 50, 75]).tolist()
        meta["modelos"][modelo] = {
            "nombre": info["nombre"], "umbrales": umbrales, "invertido": inv,
            "pesos": pesos_ahp if modelo == "ahp" else meta.get("calibracion", {}).get("pesos") if modelo == "calibrado" else None,
        }
        carpeta = C.VULN / modelo
        for periodo in periodos:
            idx = idx_ref if periodo == ref else indice(modelo, periodo)
            cls = N.clasificar(idx, umbrales, invertido=inv)
            mapa = np.zeros(malla["shape"], np.uint8)
            mapa[m] = cls
            U.guardar_tif(carpeta / f"{modelo}_{periodo}.tif", mapa, malla, dtype="uint8", nodata=0,
                          colormap=cm, descripcion=f"{info['nombre']} · {periodo}")
            idx2 = np.full(malla["shape"], np.nan, np.float32)
            idx2[m] = idx
            U.guardar_tif(carpeta / "indice" / f"{modelo}_{periodo}_indice.tif", idx2, malla)

            fila = {"modelo": modelo, "periodo": periodo}
            for k, v in C.CLASES.items():
                fila[f"pct_{v['nombre']}"] = round(float((cls == k).mean() * 100), 2)
            if pozos is not None and len(pozos) > 5:
                iv = idx[pozos.idx.values] * (-1 if inv else 1)
                fila["spearman_no3"] = round(float(spearmanr(iv, pozos.N_NO3).statistic), 3)
                cp = cls[pozos.idx.values]
                for k, v in C.CLASES.items():
                    sel = pozos.N_NO3.values[cp == k]
                    fila[f"no3_{v['nombre']}"] = round(float(sel.mean()), 2) if sel.size else None
            filas.append(fila)
        f_ref = next(f for f in filas if f["modelo"] == modelo and f["periodo"] == ref)
        print(f"   {modelo:10s} ref: " + " · ".join(f"{v['nombre']} {f_ref['pct_' + v['nombre']]:.0f}%"
                                                 for v in C.CLASES.values())
              + (f" · ρ NO3 {f_ref.get('spearman_no3')}" if "spearman_no3" in f_ref else ""))

    df = pd.DataFrame(filas)
    df.to_csv(C.REPORTES / "metricas_modelos.csv", index=False, encoding="utf-8-sig")
    meta["metricas"] = df.where(pd.notna(df), None).to_dict("records")
    if pozos is not None:
        pozos.to_csv(C.REPORTES / "pozos_nitratos_usados.csv", index=False, encoding="utf-8-sig")
    U.guardar_json(C.VULN / "modelos_meta.json", meta)
    print(f"\nListo. Mapas en {C.VULN} · métricas en reportes/metricas_modelos.csv")
    print("Lectura: con umbrales fijos, la clase 'Muy alta' ya no vale 25 % en todos los años; "
          "si varía entre años es por la lluvia, que es lo que se quiere mostrar.")


if __name__ == "__main__":
    main()
