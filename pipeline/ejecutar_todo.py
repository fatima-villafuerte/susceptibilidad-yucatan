"""Ejecuta el pipeline en orden y, opcionalmente, publica en R2.

  python ejecutar_todo.py                 # todo (00 a 08)
  python ejecutar_todo.py 05              # retoma desde el paso 05
  python ejecutar_todo.py --publicar      # todo y sincroniza con R2
  python ejecutar_todo.py 07 --publicar   # solo regenera estadísticas/web y publica
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
import runpy
import sys
import time
from pathlib import Path

PASOS = ["00_estructura_e_inventario", "01_malla_referencia", "02_precipitacion", "03_fracturas",
         "04_ferroviario", "05_factores", "06_modelos", "07_estadisticas", "08_exportar_web"]

args = [a for a in sys.argv[1:] if not a.startswith("--")]
publicar = "--publicar" in sys.argv
desde = args[0] if args else "00"
aqui = Path(__file__).parent
sys.path.insert(0, str(aqui))
if publicar:
    PASOS.append("09_subir_r2")

for paso in PASOS:
    if paso[:2] < desde:
        continue
    print(f"\n{'=' * 70}\n {paso}\n{'=' * 70}")
    t = time.time()
    sys.argv = [paso]
    runpy.run_path(str(aqui / f"{paso}.py"), run_name="__main__")
    print(f"   ({time.time() - t:.0f} s)")
print("\nListo." + ("" if publicar else " Para publicar: python 09_subir_r2.py"))
