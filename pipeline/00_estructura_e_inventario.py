"""
00 · Crea la estructura de carpetas y hace un inventario de los datos crudos.

Salida: Datos/04_Resultados/reportes/inventario_crudos.csv
No mueve ni borra nada.
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
import csv
from collections import Counter

import config as C


def main():
    C.asegurar_carpetas()
    print(f"Carpeta base: {C.BASE_DIR}")
    if not C.CRUDOS.exists():
        print(f"[!] No existe {C.CRUDOS}")
        return

    filas = []
    for carpeta in sorted(p for p in C.CRUDOS.iterdir() if p.is_dir()):
        ext = Counter(f.suffix.lower() for f in carpeta.rglob("*") if f.is_file())
        tam = sum(f.stat().st_size for f in carpeta.rglob("*") if f.is_file()) / 1e6
        filas.append({
            "carpeta": carpeta.name,
            "shp": ext.get(".shp", 0), "tif": ext.get(".tif", 0),
            "gpkg": ext.get(".gpkg", 0), "parquet": ext.get(".parquet", 0),
            "otros": sum(ext.values()) - sum(ext.get(e, 0) for e in [".shp", ".tif", ".gpkg", ".parquet"]),
            "MB": round(tam, 1),
        })

    salida = C.REPORTES / "inventario_crudos.csv"
    with open(salida, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0].keys()) if filas else ["carpeta"])
        w.writeheader()
        w.writerows(filas)

    print(f"\n{'carpeta':35s} {'shp':>5s} {'tif':>5s} {'gpkg':>5s} {'parq':>6s} {'MB':>9s}")
    for r in filas:
        print(f"{r['carpeta'][:35]:35s} {r['shp']:5d} {r['tif']:5d} {r['gpkg']:5d} {r['parquet']:6d} {r['MB']:9.1f}")

    print("\nVerificación de insumos configurados:")
    for k, v in C.ENTRADAS.items():
        for r in (v if isinstance(v, list) else [v]):
            print(f"  {k:22s} {'OK   ' if r.exists() else 'FALTA'}  {r}")
    n_parquet = len(list(C.ENTRADAS["clima_parquet"].rglob("*.parquet"))) if C.ENTRADAS["clima_parquet"].exists() else 0
    print(f"  {'parquets de clima':22s} {n_parquet:,} archivos")
    print(f"\nInventario guardado en {salida}")


if __name__ == "__main__":
    main()
