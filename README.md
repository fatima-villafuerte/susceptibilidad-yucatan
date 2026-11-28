# Vulnerabilidad del acuífero kárstico de Yucatán: pipeline, visor web y asistente

```
vulnerabilidad-yucatan/
├── pipeline/          Python: insumos → factores → modelos → estadísticas → web
│   ├── config.py      ← TODAS las rutas y parámetros (edita aquí, no en los scripts)
│   ├── 00 … 09        scripts numerados, se corren en orden
│   └── ejecutar_todo.py
├── web/               Sitio estático + función /api/chat (se publica en Vercel)
└── r2/cors.json       Política CORS del bucket
```

## 1. Qué se corrigió y por qué

| Problema en el código anterior | Efecto | Ahora |
|---|---|---|
| Columnas del clima detectadas por subcadena (`'x' in c` coincide con `tmax`, `'y'` con `day`) | La lluvia podía leerse de la columna equivocada | Coincidencia exacta o por token, o nombres fijos en `config.CLIMA` |
| Suma anual sin controlar días faltantes | Las estaciones con huecos aparecían "secas" (manchas) | Total = media diaria × días del año, solo con ≥ 80 % de días |
| Interpolación `nearest` | Polígonos de Voronoi con saltos | IDW en metros + validación cruzada leave-one-out (`reportes/precipitacion_validacion.csv`) |
| El script 19 tomaba `split('_')[1]` como año | Con `precip_mediana_2020.tif` el "año" era `mediana` | Un solo nombre: `precip_anual_AAAA.tif` |
| 3 versiones de fracturas; una tomaba **cualquier** `.shp` con "lg" en el nombre, sin filtrar contactos | Mezcla de contactos geológicos (y ahora también capas nuevas) | Solo `Fracturas/**/*lg.shp`, filtro por palabras clave, reporte de atributos |
| "Densidad" de fracturas que en realidad era distancia en píxeles | El factor dependía de la resolución | Densidad lineal real (km/km², radio 2.5 km) + distancia en metros |
| `02_Crudo_Edafologia.tif` numera los grupos de suelo en orden de aparición; el modelo 19 usaba 3 = más vulnerable | **El factor suelo era aleatorio** | Reclasificación explícita por grupo WRB (`config.SUELO`) |
| Cada año se clasificaba con sus propios cuartiles | Siempre 25 % por clase, así que comparar años no tenía sentido | Umbrales fijos del periodo de referencia, aplicados a todos los años |
| Calibración con nitratos evaluada con los mismos pozos | Correlación optimista | Validación 5-fold (Spearman en pozos no usados) |
| Malla de 15 m (~180 M píxeles por capa) | Lento y con poca memoria; sin ganar precisión con insumos 1:250 000 | Malla común de 100 m en EPSG:6372 |

Uso antrópico: el script 01 usaba `USOP_FOR_1M` (uso **potencial forestal**) y el 22b, las capas `USOP_*` (también uso potencial).
Ahora el factor sale de la huella de localidades del Marco Geoestadístico 2025 (`config.FACTOR_PARAMS["fuente_antro"] = "marco"`).
Si después consigues la Serie VII de Uso de Suelo y Vegetación de INEGI, sería aún mejor porque incluye agricultura y pastizales.

## 2. Instalación (Windows)

```bash
conda create -n karst -c conda-forge python=3.11 geopandas rasterio pyproj scipy pandas pyarrow openpyxl boto3
conda activate karst
pip install pmtiles
```

### Cómo se usan tus carpetas de `01_Crudos`

| Carpeta / archivo | Uso |
|---|---|
| `Marco geostadistico/31_yucatan/conjunto_de_datos/31mun.shp` | municipios, recorte de capas nacionales y estadísticas |
| `…/31l.shp` y `31lpr.shp` | **uso antrópico real** (huella de localidades 2025); sustituye a `USOP_*`, que es uso *potencial* |
| `Fracturas/*/conjunto_de_datos/*lg.shp` (F15-12, F16-7, F16-8, F16-10, F16-11) | fallas y fracturas; los `*pg.shp` se usan para medir qué parte del estado cubren las cartas |
| `702825675011_s`, `702825675035_s` en la raíz | **duplicados** de F16-10 y F16-7: se ignoran (el script 01 anterior los contaba dos veces) |
| `Ferroviario/RFN_2025.shp` | vías: km por municipio, distancia y exposición |
| `Ferroviario/ESTRUCTURA, NODO, ORIGEN_DESTINO, PLACA_KILOMETRICA` | capas de consulta en el visor (no suman km) |
| `Ecosistemas_karsticos_de_Yucatan/CENOTES_SDS2021_YUC.shp` + `cenotes_yucatan.gpkg` | se combinan y se eliminan duplicados a < 50 m |
| `edafologia/…/cdv_edaf_esc_250k_serie II_cont_nac.shp` | factor suelo (se lee solo el recuadro de Yucatán) |
| `Datos_Limpios_Yucatan.xlsx` | nitratos para calibrar y validar |
| `clima_anual/*.tif`, `clima_mensual/*.tif` | **ya no se usan**: se regeneran desde los parquet. El `precip_1970.tif` salió de fechas numéricas (20231120) que pandas lee como nanosegundos desde 1970 |

Solo necesitas desempaquetar `31_yucatan` del Marco Geoestadístico; los zips de los otros estados no se usan.

### Si tienes PostgreSQL/PostGIS, QGIS u OSGeo4W instalados
Esos programas definen `PROJ_LIB` con un `proj.db` antiguo y rasterio falla con *"DATABASE.LAYOUT.VERSION.MINOR = 2"*.
Todos los scripts importan primero `_entorno.py`, que quita esa variable **solo para el pipeline** (PostGIS no se entera).

### Espacio en disco
`clima_anual` (50 GB) y `clima_mensual` (17 GB) son TIF a 15 m de la versión anterior. Ya no se usan:
cuando confirmes los nuevos resultados puedes borrarlos y recuperar ~67 GB.

## 3. Ejecutar el pipeline

```bash
cd pipeline
python 02_precipitacion.py --inspeccionar   # 1º: confirma las columnas de los parquet
python ejecutar_todo.py                     # o paso a paso: python 01_malla_referencia.py, etc.
python ejecutar_todo.py 05                  # retomar desde un paso
```

| Paso | Qué revisar al terminar |
|---|---|
| 00 inventario | `reportes/inventario_crudos.csv`: que estén todos los insumos |
| 01 malla | número de municipios (106) y rango del DEM |
| 02 precipitación | `precipitacion_validacion.csv`: RMSE-CV < 15 %, media estatal 900–1 200 mm; gradiente NO seco → SE húmedo |
| 03 fracturas | `fracturas_atributos.csv`: que el filtro tome fallas y fracturas y no contactos |
| 04 ferroviario | `ferroviario_metadatos.md`: es la documentación de la capa que no tenía metadatos |
| 05 factores | tabla de superficie por grupo de suelo; grupos "sin regla" |
| 06 modelos | `metricas_modelos.csv`: % por clase y ρ de Spearman con N-NO3 por modelo |
| 07–08 | tamaño de `Datos/05_Web` (debe quedar muy por debajo de 10 GB) |

Para publicar también los mapas viejos del script 19 (para comparar):
`python 08_exportar_web.py --extra "…/Datos/03_Mapas_Crudos/Modelos_Anuales"`

## 4. Arquitectura gratuita recomendada

```
 Navegador ──► Vercel (HTML/JS estático + /api/chat) ──► LLM gratuito (Groq o Gemini)
     │                         │
     └──────► Cloudflare R2 ◄──┘  (PMTiles, GeoJSON, JSON de estadísticas)
```

- **Cloudflare R2**: los mapas como PMTiles (un archivo por mapa, leído por rangos) y los JSON.
  El plan gratuito incluye 10 GB al mes y la salida de datos no se cobra.
- **Vercel**: sirve la página y ejecuta `api/chat.js` como función serverless, que guarda la clave del LLM.
- **Render: no hace falta.** El chatbot no necesita un servidor Python porque todas las estadísticas
  se precalculan, y el resumen de las zonas dibujadas se hace en el navegador con la malla de 1 km.
  El plan gratuito de Render se apaga tras 15 min sin tráfico y la primera petición tarda en volver.
  Solo valdría la pena si después quieres cálculos al vuelo con rasterio.
- **LLM**: `api/chat.js` usa el formato de OpenAI, así que basta con cambiar 3 variables para usar otro proveedor.
  Groq (Llama 3.3 70B, muy rápido) o Google Gemini tienen planes gratuitos con límites por minuto y por día.

## 5. Cloudflare R2 y publicación automática

Tu bucket público: `https://pub-5072af8c33b44a75811bcb71a989b296.r2.dev` (ya está en `config.py` y `web/js/config.js`).

**Una sola vez:**
1. Bucket → *Settings → CORS policy*: pega `r2/cors.json` y cambia `TU-PROYECTO.vercel.app` por tu dominio de Vercel.
   Sin CORS, el navegador no puede leer los PMTiles ni los JSON. El backend del chat no lo necesita.
2. *R2 → Manage API tokens → Create API token* (Object Read & Write, solo ese bucket).
3. Copia `pipeline/.env.ejemplo` como `pipeline/.env` y llena `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`,
   `R2_SECRET_ACCESS_KEY` y `R2_BUCKET` (el nombre del bucket, no la URL). `.env` está en `.gitignore`.

**Cada vez que actualices capas:**
```bash
python ejecutar_todo.py --publicar        # regenera todo y sincroniza
python ejecutar_todo.py 06 --publicar     # p. ej. si solo cambiaste pesos de modelos
python 09_subir_r2.py --simular           # ver qué cambiaría sin subir nada
python 09_subir_r2.py --limpiar           # además borra del bucket lo que ya no existe
```

Cómo funciona la sincronización:
- Compara hashes con el `manifest.json` que dejó la publicación anterior y **sube solo lo que cambió**, en paralelo.
  La primera vez lo sube todo; si nada cambió, solo actualiza dos archivos pequeños.
- Escribe una `version` (hash del contenido) en `catalog.json` y lo sube **al final**: mientras tanto,
  la web sigue usando la versión anterior completa.
- La web pide los datos con `?v=<version>` y el backend del chat revisa el catálogo cada minuto y solo
  vuelve a descargar las estadísticas si la versión cambió. No hay que redesplegar Vercel al actualizar capas.
- Si falla algún archivo, el catálogo no se actualiza; vuelve a ejecutar y retoma donde se quedó.

La URL `r2.dev` está pensada para desarrollo y tiene límite de tasa. Si el visor se va a usar mucho,
conecta un dominio propio al bucket y cambia la URL en `config.py` y `web/js/config.js`.

## 6. Vercel

1. Sube el proyecto a GitHub. **No** subas `Datos/` (ver `.gitignore`).
2. `web/js/config.js` ya apunta a tu bucket (`DATA_BASE_URL`).
3. vercel.com → *Add New Project* → importa el repo → **Root Directory: `web`** → Deploy (sin framework ni build).
4. *Settings → Environment Variables*:

   | Variable | Groq | Gemini |
   |---|---|---|
   | `LLM_API_KEY` | clave de console.groq.com | clave de aistudio.google.com |
   | `LLM_BASE_URL` | `https://api.groq.com/openai/v1` | `https://generativelanguage.googleapis.com/v1beta/openai` |
   | `LLM_MODEL` | `llama-3.3-70b-versatile` | `gemini-2.5-flash` |
   | `DATA_BASE_URL` | URL pública de R2 | igual |

   Revisa en la consola de cada proveedor qué modelos siguen disponibles en el plan gratuito, porque cambian.
   Sin `LLM_API_KEY` el sitio funciona igual y el chat responde con un resumen automático de los datos, sin IA.
5. Redeploy y agrega tu dominio de Vercel al CORS de R2.

**Prueba local:** sirve `Datos/05_Web` con `python -m http.server 8080` (ese servidor no manda encabezados CORS,
así que es más fácil usar `npx http-server Datos/05_Web -p 8080 --cors`), pon
`DATA_BASE_URL: "http://localhost:8080"` y en `web/` ejecuta `npx vercel dev`.

## 7. Qué hace el visor

- Selector de modelo y periodo, opacidad, leyenda y descarga del GeoTIFF del mapa activo.
- Insumos de fondo (lluvia, densidad de fracturas, elevación) para **revisar visualmente la calibración**.
- Capas: municipios, vías férreas (cada SHP de la carpeta Ferroviario), fracturas, cenotes y pozos con N-NO3.
- Al hacer clic en un municipio se muestra una ficha: % por clase, lugar estatal, comparación entre modelos,
  evolución por año, factores en unidades reales, km de vía y % del trazo sobre vulnerabilidad alta, y nitratos.
- **Dibujar zona**: polígono libre con resumen aproximado (malla de 1 km).
- **Asistente**: recibe el contexto (estado, municipio o zona, más el modelo y el periodo); el servidor arma un JSON
  con las cifras del estudio y el LLM las interpreta con reglas de no inventar datos y explicar las limitaciones.

### Chatbot ↔ mapa
- **Mapa → chat:** lo que está seleccionado (municipio, zona dibujada, modelo y periodo) viaja como contexto en cada pregunta.
- **Chat → mapa:** si en la pregunta nombras municipios, un modelo o un año ("compara Progreso con Mérida en 2020 con COP"),
  el backend lo detecta, responde con esos datos y el mapa cambia solo: selecciona el municipio, hace zoom,
  resalta en naranja los demás mencionados y cambia el modelo y el periodo. "Todo el estado" regresa a la vista estatal.
- Los nombres de municipio en las respuestas son enlaces: al hacer clic, el mapa va a ese municipio.
- Los nombres que también son palabras comunes (Progreso, Suma, Mama, Baca) solo cuentan si van con mayúscula.
  "Quintana Roo" solo cuenta si dices "municipio de Quintana Roo", para no confundirlo con el estado.

## 8. Decisiones que debes justificar en la tesis

- Valores de `config.SUELO` (factor por grupo de suelo) y `PESOS_AHP`.
- λ de cenotes (5 km) y de fracturas (3 km), radio de densidad (2.5 km).
- Si la vía férrea entra al modelo (`FERROVIARIO["usar_en_modelos"]`) o solo se usa como capa de exposición
  (por defecto: solo exposición, porque es carga contaminante potencial, no una propiedad intrínseca del acuífero).
- Los modelos de clustering GA/DE + KMeans no se portaron: optimizan silhouette, no la vulnerabilidad.
  Se pueden publicar sus resultados anteriores con `--extra`.
