"""
09 · Sincroniza Datos/05_Web con Cloudflare R2 (subida incremental y automática).

Cómo funciona:
  1. Calcula un manifiesto local (hash MD5 de cada archivo, tal como se sube).
  2. Descarga el manifiesto que quedó en R2 la vez anterior (manifest.json).
  3. Sube SOLO lo nuevo o modificado, en paralelo.
  4. Escribe una "version" (hash del contenido) en catalog.json; la web y el
     chatbot la usan para no servir datos viejos desde la caché.
  5. Sube manifest.json y, al final, catalog.json: mientras se suben los
     archivos, la web sigue usando la versión anterior completa.
  6. Con --limpiar borra del bucket lo que ya no existe localmente.

Credenciales en pipeline/.env (no se sube a Git):
  R2_ACCOUNT_ID=...
  R2_ACCESS_KEY_ID=...
  R2_SECRET_ACCESS_KEY=...
  R2_BUCKET=...

Uso:
  python 09_subir_r2.py --simular     # qué cambiaría, sin subir nada
  python 09_subir_r2.py               # sincroniza (la 1ª vez sube todo)
  python 09_subir_r2.py --limpiar     # además borra huérfanos
  python 09_subir_r2.py --forzar      # vuelve a subir todo
"""
import _entorno  # noqa: F401  (debe ir antes de rasterio/pyproj)
import argparse
import gzip
import hashlib
import json
import mimetypes
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import config as C

TIPOS = {".pmtiles": "application/vnd.pmtiles", ".geojson": "application/geo+json",
         ".json": "application/json", ".tif": "image/tiff", ".png": "image/png"}
COMPRIMIR = {".json", ".geojson"}
ESPECIALES = {"catalog.json", "manifest.json"}


def cargar_env(ruta=Path(__file__).with_name(".env")):
    if ruta.exists():
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def preparar(ruta: Path):
    """Bytes a subir + metadatos (gzip determinista para JSON/GeoJSON)."""
    datos = ruta.read_bytes()
    ext = ruta.suffix.lower()
    extra = {"ContentType": TIPOS.get(ext) or mimetypes.guess_type(ruta.name)[0] or "application/octet-stream",
             # los nombres no cambian entre versiones; la web añade ?v=<version> para invalidar caché
             "CacheControl": "public, max-age=86400"}
    if ext in COMPRIMIR:
        datos = gzip.compress(datos, compresslevel=9, mtime=0)
        extra["ContentEncoding"] = "gzip"
    return datos, extra


def construir_manifiesto(base: Path, prefijo=""):
    man = {}
    for f in sorted(base.rglob("*")):
        if not f.is_file() or f.name.startswith(("_", ".")):
            continue
        clave = f.relative_to(base).as_posix()
        if clave in ESPECIALES or not clave.startswith(prefijo):
            continue
        datos, _ = preparar(f)
        man[clave] = {"md5": hashlib.md5(datos).hexdigest(), "bytes": len(datos)}
    return man


def diferencias(local: dict, remoto: dict):
    subir = [k for k, v in local.items() if remoto.get(k, {}).get("md5") != v["md5"]]
    borrar = [k for k in remoto if k not in local]
    return subir, borrar


def version_de(man: dict):
    h = hashlib.sha1("".join(f"{k}:{v['md5']}" for k, v in sorted(man.items())).encode()).hexdigest()
    return h[:10]


def cliente():
    import boto3
    from botocore.config import Config
    return boto3.client("s3", endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
                        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
                        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
                        region_name="auto", config=Config(retries={"max_attempts": 5, "mode": "adaptive"},
                                                          max_pool_connections=16))


def manifiesto_remoto(s3, bucket):
    try:
        obj = s3.get_object(Bucket=bucket, Key="manifest.json")
        cuerpo = obj["Body"].read()
        if obj.get("ContentEncoding") == "gzip" or cuerpo[:2] == b"\x1f\x8b":
            cuerpo = gzip.decompress(cuerpo)
        return json.loads(cuerpo).get("archivos", {})
    except s3.exceptions.NoSuchKey:
        return {}
    except Exception as e:
        print(f"   (sin manifiesto remoto: {e.__class__.__name__}; se compararán todos los archivos)")
        return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simular", action="store_true")
    ap.add_argument("--limpiar", action="store_true")
    ap.add_argument("--forzar", action="store_true")
    ap.add_argument("--hilos", type=int, default=8)
    args = ap.parse_args()

    cargar_env()
    os.environ.setdefault("R2_BUCKET", C.R2.get("bucket") or "")
    W = C.WEB
    if not (W / "catalog.json").exists():
        sys.exit(f"[!] No existe {W / 'catalog.json'}. Ejecuta antes 07 y 08.")
    faltan = [v for v in ["R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"] if not os.environ.get(v)]
    if faltan and not args.simular:
        sys.exit(f"[!] Faltan credenciales en pipeline/.env: {', '.join(faltan)}")

    print("1. Manifiesto local...")
    local = construir_manifiesto(W)
    version = version_de(local)
    print(f"   {len(local):,} archivos · {sum(v['bytes'] for v in local.values()) / 1e6:,.1f} MB · versión {version}")

    s3 = None if args.simular and faltan else cliente()
    bucket = os.environ.get("R2_BUCKET")
    remoto = {} if (args.forzar or s3 is None) else manifiesto_remoto(s3, bucket)
    subir, borrar = diferencias(local, remoto)
    print(f"2. Cambios: {len(subir):,} por subir · {len(borrar):,} ya no existen localmente")
    for k in subir[:15]:
        print(f"   + {k}")
    if len(subir) > 15:
        print(f"   … y {len(subir) - 15} más")

    cat = json.loads((W / "catalog.json").read_text(encoding="utf-8"))
    cambia_catalogo = cat.get("version") != version
    if args.simular:
        print(f"\n(simulación) catálogo {'se actualizaría' if cambia_catalogo else 'sin cambios'} → versión {version}")
        return

    t0 = time.time()
    errores = []

    def put(clave):
        datos, extra = preparar(W / clave)
        s3.put_object(Bucket=bucket, Key=clave, Body=datos, **extra)
        return clave

    with ThreadPoolExecutor(max_workers=args.hilos) as ex:
        futuros = {ex.submit(put, k): k for k in subir}
        for i, fut in enumerate(as_completed(futuros), 1):
            try:
                fut.result()
            except Exception as e:
                errores.append((futuros[fut], str(e)))
            if i % 50 == 0 or i == len(futuros):
                print(f"   {i:,}/{len(futuros):,} subidos")
    if errores:
        for k, e in errores[:10]:
            print(f"   [x] {k}: {e}")
        sys.exit(f"[!] {len(errores)} archivos fallaron; el catálogo NO se actualizó. Vuelve a ejecutar.")

    print("3. Publicando versión...")
    cat["version"] = version
    cat["publicado"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cat["url_datos"] = C.R2.get("url_publica")
    (W / "catalog.json").write_text(json.dumps(cat, ensure_ascii=False, indent=2), encoding="utf-8")
    man = {"version": version, "publicado": cat["publicado"], "archivos": local}
    s3.put_object(Bucket=bucket, Key="manifest.json", Body=gzip.compress(json.dumps(man).encode(), mtime=0),
                  ContentType="application/json", ContentEncoding="gzip", CacheControl="no-cache")
    datos, extra = preparar(W / "catalog.json")
    extra["CacheControl"] = "no-cache, max-age=0"
    s3.put_object(Bucket=bucket, Key="catalog.json", Body=datos, **extra)

    if args.limpiar and borrar:
        for i in range(0, len(borrar), 1000):
            s3.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in borrar[i:i + 1000]]})
        print(f"   {len(borrar):,} archivos huérfanos borrados")
    elif borrar:
        print(f"   ({len(borrar):,} huérfanos en el bucket; usa --limpiar para borrarlos)")

    print(f"\nListo en {time.time() - t0:.0f} s · versión {version} publicada en {C.R2.get('url_publica')}")
    print(f"Prueba: {C.R2.get('url_publica')}/catalog.json")


if __name__ == "__main__":
    main()
