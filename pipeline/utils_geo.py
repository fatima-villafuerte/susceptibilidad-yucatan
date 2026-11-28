"""Funciones geoespaciales compartidas por todos los scripts."""
from __future__ import annotations

import json
import unicodedata
from pathlib import Path

import numpy as np

import config as C


# ---------------------------------------------------------------------------
# Utilidades generales
# ---------------------------------------------------------------------------
def sin_acentos(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto))
    return "".join(ch for ch in texto if not unicodedata.combining(ch)).lower()


def es_texto(serie) -> bool:
    """True si la columna es de texto (object en pandas 2, 'str' en pandas 3)."""
    import pandas as pd
    if serie.name == "geometry":
        return False
    return serie.dtype == object or pd.api.types.is_string_dtype(serie.dtype)


def columnas_texto(df) -> list:
    return [c for c in df.columns if es_texto(df[c])]


def buscar(base: Path, patron: str) -> list[Path]:
    return sorted(Path(base).rglob(patron))

def _limpiar_json(o):
    """NaN/Infinito -> null (el JSON del navegador no acepta NaN)."""
    import math
    if isinstance(o, float):
        return None if (math.isnan(o) or math.isinf(o)) else o
    if isinstance(o, dict):
        return {k: _limpiar_json(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_limpiar_json(v) for v in o]
    if hasattr(o, "item"):          # números de numpy
        return _limpiar_json(o.item())
    return o


def guardar_json(ruta: Path, obj, compacto=False):
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    obj = _limpiar_json(obj)
    with open(ruta, "w", encoding="utf-8") as f:
        if compacto:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        else:
            json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)


def leer_json(ruta: Path):
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def norm_pct(valores: np.ndarray, p_lo=2, p_hi=98, inv=False, vmin=None, vmax=None):
    """Normaliza 0-1 por percentiles (robusto a atípicos). Ignora NaN."""
    v = valores[np.isfinite(valores)]
    if vmin is None or vmax is None:
        if v.size == 0:
            return np.zeros_like(valores, dtype=np.float32), (0.0, 1.0)
        vmin, vmax = np.percentile(v, [p_lo, p_hi])
    if vmax <= vmin:
        out = np.full_like(valores, 0.5, dtype=np.float32)
    else:
        out = np.clip((valores - vmin) / (vmax - vmin), 0, 1).astype(np.float32)
    if inv:
        out = 1.0 - out
    out[~np.isfinite(valores)] = np.nan
    return out, (float(vmin), float(vmax))


# ---------------------------------------------------------------------------
# Malla de referencia
# ---------------------------------------------------------------------------
def cargar_malla():
    """Devuelve dict con perfil, transform, shape, crs y máscara del estado."""
    import rasterio
    ruta = C.MALLA / "mascara.tif"
    if not ruta.exists():
        raise FileNotFoundError("No existe la malla. Ejecuta primero 01_malla_referencia.py")
    with rasterio.open(ruta) as src:
        mascara = src.read(1) == 1
        perfil = src.profile.copy()
        return {
            "perfil": perfil, "transform": src.transform, "shape": src.shape,
            "crs": src.crs, "mascara": mascara, "bounds": src.bounds,
            "res": src.transform.a,
        }


def perfil_salida(malla, dtype="float32", nodata=np.nan):
    p = malla["perfil"].copy()
    p.update(driver="GTiff", dtype=dtype, count=1, nodata=nodata,
             compress="deflate", tiled=True, blockxsize=256, blockysize=256)
    return p


def guardar_tif(ruta: Path, arr: np.ndarray, malla, dtype="float32", nodata=np.nan,
                colormap: dict | None = None, descripcion: str | None = None):
    import rasterio
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    p = perfil_salida(malla, dtype, nodata)
    with rasterio.open(ruta, "w", **p) as dst:
        dst.write(arr.astype(dtype), 1)
        if colormap:
            dst.write_colormap(1, colormap)
        if descripcion:
            dst.set_band_description(1, descripcion)


def leer_tif_malla(ruta: Path, malla=None) -> np.ndarray:
    """Lee un tif que YA está en la malla de trabajo (float32, nodata->NaN)."""
    import rasterio
    with rasterio.open(ruta) as src:
        arr = src.read(1).astype(np.float32)
        if src.nodata is not None and not np.isnan(src.nodata):
            arr[arr == src.nodata] = np.nan
    if malla is not None:
        if arr.shape != malla["shape"]:
            raise ValueError(f"{ruta} no coincide con la malla de trabajo")
        arr[~malla["mascara"]] = np.nan
    return arr


def remuestrear_a_malla(ruta_src: Path, malla, metodo="average", nodata_src=None,
                        validos=None) -> np.ndarray:
    """Reproyecta/remuestrea cualquier ráster a la malla de trabajo.

    metodo: 'average' (continuos), 'mode' o 'nearest' (categóricos), 'bilinear'.
    validos: función opcional f(arr)->bool para marcar valores inválidos en origen
             (p.ej. lambda a: a > -500 para el DEM).
    Usa GDAL por bloques, así que no carga el ráster de 15 m completo en memoria.
    """
    import rasterio
    from rasterio.warp import reproject, Resampling
    from rasterio.vrt import WarpedVRT  # noqa: F401  (se deja disponible)

    dst = np.full(malla["shape"], np.nan, dtype=np.float32)
    with rasterio.open(ruta_src) as src:
        nd = nodata_src if nodata_src is not None else src.nodata
        if validos is not None:
            # Se necesita leer para marcar inválidos; se hace por ventanas
            # para no reventar memoria con rásters de 15 m.
            import tempfile, os
            tmp = Path(tempfile.gettempdir()) / f"_tmp_valid_{Path(ruta_src).stem}.tif"
            prof = src.profile.copy()
            prof.update(dtype="float32", nodata=-99999.0, compress="deflate",
                        tiled=True, blockxsize=512, blockysize=512, BIGTIFF="IF_SAFER")
            with rasterio.open(tmp, "w", **prof) as t:
                for _, win in src.block_windows(1):
                    a = src.read(1, window=win).astype(np.float32)
                    a[~validos(a)] = -99999.0
                    if nd is not None:
                        a[a == nd] = -99999.0
                    t.write(a, 1, window=win)
            ruta_src_ok, nd = tmp, -99999.0
        else:
            ruta_src_ok = ruta_src
    with rasterio.open(ruta_src_ok) as src:
        reproject(
            source=rasterio.band(src, 1), destination=dst,
            src_nodata=nd, dst_nodata=np.nan,
            dst_transform=malla["transform"], dst_crs=malla["crs"],
            resampling=getattr(Resampling, metodo), num_threads=2,
        )
    if validos is not None:
        try:
            os.remove(ruta_src_ok)
        except OSError:
            pass
    dst[~malla["mascara"]] = np.nan
    return dst


def rc_desde_xy(transform, x, y):
    """Fila/columna (enteros) de coordenadas en el CRS de la malla."""
    col = np.floor((np.asarray(x) - transform.c) / transform.a).astype(np.int64)
    row = np.floor((np.asarray(y) - transform.f) / transform.e).astype(np.int64)
    return row, col


def xy_centros(malla, solo_mascara=True):
    """Coordenadas de los centros de celda (en el CRS de la malla)."""
    t = malla["transform"]
    if solo_mascara:
        rows, cols = np.nonzero(malla["mascara"])
    else:
        rows, cols = np.indices(malla["shape"]).reshape(2, -1)
    x = t.c + (cols + 0.5) * t.a
    y = t.f + (rows + 0.5) * t.e
    return x, y, rows, cols


# ---------------------------------------------------------------------------
# Vectores
# ---------------------------------------------------------------------------
def adivinar_crs(gdf):
    """Asigna CRS cuando el SHP no trae .prj, usando el rango de coordenadas."""
    if gdf.crs is not None:
        return gdf, str(gdf.crs)
    minx, miny, maxx, maxy = gdf.total_bounds
    if -180 <= minx <= 180 and -90 <= miny <= 90:
        crs = "EPSG:4326"
    elif 100_000 <= minx <= 900_000 and 1_500_000 <= miny <= 3_500_000:
        crs = "EPSG:32616"      # UTM 16N (cartas INEGI de la península)
    else:
        crs = "EPSG:6372"       # Lambert INEGI
    gdf = gdf.set_crs(crs)
    return gdf, f"{crs} (asignado por rango de coordenadas)"


def leer_vector(ruta: Path, mask=None):
    """Lee SHP/GPKG con reintento de codificación (INEGI suele usar latin-1).

    mask: GeoDataFrame opcional; solo se leen los elementos que lo tocan
    (útil para capas nacionales). Si el archivo no trae .prj se lee completo.
    """
    import geopandas as gpd
    kw = {}
    if mask is not None and (Path(ruta).suffix == ".gpkg" or Path(ruta).with_suffix(".prj").exists()):
        kw["mask"] = mask
    try:
        gdf = gpd.read_file(ruta, **kw)
        # Texto con caracteres rotos -> reintentar latin-1
        txt = gdf[columnas_texto(gdf)]
        if len(txt.columns) and txt.astype(str).apply(lambda s: s.str.contains("Ã|�")).any().any():
            gdf = gpd.read_file(ruta, encoding="latin1", **kw)
    except UnicodeDecodeError:
        gdf = gpd.read_file(ruta, encoding="latin1", **kw)
    gdf, crs_txt = adivinar_crs(gdf)
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()
    return gdf, crs_txt


def poligono_estado(buffer_m=0):
    """Polígono del estado (EPSG de trabajo) a partir de los municipios."""
    import geopandas as gpd
    mun = gpd.read_file(C.MALLA / "municipios.gpkg")
    geom = mun.union_all() if hasattr(mun, "union_all") else mun.unary_union
    if buffer_m:
        geom = geom.buffer(buffer_m)
    return gpd.GeoDataFrame(geometry=[geom], crs=mun.crs)


def rasterizar_longitud(geoms, malla_t, shape, paso_m=None):
    """Longitud de líneas (m) por celda, muestreando puntos a lo largo de cada línea.

    geoms: array de LineString (shapely 2) en el CRS de la malla.
    Devuelve matriz float32 con metros de línea dentro de cada celda.
    """
    import shapely
    res = malla_t.a
    paso = paso_m or res / 4
    geoms = np.asarray(shapely.get_parts(np.asarray(geoms, dtype=object)))
    geoms = geoms[shapely.get_type_id(geoms) == 1]  # LineString
    largo = shapely.length(geoms)
    n = np.maximum(1, np.ceil(largo / paso).astype(np.int64))
    idx = np.repeat(np.arange(len(geoms)), n)
    # posición del k-ésimo punto (centro de cada tramo)
    inicio = np.repeat(np.cumsum(n) - n, n)
    k = np.arange(idx.size) - inicio
    dist = (k + 0.5) * (largo[idx] / n[idx])
    pts = shapely.line_interpolate_point(geoms[idx], dist)
    xy = shapely.get_coordinates(pts)
    peso = (largo / n)[idx]
    row, col = rc_desde_xy(malla_t, xy[:, 0], xy[:, 1])
    ok = (row >= 0) & (row < shape[0]) & (col >= 0) & (col < shape[1])
    out = np.zeros(shape, dtype=np.float64)
    np.add.at(out, (row[ok], col[ok]), peso[ok])
    return out.astype(np.float32)


def kernel_disco(radio_celdas: float) -> np.ndarray:
    r = int(np.ceil(radio_celdas))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    return ((xx ** 2 + yy ** 2) <= radio_celdas ** 2).astype(np.float32)


def densidad_lineal(longitud_m: np.ndarray, res_m: float, radio_m: float) -> np.ndarray:
    """Densidad lineal (km/km²) con ventana circular de radio_m."""
    from scipy.signal import fftconvolve
    k = kernel_disco(radio_m / res_m)
    suma = fftconvolve(longitud_m.astype(np.float64), k, mode="same")
    area_m2 = k.sum() * res_m ** 2
    dens = np.clip(suma, 0, None) / area_m2 * 1000.0   # m/m² -> km/km²
    return dens.astype(np.float32)


def colormap_clases():
    cm = {0: (0, 0, 0, 0)}
    for k, v in C.CLASES.items():
        h = v["color"].lstrip("#")
        cm[k] = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (255,)
    return cm
