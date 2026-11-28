// Función serverless de Vercel: POST /api/chat
// Toma la pregunta + contexto (estado, municipio o zona), arma un resumen de datos
// verificado desde R2 y consulta un LLM con API compatible con OpenAI
// (Groq, Gemini, OpenRouter, etc.). La clave NUNCA llega al navegador.
//
// Variables de entorno (Vercel > Settings > Environment Variables):
//   LLM_API_KEY    clave del proveedor (si falta, responde con un resumen automático sin IA)
//   LLM_BASE_URL   p. ej. https://api.groq.com/openai/v1
//                  o https://generativelanguage.googleapis.com/v1beta/openai
//   LLM_MODEL      p. ej. llama-3.3-70b-versatile  o  gemini-2.5-flash
//   DATA_BASE_URL  URL pública del bucket R2 (la misma que js/config.js)

const CLASES = ["Baja", "Media", "Alta", "Muy alta"];
const CATALOGO_MS = 60 * 1000;      // cada minuto se revisa si hay una versión nueva publicada
let cache = { t: 0, version: null, stats: null, catalog: null, indice: null };
const visitas = new Map(); // límite simple por IP (por instancia)

const SISTEMA = `Eres el asistente de interpretación de un estudio de tesis sobre la vulnerabilidad intrínseca del acuífero kárstico de Yucatán (México). Respondes SIEMPRE en español, con claridad para público técnico y no técnico.

CONCEPTOS
- Vulnerabilidad intrínseca: qué tan fácil llega al acuífero un contaminante liberado en superficie, por las características del medio. NO es contaminación medida ni riesgo (riesgo = vulnerabilidad × carga contaminante).
- Clases Baja/Media/Alta/Muy alta son RELATIVAS: los umbrales se fijaron con los cuartiles del periodo de referencia ("climatologia"), así que en ese periodo cada clase ocupa ~25 % del estado. En los años individuales los mismos umbrales se mantienen; si crece la clase alta es porque llovió más (más recarga).
- Factores (normalizados 0-1, 1 = más vulnerable): elevación baja (proxy de nivel freático somero; el acuífero está cerca del nivel del mar), cercanía a cenotes, fracturas (densidad lineal km/km² y distancia), suelo delgado o poco atenuante (leptosoles), uso de suelo antrópico, y precipitación (recarga).
- El acuífero de Yucatán es kárstico: flujo rápido por conductos, suelos delgados y poca filtración natural, por eso es muy sensible.
- Nitratos (N-NO3): indicador de contaminación real en pozos. Referencia: la OMS fija 50 mg/L como nitrato (≈ 11.3 mg/L como N). Si citas la NOM-127-SSA1, pide verificar el valor vigente.
- Vía férrea: obra lineal que puede implicar derrames, cortes en la roca caliza, drenaje y desarrollo asociado. Solo se conoce su trazo y longitud; no hay datos de operación, tráfico ni sustancias.

REGLAS
0. Si DATOS trae "municipios_comparados", compáralos entre sí y con el estado. El mapa del usuario ya se movió al primer municipio mencionado.
1. Usa SOLO las cifras del bloque DATOS. Si algo no está, dilo; no inventes números ni nombres.
2. Menciona el modelo y el periodo de las cifras que uses.
3. Explica el "por qué" relacionando la clase con los factores (compara con el promedio estatal cuando esté disponible).
4. Si los modelos difieren mucho, dilo: es una medida de incertidumbre.
5. Limitaciones a recordar cuando sea pertinente: resolución 100 m, insumos 1:250 000, lluvia interpolada (IDW), elevación como proxy del nivel freático, mapas de zonas dibujadas aproximados a 1 km.
6. No des dictámenes legales ni autorizaciones. Puedes sugerir medidas generales (estudios de sitio, monitoreo de pozos, saneamiento, protección de zonas de recarga).
7. Sé conciso: 2 a 5 párrafos cortos o viñetas (puedes usar una tabla markdown). Si la pregunta no trata del estudio, redirige con amabilidad.
8. "pct_alta_muy_alta" es el % de SUPERFICIE en clases Alta + Muy alta; "pct_muy_alta" es solo Muy alta. No los confundas.
9. La vía férrea NO entra en ningún modelo: es una capa de exposición. Nunca digas que el modelo la considera.
10. "lluvia_media_2010_2025_mm" es el promedio del periodo; "lluvia_periodo_mm" es la del año seleccionado. No los mezcles.
11. Para explicar por qué un municipio es vulnerable, compara SUS factores con estado.factores. Si un municipio no trae factores en DATOS, no los supongas.
12. Si muchos municipios empatan en 100 %, dilo: con umbrales fijos de la climatología, en años más lluviosos que la referencia gran parte del estado pasa a clases altas (sobre todo en modelos con mucho peso en la lluvia).`;

function limitar(ip) {
  const ahora = Date.now();
  const lista = (visitas.get(ip) || []).filter((t) => ahora - t < 10 * 60 * 1000);
  lista.push(ahora);
  visitas.set(ip, lista);
  return lista.length > 25;
}

async function cargarDatos(base) {
  if (cache.stats && Date.now() - cache.t < CATALOGO_MS) return cache;
  const catalog = await fetch(`${base}/catalog.json?t=${Date.now()}`, { cache: "no-store" }).then((r) => {
    if (!r.ok) throw new Error(`catalog.json HTTP ${r.status}`);
    return r.json();
  });
  const version = catalog.version || "0";
  if (!cache.stats || cache.version !== version) {      // solo se recarga si se publicó algo nuevo
    const r = await fetch(`${base}/${catalog.stats.municipios}?v=${version}`);
    if (!r.ok) throw new Error(`municipios.json HTTP ${r.status}`);
    const stats = await r.json();
    cache = { ...cache, stats, version, indice: indiceNombres(stats) };
  }
  cache = { ...cache, t: Date.now(), catalog };
  return cache;
}

// ---------------------------------------------------------------------------
// Detección de municipios, modelo y año en la pregunta (chat -> mapa)
// ---------------------------------------------------------------------------
const norm = (t) => String(t).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
// nombres de municipio que también son palabras comunes: solo cuentan con mayúscula inicial
const CON_MAYUSCULA = new Set(["progreso", "mama", "suma", "baca"]);
// nombre que casi siempre se refiere a otro estado: solo con "municipio de ..."
const ESTRICTOS = new Set(["quintana roo"]);

function indiceNombres(stats) {
  return Object.entries(stats.municipios)
    .map(([cve, m]) => ({ cve, nombre: m.nombre, n: norm(m.nombre) }))
    .sort((a, b) => b.n.length - a.n.length);
}

function detectar(mensaje, indice, meta, catalog) {
  const original = String(mensaje);
  let texto = norm(original);   // misma longitud que el original en nombres latinos
  const municipios = [];
  for (const m of indice) {
    const re = new RegExp(`(^|[^a-z0-9])(${m.n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})(?![a-z0-9])`, "g");
    let k;
    while ((k = re.exec(texto))) {
      const ini = k.index + k[1].length;
      if (CON_MAYUSCULA.has(m.n) && !/^[A-ZÁÉÍÓÚÑ]/.test(original.slice(ini, ini + 1))) continue;
      if (ESTRICTOS.has(m.n) && !/municipio\s+de\s+$/.test(texto.slice(Math.max(0, ini - 15), ini))) continue;
      if (!municipios.some((x) => x.cve === m.cve)) municipios.push({ cve: m.cve, pos: ini });
      texto = texto.slice(0, ini) + " ".repeat(m.n.length) + texto.slice(ini + m.n.length); // consumir
      break;
    }
  }
  const t = norm(original);
  let modelo = null;
  const ids = (catalog.modelos || []).map((m) => m.id);
  const reglas = [["calibrado", /calibrad/], ["fuzzy", /difus|fuzzy/], ["cop", /\bcop\b/], ["ahp", /\bahp\b|jerarquic/]];
  for (const [id, re] of reglas) if (ids.includes(id) && re.test(t)) { modelo = id; break; }
  let periodo = null;
  const anio = (t.match(/\b(19|20)\d{2}\b/g) || []).find((a) => meta.periodos.includes(a));
  if (anio) periodo = anio;
  else if (/climatolog|periodo de referencia/.test(t)) periodo = "climatologia";
  const estado = !municipios.length && /\b(todo el estado|a nivel estatal|nivel estatal|en el estado)\b/.test(t);
  const orden = municipios.sort((a, b) => a.pos - b.pos).map((x) => x.cve);
  return { municipios: orden.slice(0, 3), modelo, periodo, estado };
}

const pa = (a) => (Array.isArray(a) ? +(a[2] + a[3]).toFixed(1) : null);
const clasesTxt = (a) => (Array.isArray(a) ? Object.fromEntries(a.map((v, i) => [CLASES[i], `${v}%`])) : null);

function factoresClaros(f, lluviaPeriodo) {
  if (!f) return f;
  const { lluvia_mm, ...resto } = f;
  return { ...resto, lluvia_media_2010_2025_mm: lluvia_mm, lluvia_periodo_mm: lluviaPeriodo ?? null };
}

function resumenEntidad(d, modelo, periodo, ref, nModelos) {
  const comp = {};
  for (const [m, porPeriodo] of Object.entries(d.clases || {})) {
    comp[m] = { periodo_seleccionado: pa(porPeriodo[periodo]), referencia: pa(porPeriodo[ref]) };
  }
  const serie = d.clases && d.clases[modelo]
    ? Object.fromEntries(Object.entries(d.clases[modelo]).map(([p, v]) => [p, pa(v)])) : {};
  const fc = d.ferrocarril || {};
  return {
    nombre: d.nombre, area_km2: d.area_km2,
    clases_modelo_periodo: clasesTxt(d.clases?.[modelo]?.[periodo]),
    pct_alta_muy_alta_por_modelo: comp,
    serie_pct_alta_muy_alta_modelo_seleccionado: serie,
    lugar_estatal_por_pct_alta: d.ranking_alta?.[modelo]?.[periodo]
      ? `${d.ranking_alta[modelo][periodo]} de ${nModelos}` : undefined,
    factores: factoresClaros(d.factores, d.lluvia_anual_mm?.[periodo]), lluvia_anual_mm_por_anio: d.lluvia_anual_mm,
    ferrocarril: fc.km_via ? {
      km_via: fc.km_via,
      pct_via_en_alta_muy_alta: pa(fc.pct_via_por_clase?.[modelo]?.[periodo]),
    } : { km_via: 0 },
    nitratos: d.nitratos,
  };
}

function armarDatos(ctx, stats, catalog) {
  const meta = stats.meta;
  const modelo = meta.modelos[ctx.modelo] ? ctx.modelo : Object.keys(meta.modelos)[0];
  const periodo = meta.periodos.includes(ctx.periodo) ? ctx.periodo : meta.periodo_referencia;
  const ref = meta.periodo_referencia;
  const modelos = Object.fromEntries((catalog.modelos || []).map((m) => [m.id, { nombre: m.nombre, descripcion: m.descripcion, pesos: m.pesos }]));
  const datos = {
    seleccion: ctx.tipo, modelo_seleccionado: modelo, periodo_seleccionado: periodo, periodo_referencia: ref,
    modelos, calibracion_con_nitratos: meta.calibracion || undefined,
    estado: resumenEntidad(stats.estado, modelo, periodo, ref, meta.n_municipios),
  };
  if (Array.isArray(ctx.comparar) && ctx.comparar.length > 1) {
    datos.municipios_comparados = ctx.comparar.filter((c) => stats.municipios[c])
      .map((c) => resumenEntidad(stats.municipios[c], modelo, periodo, ref, meta.n_municipios));
  }
  if (ctx.tipo === "municipio" && stats.municipios[ctx.cvegeo]) {
    datos.municipio = resumenEntidad(stats.municipios[ctx.cvegeo], modelo, periodo, ref, meta.n_municipios);
  } else if (ctx.tipo === "zona" && ctx.resumen && typeof ctx.resumen === "object") {
    const z = JSON.stringify(ctx.resumen);
    datos.zona_dibujada = z.length < 8000 ? ctx.resumen : { aviso: "resumen demasiado grande" };
  } else {
    const top = Object.values(stats.municipios)
      .map((m) => ({
        nombre: m.nombre,
        pct_alta_muy_alta: pa(m.clases?.[modelo]?.[periodo]),
        pct_muy_alta: m.clases?.[modelo]?.[periodo]?.[3] ?? null,
        km_via: m.ferrocarril?.km_via || 0,
        factores: factoresClaros(m.factores, m.lluvia_anual_mm?.[periodo]),
      }))
      .filter((m) => m.pct_alta_muy_alta !== null)
      .sort((a, b) => b.pct_alta_muy_alta - a.pct_alta_muy_alta || b.pct_muy_alta - a.pct_muy_alta);
    datos.municipios_mas_vulnerables = top.slice(0, 10);
    datos.municipios_menos_vulnerables = top.slice(-5);
    datos.municipios_con_100pct_alta_muy_alta = top.filter((m) => m.pct_alta_muy_alta >= 99.95).length;
  }
  return datos;
}

function resumenSinIA(datos) {
  const e = datos.municipio || datos.zona_dibujada || datos.estado;
  const nombre = e.nombre || "la zona dibujada";
  const pct = e.clases_modelo_periodo || (e.pct_clases ? clasesTxt(e.pct_clases) : null);
  const lineas = [`**${nombre}** · modelo ${datos.modelo_seleccionado} · periodo ${datos.periodo_seleccionado}`];
  if (pct) lineas.push(`Distribución por clase: ${Object.entries(pct).map(([k, v]) => `${k} ${v}`).join(", ")}.`);
  lineas.push("(El asistente con IA no está configurado: define LLM_API_KEY en Vercel para respuestas interpretativas.)");
  return lineas.join("\n\n");
}

export default async function handler(req, res) {
  if (req.method !== "POST") return res.status(405).json({ error: "Usa POST" });
  const ip = (req.headers["x-forwarded-for"] || "").split(",")[0].trim() || "anon";
  if (limitar(ip)) return res.status(429).json({ error: "Demasiadas preguntas seguidas; espera unos minutos." });

  let body = req.body || {};
  if (typeof body === "string") {
    try { body = JSON.parse(body || "{}"); } catch { return res.status(400).json({ error: "JSON inválido" }); }
  }
  const mensaje = String(body.mensaje || "").slice(0, 1500).trim();
  if (!mensaje) return res.status(400).json({ error: "Mensaje vacío" });
  const historial = (Array.isArray(body.historial) ? body.historial : []).slice(-8)
    .filter((m) => m && ["user", "assistant"].includes(m.role))
    .map((m) => ({ role: m.role, content: String(m.content || "").slice(0, 2500) }));
  const ctx = body.contexto || { tipo: "estado" };

  const base = (process.env.DATA_BASE_URL || "").replace(/\/$/, "");
  if (!base) return res.status(500).json({ error: "Falta DATA_BASE_URL en el servidor" });

  let datos;
  let sincronizar = null;
  try {
    const { stats, catalog, indice } = await cargarDatos(base);
    // Lo que el usuario nombra en la pregunta manda sobre lo seleccionado en el mapa
    const d = detectar(mensaje, indice, stats.meta, catalog);
    const ctxEf = { ...ctx };
    if (d.modelo) ctxEf.modelo = d.modelo;
    if (d.periodo) ctxEf.periodo = d.periodo;
    if (d.municipios.length) {
      ctxEf.tipo = "municipio";
      ctxEf.cvegeo = d.municipios[0];
      if (d.municipios.length > 1) ctxEf.comparar = d.municipios;
    } else if (d.estado) {
      ctxEf.tipo = "estado";
    }
    datos = armarDatos(ctxEf, stats, catalog);
    const cambia = d.municipios.length || d.estado || (d.modelo && d.modelo !== ctx.modelo) || (d.periodo && d.periodo !== ctx.periodo);
    if (cambia) {
      sincronizar = {
        seleccionar: d.municipios[0] || null, resaltar: d.municipios, estado: d.estado,
        modelo: datos.modelo_seleccionado, periodo: datos.periodo_seleccionado,
      };
    }
  } catch (e) {
    return res.status(502).json({ error: `No se pudieron leer las estadísticas: ${e.message}` });
  }

  if (!process.env.LLM_API_KEY) return res.status(200).json({ respuesta: resumenSinIA(datos), sincronizar });

  const llmBase = (process.env.LLM_BASE_URL || "https://api.groq.com/openai/v1").replace(/\/$/, "");
  const modelo = process.env.LLM_MODEL || "llama-3.3-70b-versatile";
  const mensajes = [
    { role: "system", content: `${SISTEMA}\n\nDATOS (JSON verificado del estudio):\n${JSON.stringify(datos)}` },
    ...historial,
    { role: "user", content: mensaje },
  ];

  try {
    const r = await fetch(`${llmBase}/chat/completions`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${process.env.LLM_API_KEY}` },
      body: JSON.stringify({
        model: modelo, messages: mensajes, temperature: 0.3,
        max_tokens: modelo.includes("gpt-oss") ? 2500 : 900,
        ...(modelo.includes("gpt-oss") ? { reasoning_effort: "low" } : {}),
      }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) {
      const detalle = j.error?.message || JSON.stringify(j).slice(0, 200);
      const msg = r.status === 429 ? "Se alcanzó el límite gratuito del proveedor de IA; intenta más tarde." : `Proveedor de IA: ${detalle}`;
      return res.status(502).json({ error: msg });
    }
    const respuesta = j.choices?.[0]?.message?.content?.trim();
    return res.status(200).json({ respuesta: respuesta || resumenSinIA(datos), sincronizar, version: cache.version });
  } catch (e) {
    return res.status(502).json({ error: `Fallo al consultar la IA: ${e.message}` });
  }
}