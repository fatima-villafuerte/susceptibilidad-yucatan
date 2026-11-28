"""Se importa ANTES que rasterio/pyproj en todos los scripts.

PostgreSQL/PostGIS en Windows define PROJ_LIB (y a veces GDAL_DATA) apuntando a
sus propias copias antiguas de proj.db. rasterio las toma y falla con:
  "proj.db contains DATABASE.LAYOUT.VERSION.MINOR = 2 whereas a number >= 6 is expected"
Quitando esas variables (solo en este proceso; PostGIS no se ve afectado),
rasterio y pyproj usan los datos que traen sus propios paquetes.
"""
import os

for _var in ("PROJ_LIB", "PROJ_DATA", "GDAL_DATA"):
    _v = os.environ.get(_var, "")
    if _v and any(k in _v.lower() for k in ("postgis", "postgresql", "qgis", "osgeo4w", "arcgis")):
        os.environ.pop(_var, None)
