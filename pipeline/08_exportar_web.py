"""
08 · Exporta todo lo que consume la página web a Datos/05_Web/.

  tiles/<modelo>/<modelo>_<periodo>.pmtiles   teselas PNG (z6-12) en un solo archivo
  tiles/insumos/<capa>.pmtiles                lluvia, fracturas, elevación (para revisar calibración)
  cog/<modelo>/<modelo>_<periodo>.tif         GeoTIFF optimizado (descarga / QGIS)
  vectores/*.geojson                          municipios, vías férreas, fracturas, cenotes, pozos
  stats/*.json                                (los genera 07_estadisticas.py)
  catalog.json                                índice que lee la web

PMTiles requiere:  pip install pmtiles
Si no está instalado, se escriben teselas sueltas {z}/{x}/{y}.png (también
funcionan en R2, solo son muchos archivos).

Uso:
  python 08_exportar_web.py
  python 08_exportar_web.py --extra "D:/ruta/Modelos_Anuales"   # publicar TIF de modelos antiguos
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
import argparse
import shutil
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
import rasterio.shutil
from rasterio.warp import calculate_default_transform, reproject, Resampling

import config as C
import utils_geo as U
import utils_num as N

try:
    from pmtiles.writer import Writer
    from pmtiles.tile import zxy_to_tileid, TileType, Compression
    HAY_PMTILES = True
except ImportError:
    HAY_PMTILES = False

DESCRIPCION = {
    "ahp": "Suma ponderada de 6 factores normalizados con pesos fijos de un análisis jerárquico (AHP).",
    "fuzzy": "Combina el factor de flujo preferencial más fuerte (cenotes, fracturas o uso antrópico) "
             "con el producto suelo × lluvia × elevación; resalta zonas donde basta un factor crítico.",
    "cop": "Adaptación del método COP (Concentración de flujo, cubierta Protectora, Precipitación) "
           "diseñado para acuíferos kársticos.",
    "calibrado": "Suma ponderada cuyos pesos se ajustaron para maximizar la correlación con nitratos "
                 "(N-NO3) medidos en pozos, validada con 5 particiones.",
}

RAMPAS = {
    "lluvia": ["#f7fbff", "#deebf7", "#c6dbef", "#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08519c", "#08306b"],
    "fracturas": ["#fff5eb", "#fee6ce", "#fdd0a2", "#fdae6b", "#fd8d3c", "#f16913", "#d94801", "#a63603", "#7f2704"],
    "elevacion": ["#1a9850", "#66bd63", "#a6d96a", "#d9ef8b", "#fee08b", "#fdae61", "#f46d43", "#d73027", "#a50026"],
}


# ---------------------------------------------------------------------------
class EscritorTeselas:
    def __init__(self, ruta_base: Path, bounds_ll, zmin, zmax):
        self.ruta = ruta_base
        self.bounds = bounds_ll
        self.zmin, self.zmax = zmin, zmax
        self.teselas = []

    def agregar(self, z, x, y, png):
        self.teselas.append((z, x, y, png))

    def cerrar(self):
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        if HAY_PMTILES:
            ruta = self.ruta.with_suffix(".pmtiles")
            datos = sorted(((zxy_to_tileid(z, x, y), png) for z, x, y, png in self.teselas), key=lambda t: t[0])
            with open(ruta, "wb") as f:
                w = Writer(f)
                for tid, png in datos:
                    w.write_tile(tid, png)
                b = self.bounds
                w.finalize({
                    "tile_type": TileType.PNG, "tile_compression": Compression.NONE,
                    "min_zoom": self.zmin, "max_zoom": self.zmax,
                    "min_lon_e7": int(b[0] * 1e7), "min_lat_e7": int(b[1] * 1e7),
                    "max_lon_e7": int(b[2] * 1e7), "max_lat_e7": int(b[3] * 1e7),
                    "center_zoom": self.zmin + 2,
                    "center_lon_e7": int((b[0] + b[2]) / 2 * 1e7), "center_lat_e7": int((b[1] + b[3]) / 2 * 1e7),
                }, {"name": self.ruta.stem, "attribution": "Tesis Vulnerabilidad Kárstica Yucatán"})
            return ruta, "pmtiles"
        carpeta = self.ruta.with_suffix("")
        if carpeta.exists():
            shutil.rmtree(carpeta)
        for z, x, y, png in self.teselas:
            p = carpeta / str(z) / str(x) / f"{y}.png"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(png)
        return carpeta, "xyz"


def a_3857(ruta_tif, valores_int=True):
    """Reproyecta un ráster de clases (uint8) a Web Mercator en memoria."""
    with rasterio.open(ruta_tif) as src:
        t, w, h = calculate_default_transform(src.crs, "EPSG:3857", src.width, src.height, *src.bounds)
        dst = np.zeros((h, w), np.uint8)
        reproject(rasterio.band(src, 1), dst, src_nodata=0, dst_nodata=0, dst_transform=t,
                  dst_crs="EPSG:3857", resampling=Resampling.nearest)
    return dst, (t.c, t.a, t.f, t.e)


def teselar(arr3857, tr, colores, ruta_salida, bounds_ll):
    zmin, zmax = C.WEB_CFG["zoom_min"], C.WEB_CFG["zoom_max"]
    x0, rx, y0, ry = tr
    minx, maxy = x0, y0
    maxx, miny = x0 + rx * arr3857.shape[1], y0 + ry * arr3857.shape[0]
    esc = EscritorTeselas(ruta_salida, bounds_ll, zmin, zmax)
    for z in range(zmin, zmax + 1):
        for x, y in N.tiles_para_bounds(minx, miny, maxx, maxy, z):
            t = N.recortar_tile(arr3857, tr, z, x, y)
            if t.any():
                esc.agregar(z, x, y, N.png_paleta(t, colores))
    return esc.cerrar(), len(esc.teselas)


def a_cog(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        rasterio.shutil.copy(src, dst, driver="COG", compress="DEFLATE")
    except Exception:
        shutil.copy(src, dst)


def cuantizar(arr, bins):
    q = np.zeros(arr.shape, np.uint8)
    ok = np.isfinite(arr)
    q[ok] = np.digitize(arr[ok], bins[1:-1]) + 1
    return q


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--extra", help="carpeta con subcarpetas de modelos antiguos (<modelo>/<algo>_<año>.tif)")
    args = ap.parse_args()

    C.asegurar_carpetas()
    malla = U.cargar_malla()
    W = C.WEB
    if not HAY_PMTILES:
        print("[!] 'pmtiles' no está instalado: se generarán teselas XYZ sueltas (pip install pmtiles)")

    mun = gpd.read_file(C.MALLA / "municipios.gpkg")
    b_ll = mun.to_crs(4326).total_bounds.tolist()
    meta_mod = U.leer_json(C.VULN / "modelos_meta.json")
    colores = {k: v["color"] for k, v in C.CLASES.items()}

    catalogo = {
        "titulo": "Vulnerabilidad del acuífero kárstico de Yucatán",
        "generado": date.today().isoformat(),
        "bounds": [round(v, 4) for v in b_ll],
        "clases": [{"valor": k, **v} for k, v in C.CLASES.items()],
        "modelos": [], "periodos": meta_mod["periodos"], "periodo_referencia": meta_mod["periodo_referencia"],
        "modelo_default": C.MODELO_DEFAULT if C.MODELO_DEFAULT in meta_mod["modelos"] else next(iter(meta_mod["modelos"])),
        "rasters": {}, "insumos": [], "vectores": [],
        "stats": {"municipios": "stats/municipios.json", "malla": "stats/malla_1km.json"},
    }

    print("1. Mapas de vulnerabilidad -> teselas + COG")
    for mod, info in meta_mod["modelos"].items():
        catalogo["modelos"].append({"id": mod, "nombre": info["nombre"], "descripcion": DESCRIPCION.get(mod, ""),
                                    "pesos": info.get("pesos")})
        for p in meta_mod["periodos"]:
            src = C.VULN / mod / f"{mod}_{p}.tif"
            arr, tr = a_3857(src)
            (ruta, fmt), nt = teselar(arr, tr, colores, W / "tiles" / mod / f"{mod}_{p}", b_ll)
            a_cog(src, W / "cog" / mod / f"{mod}_{p}.tif")
            rel = ruta.relative_to(W).as_posix()
            catalogo["rasters"][f"{mod}|{p}"] = {"url": rel if fmt == "pmtiles" else rel + "/{z}/{x}/{y}.png",
                                                 "formato": fmt, "cog": f"cog/{mod}/{mod}_{p}.tif"}
            print(f"   {mod}_{p}: {nt} teselas")

    if args.extra:
        print("1b. Modelos adicionales (--extra)")
        for carpeta in sorted(Path(args.extra).iterdir()):
            if not carpeta.is_dir():
                continue
            mod = "x_" + U.sin_acentos(carpeta.name).replace(" ", "_")
            catalogo["modelos"].append({"id": mod, "nombre": f"{carpeta.name} (anterior)", "descripcion":
                                        "Resultado de una versión anterior del modelo (umbrales por cuartiles anuales)."})
            for tif in sorted(carpeta.glob("*.tif")):
                p = tif.stem.split("_")[-1]
                tmp = W / "_tmp.tif"
                with rasterio.open(tif) as s:   # clases 0..3 / nodata -1  ->  1..4 / 0
                    a = s.read(1).astype(np.int16)
                    prof = s.profile.copy()
                a = np.where(a < 0, 0, a + 1).astype(np.uint8)
                prof.update(dtype="uint8", nodata=0)
                with rasterio.open(tmp, "w", **prof) as d:
                    d.write(a, 1)
                arr, tr = a_3857(tmp)
                (ruta, fmt), nt = teselar(arr, tr, colores, W / "tiles" / mod / f"{mod}_{p}", b_ll)
                rel = ruta.relative_to(W).as_posix()
                catalogo["rasters"][f"{mod}|{p}"] = {"url": rel if fmt == "pmtiles" else rel + "/{z}/{x}/{y}.png",
                                                     "formato": fmt}
                if p not in catalogo["periodos"]:
                    catalogo["periodos"].append(p)
                tmp.unlink()
                print(f"   {mod}_{p}: {nt} teselas")

    print("2. Insumos continuos (para revisar la calibración en el mapa)")
    insumos = [
        ("lluvia", "Lluvia media anual", "mm", C.PRECIP / "precip_climatologia.tif", "lluvia"),
        ("fracturas", "Densidad de fracturas", "km/km²", C.FRACT / "fracturas_densidad_km_km2.tif", "fracturas"),
        ("elevacion", "Elevación", "m", C.MALLA / "dem_m.tif", "elevacion"),
    ]
    for iid, nombre, unidad, ruta, rampa in insumos:
        if not ruta.exists():
            continue
        arr = U.leer_tif_malla(ruta, malla)
        v = arr[np.isfinite(arr)]
        if iid == "fracturas":
            v = v[v > 0] if (v > 0).any() else v
        bins = np.unique(np.round(np.percentile(v, np.linspace(0, 100, 10)), 3))
        if len(bins) < 3:
            print(f"   {iid}: sin variación suficiente, se omite")
            continue
        q = cuantizar(arr, bins)
        if iid == "fracturas":
            q[np.isfinite(arr) & (arr <= 0)] = 0       # sin fracturas = transparente
        tmp = W / "_tmp.tif"
        U.guardar_tif(tmp, q, malla, dtype="uint8", nodata=0)
        a3, tr = a_3857(tmp)
        tmp.unlink()
        cols = {i + 1: c for i, c in enumerate(RAMPAS[rampa][:len(bins) - 1])}
        (r, fmt), nt = teselar(a3, tr, cols, W / "tiles" / "insumos" / iid, b_ll)
        rel = r.relative_to(W).as_posix()
        catalogo["insumos"].append({
            "id": iid, "nombre": nombre, "unidad": unidad, "formato": fmt,
            "url": rel if fmt == "pmtiles" else rel + "/{z}/{x}/{y}.png",
            "leyenda": [{"color": cols[i + 1], "etiqueta": f"{bins[i]:g} – {bins[i + 1]:g}"} for i in range(len(bins) - 1)],
        })
        print(f"   {iid}: {nt} teselas")

    print("3. Vectores")
    vd = W / "vectores"
    vd.mkdir(parents=True, exist_ok=True)
    tol = C.WEB_CFG["simplificar_municipios_m"]
    mw = mun[["cvegeo", "nombre", "geometry"]].copy()
    mw["geometry"] = mw.geometry.simplify(tol)
    mw.to_crs(4326).to_file(vd / "municipios.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)
    catalogo["vectores"].append({"id": "municipios", "nombre": "Municipios", "url": "vectores/municipios.geojson",
                                 "tipo": "poligonos", "visible": True})

    capas_f = C.FERRO / "capas_ferroviarias.json"
    if capas_f.exists():
        for i, cf in enumerate(U.leer_json(capas_f)):
            shutil.copy(C.FERRO / cf["archivo"], vd / cf["archivo"])
            catalogo["vectores"].append({"id": f"ferro_{cf['id']}", "nombre": f"Ferroviario · {cf.get('nombre', cf['id'])}",
                                         "url": f"vectores/{cf['archivo']}", "tipo": cf["tipo"],
                                         "campos": cf["campos"], "visible": cf.get("visible", i == 0),
                                         "grupo": "ferroviario", "es_via": cf.get("es_via", False)})
    if (C.FRACT / "fracturas_yucatan.gpkg").exists():
        fr = gpd.read_file(C.FRACT / "fracturas_yucatan.gpkg")
        fr = fr[fr.intersects(mun.union_all() if hasattr(mun, "union_all") else mun.unary_union)]
        fr["geometry"] = fr.geometry.simplify(20)
        fr.to_crs(4326).to_file(vd / "fracturas.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)
        catalogo["vectores"].append({"id": "fracturas", "nombre": "Fracturas y fallas",
                                     "url": "vectores/fracturas.geojson", "tipo": "lineas", "visible": False})
    ruta_cen = C.FACTORES / "cenotes_unificados.gpkg"
    if ruta_cen.exists():
        ce = gpd.read_file(ruta_cen).to_crs(4326)
        ce[["fuente", "geometry"]].to_file(vd / "cenotes.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)
        catalogo["vectores"].append({"id": "cenotes", "nombre": "Cenotes", "url": "vectores/cenotes.geojson",
                                     "tipo": "puntos", "campos": ["fuente"], "visible": False})
    pz = C.REPORTES / "pozos_nitratos_usados.csv"
    if pz.exists():
        d = pd.read_csv(pz)
        g = gpd.GeoDataFrame(d[["CLAVE SITIO", "N_NO3", "n"]].rename(columns={"CLAVE SITIO": "sitio"}).round(2),
                             geometry=gpd.points_from_xy(d.lon, d.lat), crs=4326)
        g.to_file(vd / "pozos_nitratos.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)
        catalogo["vectores"].append({"id": "pozos", "nombre": "Pozos N-NO3 (mg/L)", "url": "vectores/pozos_nitratos.geojson",
                                     "tipo": "puntos", "campos": ["sitio", "N_NO3", "n"], "visible": False})

    U.guardar_json(W / "catalog.json", catalogo)
    tam = sum(f.stat().st_size for f in W.rglob("*") if f.is_file()) / 1e6
    nf = sum(1 for f in W.rglob("*") if f.is_file())
    print(f"\nListo: {W} · {nf:,} archivos · {tam:,.1f} MB (límite gratuito de R2: 10 GB)")


if __name__ == "__main__":
    main()
