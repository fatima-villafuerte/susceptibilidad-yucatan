"""Funciones numéricas puras (sin GDAL), fáciles de probar por separado."""
from __future__ import annotations

import re
import numpy as np
from scipy.spatial import cKDTree


# ---------------------------------------------------------------------------
# Interpolación IDW + validación cruzada
# ---------------------------------------------------------------------------
def idw(xy_obs, v_obs, xy_obj, k=12, p=2.0, bloque=500_000):
    """Inverse Distance Weighting con k vecinos (kd-tree), por bloques."""
    xy_obs = np.asarray(xy_obs, float)
    v_obs = np.asarray(v_obs, float)
    k = int(min(k, len(v_obs)))
    arbol = cKDTree(xy_obs)
    out = np.empty(len(xy_obj), dtype=np.float32)
    for i in range(0, len(xy_obj), bloque):
        d, j = arbol.query(xy_obj[i:i + bloque], k=k)
        if k == 1:
            d, j = d[:, None], j[:, None]
        exacto = d[:, 0] < 1e-6
        w = 1.0 / np.maximum(d, 1e-6) ** p
        val = (w * v_obs[j]).sum(1) / w.sum(1)
        val[exacto] = v_obs[j[exacto, 0]]
        out[i:i + bloque] = val
    return out


def idw_loo(xy_obs, v_obs, k=12, p=2.0):
    """Predicción leave-one-out en cada estación (para validar y detectar atípicos)."""
    xy_obs = np.asarray(xy_obs, float)
    v_obs = np.asarray(v_obs, float)
    kk = int(min(k + 1, len(v_obs)))
    d, j = cKDTree(xy_obs).query(xy_obs, k=kk)
    d, j = d[:, 1:], j[:, 1:]          # quita la propia estación
    w = 1.0 / np.maximum(d, 1e-6) ** p
    return (w * v_obs[j]).sum(1) / w.sum(1)


def metricas(obs, pred):
    obs, pred = np.asarray(obs, float), np.asarray(pred, float)
    e = pred - obs
    r = np.corrcoef(obs, pred)[0, 1] if len(obs) > 2 and np.std(obs) > 0 else np.nan
    return {"n": int(len(obs)), "rmse": float(np.sqrt(np.mean(e ** 2))),
            "mae": float(np.mean(np.abs(e))), "sesgo": float(np.mean(e)),
            "r": float(r), "rmse_pct": float(np.sqrt(np.mean(e ** 2)) / np.mean(obs) * 100)}


def filtrar_atipicos(xy, v, z=3.5, k=12, p=2.0, escala_min_rel=0.08, max_frac=0.10):
    """Marca estaciones cuyo residuo LOO estandarizado supera z.

    Escala robusta = max(MAD, escala_min_rel × mediana): así un campo muy suave
    (MAD diminuto) no convierte en "atípicas" a las estaciones del borde.
    Se retira una estación por iteración (la peor) y como máximo max_frac del total.
    """
    xy, v = np.asarray(xy, float), np.asarray(v, float)
    ok = np.ones(len(v), bool)
    piso = escala_min_rel * np.median(np.abs(v))
    if len(v) > 5000:
        # malla densa: una sola pasada vectorizada, como máximo 1 % de nodos
        res = v - idw_loo(xy, v, k, p)
        dev = np.abs(res - np.median(res))
        escala = max(np.median(dev) * 1.4826, piso, 1e-9)
        z_obs = dev / escala
        tope = np.sort(z_obs)[-max(1, len(v) // 100)]
        ok[(z_obs > z) & (z_obs >= tope)] = False
        return ok
    for _ in range(int(np.ceil(max_frac * len(v)))):
        if ok.sum() < 6:
            break
        res = v[ok] - idw_loo(xy[ok], v[ok], k, p)
        dev = np.abs(res - np.median(res))
        escala = max(np.median(dev) * 1.4826, piso, 1e-9)
        peor = int(np.argmax(dev))
        if dev[peor] / escala <= z:
            break
        ok[np.flatnonzero(ok)[peor]] = False
    return ok


# ---------------------------------------------------------------------------
# Detección de columnas en tablas de clima
# ---------------------------------------------------------------------------
CANDIDATOS = {
    "lon": ["lon", "longitud", "longitude", "long", "x", "utm_x", "este", "coord_x"],
    "lat": ["lat", "latitud", "latitude", "y", "utm_y", "norte", "coord_y"],
    "precip": ["precip", "precipitacion", "precipitación", "prec", "pr", "lluvia",
               "rain", "prcp", "pp", "ppt", "rr"],
    "fecha": ["fecha", "date", "time", "datetime", "dia", "día"],
}


def detectar_columnas(columnas):
    """Empareja por nombre EXACTO (sin mayúsculas) y luego por prefijo/sufijo,
    nunca por subcadena suelta (el error original: 'x' coincidía con 'tmax')."""
    norm = {c: re.sub(r"[^a-z0-9_áéíóú]", "", c.lower()) for c in columnas}
    res = {}
    for clave, cands in CANDIDATOS.items():
        hallada = None
        for cand in cands:                       # 1) exacto
            hallada = next((c for c, n in norm.items() if n == cand), None)
            if hallada:
                break
        if not hallada:                          # 2) token delimitado por _
            for cand in cands:
                patron = re.compile(rf"(^|_){re.escape(cand)}(_|$)")
                hallada = next((c for c, n in norm.items() if patron.search(n)), None)
                if hallada:
                    break
        res[clave] = hallada
    return res


def parsear_fechas(serie):
    """Convierte una columna de fechas en cualquiera de los formatos habituales.

    El error que producía precip_1970.tif: pd.to_datetime(20231120) interpreta el
    número como nanosegundos desde 1970. Aquí se reconocen:
      - enteros/strings AAAAMMDD
      - época Unix en segundos o milisegundos
      - texto ISO (2023-11-20) o día/mes/año (20/11/2023)
    """
    import pandas as pd
    s = serie
    if pd.api.types.is_datetime64_any_dtype(s):
        return pd.to_datetime(s).dt.tz_localize(None) if getattr(s.dt, "tz", None) else s
    num = pd.to_numeric(s, errors="coerce")
    if num.notna().mean() > 0.9:
        v = num.dropna()
        if v.between(19000101, 21001231).all():
            return pd.to_datetime(num.astype("Int64").astype(str), format="%Y%m%d", errors="coerce")
        if v.median() > 1e11:
            return pd.to_datetime(num, unit="ms", errors="coerce")
        if v.median() > 1e8:
            return pd.to_datetime(num, unit="s", errors="coerce")
        return pd.Series(pd.NaT, index=s.index)
    txt = s.astype(str).str.strip()
    iso = pd.to_datetime(txt, errors="coerce", format="ISO8601")
    if iso.notna().mean() > 0.9:
        return iso
    return pd.to_datetime(txt, errors="coerce", dayfirst=True)


def fecha_desde_nombre(nombre: str):
    m = re.search(r"((?:19|20)\d{2})[-_]?([01]\d)[-_]?([0-3]\d)", nombre)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


# ---------------------------------------------------------------------------
# Clasificación
# ---------------------------------------------------------------------------
def clasificar(indice, umbrales, invertido=False):
    """Clases 1..4 con umbrales fijos [q1,q2,q3]; 0 = sin dato."""
    out = np.zeros(indice.shape, dtype=np.uint8)
    ok = np.isfinite(indice)
    c = np.digitize(indice[ok], umbrales, right=True) + 1   # 1..4
    if invertido:
        c = 5 - c
    out[ok] = c
    return out


# ---------------------------------------------------------------------------
# Teselado XYZ (Web Mercator) sin dependencias de GDAL
# ---------------------------------------------------------------------------
ORIGEN = 20037508.342789244


def tile_bounds(z, x, y):
    t = 2 * ORIGEN / 2 ** z
    minx = -ORIGEN + x * t
    maxy = ORIGEN - y * t
    return minx, maxy - t, minx + t, maxy


def tiles_para_bounds(minx, miny, maxx, maxy, z):
    t = 2 * ORIGEN / 2 ** z
    x0 = int(np.floor((minx + ORIGEN) / t))
    x1 = int(np.floor((maxx + ORIGEN) / t))
    y0 = int(np.floor((ORIGEN - maxy) / t))
    y1 = int(np.floor((ORIGEN - miny) / t))
    n = 2 ** z - 1
    for x in range(max(0, x0), min(n, x1) + 1):
        for y in range(max(0, y0), min(n, y1) + 1):
            yield x, y


def recortar_tile(arr, transform_3857, z, x, y, tam=256, nodata=0):
    """Muestrea (vecino más cercano) un ráster en EPSG:3857 para una tesela.

    transform_3857: tupla (x0, res_x, y0, res_y) con res_y negativo.
    Devuelve matriz tam x tam con valores del ráster o nodata.
    """
    x0, rx, y0, ry = transform_3857
    minx, miny, maxx, maxy = tile_bounds(z, x, y)
    px = (maxx - minx) / tam
    xs = minx + (np.arange(tam) + 0.5) * px
    ys = maxy - (np.arange(tam) + 0.5) * px
    cols = np.floor((xs - x0) / rx).astype(np.int64)
    rows = np.floor((ys - y0) / ry).astype(np.int64)
    vc = (cols >= 0) & (cols < arr.shape[1])
    vr = (rows >= 0) & (rows < arr.shape[0])
    out = np.full((tam, tam), nodata, dtype=arr.dtype)
    if not vc.any() or not vr.any():
        return out
    sub = arr[np.clip(rows, 0, arr.shape[0] - 1)][:, np.clip(cols, 0, arr.shape[1] - 1)]
    m = vr[:, None] & vc[None, :]
    out[m] = sub[m]
    return out


def png_paleta(clases: np.ndarray, colores: dict) -> bytes:
    """PNG en modo paleta con transparencia (teselas de pocos KB)."""
    import io
    from PIL import Image
    a = np.ascontiguousarray(clases.astype(np.uint8))
    im = Image.frombytes("P", (a.shape[1], a.shape[0]), a.tobytes())
    pal = [0, 0, 0] * 256
    for k, hexc in colores.items():
        h = hexc.lstrip("#")
        pal[k * 3:k * 3 + 3] = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    im.putpalette(pal)
    buf = io.BytesIO()
    trans = bytes([0] + [255] * 255)
    im.save(buf, format="PNG", optimize=True, transparency=trans)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Codificación compacta de la malla de resumen (para la web)
# ---------------------------------------------------------------------------
def clases_a_texto(clases: np.ndarray) -> str:
    """[1,2,4,0,...] -> '1240...' (un carácter por celda; gzip lo comprime ~10x)."""
    return "".join(map(str, np.clip(clases.astype(int), 0, 9)))
