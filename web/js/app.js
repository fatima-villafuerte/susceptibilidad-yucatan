// Visor principal: mapa, capas, ficha de municipio/zona y enlace con el asistente.
(async function () {
  const CFG = window.APP_CONFIG;
  const BASE = CFG.DATA_BASE_URL.replace(/\/$/, "");
  let VERSION = "";
  // ?v=<version> invalida la caché del CDN cuando se publica una versión nueva
  const url = (p) => `${BASE}/${p}${VERSION && !p.includes("{z}") ? `?v=${VERSION}` : ""}`;
  const $ = (id) => document.getElementById(id);
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const CLASES = ["Baja", "Media", "Alta", "Muy alta"];
  const ETQ = {
    elevacion_m: ["Elevación media", "m"],
    dist_cenote_m: ["Distancia media a un cenote", "m"],
    dens_fracturas_km_km2: ["Densidad de fracturas", "km/km²"],
    antropico_pct: ["Superficie con uso antrópico", "%"],
    lluvia_mm: ["Lluvia media anual (periodo)", "mm"],
    cenotes_n: ["Cenotes registrados", ""],
    fracturas_km: ["Fracturas mapeadas", "km"],
    via_ferrea_km: ["Vía férrea", "km"],
  };
  const COLOR_VECTOR = { ferroviario: "#3d2b56", fracturas: "#b4432f", cenotes: "#0f6e78", pozos: "#222" };

  async function json(p, sinCache = false) {
    const r = await fetch(sinCache ? `${BASE}/${p}?t=${Date.now()}` : url(p), sinCache ? { cache: "no-store" } : {});
    if (!r.ok) throw new Error(`${p}: HTTP ${r.status}`);
    return r.json();
  }

  let catalog, stats, malla = null;
  try {
    catalog = await json("catalog.json", true);
    VERSION = catalog.version || "";
    stats = await json(catalog.stats.municipios);
  } catch (e) {
    $("info").innerHTML = `<p class="nota" style="color:#b4432f">No se pudieron cargar los datos desde
      <code>${BASE}</code> (${e.message}). Revisa DATA_BASE_URL en js/config.js y la política CORS del bucket.</p>`;
    return;
  }

  const st = {
    modelo: catalog.modelo_default, periodo: catalog.periodo_referencia,
    opacidad: 0.8, sel: { tipo: "estado" }, hover: null, selId: null,
  };
  const nombreModelo = (id) => (catalog.modelos.find((m) => m.id === id) || {}).nombre || id;
  const nombrePeriodo = (p) => (p === "climatologia" ? "Climatología (referencia)" : p);
  const nombres = Object.fromEntries(Object.entries(stats.municipios).map(([k, v]) => [k, v.nombre]));

  // ---------------------------------------------------------------- controles
  for (const m of catalog.modelos) $("sel-modelo").add(new Option(m.nombre, m.id));
  $("sel-modelo").value = st.modelo;
  const periodos = [...catalog.periodos].sort((a, b) => (a === "climatologia") - (b === "climatologia") || a.localeCompare(b));
  for (const p of periodos) $("sel-periodo").add(new Option(nombrePeriodo(p), p));
  $("sel-periodo").value = st.periodo;
  for (const i of catalog.insumos) $("sel-insumo").add(new Option(`${i.nombre} (${i.unidad})`, i.id));
  $("leyenda").innerHTML = catalog.clases.map((c) =>
    `<div class="item"><div class="barra-color" style="background:${c.color}"></div>${c.nombre}</div>`).join("");
  $("txt-generado").textContent = `Datos generados el ${catalog.generado}`;

  // ---------------------------------------------------------------- mapa
  const protocolo = new pmtiles.Protocol();
  maplibregl.addProtocol("pmtiles", protocolo.tile);
  const map = new maplibregl.Map({
    container: "mapa", style: CFG.ESTILO_BASE,
    bounds: catalog.bounds, fitBoundsOptions: { padding: 30 },
    attributionControl: { compact: true },
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
  let dibujo, primeraEtiqueta;

  const fuenteRaster = (r) => r.formato === "pmtiles"
    ? { type: "raster", url: `pmtiles://${url(r.url)}`, tileSize: 256 }
    : { type: "raster", tiles: [`${BASE}/${r.url}${VERSION ? `?v=${VERSION}` : ""}`], tileSize: 256, minzoom: 6, maxzoom: 12, bounds: catalog.bounds };

  function ponerVuln() {
    if (map.getLayer("vuln")) map.removeLayer("vuln");
    if (map.getSource("vuln")) map.removeSource("vuln");
    const r = catalog.rasters[`${st.modelo}|${st.periodo}`];
    $("lnk-descarga").href = r && r.cog ? url(r.cog) : "#";
    if (!r) return;
    map.addSource("vuln", fuenteRaster(r));
    map.addLayer({ id: "vuln", type: "raster", source: "vuln",
      paint: { "raster-opacity": st.opacidad, "raster-resampling": "nearest" } },
      map.getLayer("mun-relleno") ? "mun-relleno" : primeraEtiqueta);
  }

  function ponerInsumo(id) {
    if (map.getLayer("insumo")) map.removeLayer("insumo");
    if (map.getSource("insumo")) map.removeSource("insumo");
    const ins = catalog.insumos.find((i) => i.id === id);
    $("leyenda-insumo").innerHTML = ins ? ins.leyenda.map((l) =>
      `<div class="item" title="${l.etiqueta} ${ins.unidad}"><div class="barra-color" style="background:${l.color}"></div>${l.etiqueta.split(" – ")[0]}</div>`).join("") : "";
    if (!ins) return;
    map.addSource("insumo", fuenteRaster(ins));
    map.addLayer({ id: "insumo", type: "raster", source: "insumo", paint: { "raster-opacity": 0.85 } },
      map.getLayer("vuln") ? "vuln" : "mun-relleno");
  }

  function capasVector() {
    const lista = $("lista-vectores");
    for (const v of catalog.vectores) {
      if (v.id === "municipios") continue;
      map.addSource(v.id, { type: "geojson", data: url(v.url) });
      const grupo = v.grupo || v.id;
      const color = COLOR_VECTOR[grupo] || "#444";
      const vis = v.visible ? "visible" : "none";
      const ids = [];
      if (v.tipo === "lineas") {
        if (grupo === "ferroviario" && v.es_via !== false) {
          map.addLayer({ id: `${v.id}-base`, type: "line", source: v.id, layout: { visibility: vis },
            paint: { "line-color": color, "line-width": 4 } });
          map.addLayer({ id: v.id, type: "line", source: v.id, layout: { visibility: vis },
            paint: { "line-color": "#fff", "line-width": 1.6, "line-dasharray": [3, 3] } });
          ids.push(`${v.id}-base`, v.id);
        } else {
          map.addLayer({ id: v.id, type: "line", source: v.id, layout: { visibility: vis },
            paint: { "line-color": color, "line-width": 1.3, "line-opacity": 0.85 } });
          ids.push(v.id);
        }
      } else if (v.tipo === "puntos") {
        const paint = v.id === "pozos"
          ? { "circle-radius": 5, "circle-stroke-color": "#fff", "circle-stroke-width": 1.2,
              "circle-color": ["step", ["get", "N_NO3"], "#1a9850", 5, "#fc8d59", 11.3, "#d73027"] }
          : v.id === "cenotes"
            // anillo hueco: deja ver el pozo que esté debajo
            ? { "circle-radius": ["interpolate", ["linear"], ["zoom"], 7, 3, 12, 8, 15, 12],
                "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#00b4d8",
                "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 7, 1.2, 12, 2.2] }
            : { "circle-radius": ["interpolate", ["linear"], ["zoom"], 7, 1.5, 12, 4],
                "circle-color": color, "circle-stroke-color": "#fff", "circle-stroke-width": 0.6 };
        map.addLayer({ id: v.id, type: "circle", source: v.id, layout: { visibility: vis }, paint });
        ids.push(v.id);
      } else {
        map.addLayer({ id: v.id, type: "fill", source: v.id, layout: { visibility: vis },
          paint: { "fill-color": color, "fill-opacity": 0.35 } });
        ids.push(v.id);
      }
      v._capas = ids;
      const et = document.createElement("label");
      const forma = v.tipo === "puntos" ? "muestra punto" : "muestra";
      et.innerHTML = `<input type="checkbox" ${v.visible ? "checked" : ""}>
        <span class="${forma}" style="${v.id === "cenotes" ? "background:transparent;border:2px solid #00b4d8" : `background:${v.id === "pozos" ? "#fc8d59" : color}`}"></span>${v.nombre}`;
      et.querySelector("input").onchange = (e) =>
        ids.forEach((id) => map.setLayoutProperty(id, "visibility", e.target.checked ? "visible" : "none"));
      lista.appendChild(et);

      map.on("mouseenter", v.id, () => { if (!dibujo.activo) map.getCanvas().style.cursor = "pointer"; });
      map.on("mouseleave", v.id, () => { if (!dibujo.activo) map.getCanvas().style.cursor = ""; });
    }
    // cenotes encima de los pozos para ver coincidencias
    if (map.getLayer("cenotes")) map.moveLayer("cenotes");
  }

  map.on("load", () => {
    primeraEtiqueta = (map.getStyle().layers.find((l) => l.type === "symbol") || {}).id;
    map.addSource("satelite", { type: "raster", tileSize: 256, maxzoom: 18,
      tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"],
      attribution: "Imagen © Esri, Maxar, Earthstar Geographics" });
    map.addLayer({ id: "satelite", type: "raster", source: "satelite", layout: { visibility: "none" } }, primeraEtiqueta);

    const munUrl = catalog.vectores.find((v) => v.id === "municipios").url;
    map.addSource("municipios", { type: "geojson", data: url(munUrl), promoteId: "cvegeo" });
    map.addLayer({ id: "mun-relleno", type: "fill", source: "municipios", paint: {
      "fill-color": "#0f6e78",
      "fill-opacity": ["case", ["boolean", ["feature-state", "sel"], false], 0.18,
        ["boolean", ["feature-state", "hover"], false], 0.08, 0] } }, primeraEtiqueta);
    map.addLayer({ id: "mun-linea", type: "line", source: "municipios", paint: {
      "line-color": ["case", ["boolean", ["feature-state", "menc"], false], "#d9822b", "#12212b"],
      "line-opacity": ["case", ["boolean", ["feature-state", "sel"], false], 0.95,
        ["boolean", ["feature-state", "menc"], false], 0.95, 0.4],
      "line-width": ["case", ["boolean", ["feature-state", "sel"], false], 2.4,
        ["boolean", ["feature-state", "menc"], false], 2.2, 0.6] } }, primeraEtiqueta);

    ponerVuln();
    capasVector();
    dibujo = new Zona.DibujoZona(map);
    renderTodo();
  });

  // ---------------------------------------------------------------- interacción
  const pctAlta = (arr) => (arr ? +(arr[2] + arr[3]).toFixed(1) : null);

  map.on("mousemove", "mun-relleno", (e) => {
    if (dibujo && dibujo.activo) return;
    const f = e.features[0];
    if (st.hover && st.hover !== f.id) map.setFeatureState({ source: "municipios", id: st.hover }, { hover: false });
    st.hover = f.id;
    map.setFeatureState({ source: "municipios", id: f.id }, { hover: true });
    const d = stats.municipios[f.id];
    const p = d && d.clases[st.modelo] ? pctAlta(d.clases[st.modelo][st.periodo]) : null;
    const tt = $("tooltip");
    tt.innerHTML = `<b>${esc(f.properties.nombre)}</b>${p !== null ? ` · ${p}% alta o muy alta` : ""}`;
    tt.style.left = `${e.point.x + 14}px`;
    tt.style.top = `${e.point.y + 14}px`;
    tt.hidden = false;
  });
  map.on("mouseleave", "mun-relleno", () => {
    if (st.hover) map.setFeatureState({ source: "municipios", id: st.hover }, { hover: false });
    st.hover = null;
    $("tooltip").hidden = true;
  });

  map.on("click", (e) => {
    if (!dibujo || dibujo.activo) return;
    const interactivas = catalog.vectores.filter((v) => v._capas && v.campos && v.campos.length)
      .map((v) => v.id).filter((id) => map.getLayer(id) && map.getLayoutProperty(id, "visibility") !== "none");
    const fs = interactivas.length ? map.queryRenderedFeatures(e.point, { layers: interactivas }) : [];
    if (fs.length) {
      const p = fs[0].properties;
      const filas = Object.entries(p).filter(([, v]) => v !== "" && v !== null)
        .map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${esc(v)}</td></tr>`).join("");
      new maplibregl.Popup({ maxWidth: "280px" }).setLngLat(e.lngLat)
        .setHTML(`<table class="tabla">${filas}</table>`).addTo(map);
      return;
    }
    const m = map.queryRenderedFeatures(e.point, { layers: ["mun-relleno"] });
    if (m.length) seleccionar({ tipo: "municipio", cvegeo: m[0].id });
  });

  function seleccionar(sel) {
    if (st.selId) map.setFeatureState({ source: "municipios", id: st.selId }, { sel: false });
    st.selId = null;
    if (sel.tipo !== "zona" && dibujo) dibujo.limpiar();
    if (sel.tipo === "municipio") {
      st.selId = sel.cvegeo;
      map.setFeatureState({ source: "municipios", id: sel.cvegeo }, { sel: true });
    }
    st.sel = sel;
    renderTodo();
  }

  async function cargarMalla() {
    if (!malla) malla = await json(catalog.stats.malla);
    return malla;
  }

  async function resumirZona(anillo) {
    const m = await cargarMalla();
    return Zona.resumir(m, anillo, {
      modelo: st.modelo, periodo: st.periodo, modelos: catalog.modelos.map((x) => x.id),
      periodos, nombres,
    });
  }

  $("btn-zona").onclick = () => {
    if (dibujo.activo) { dibujo.cancelar(); return; }
    $("btn-zona").classList.add("activo");
    $("btn-zona").textContent = "Cancelar";
    $("aviso-dibujo").hidden = false;
    dibujo.iniciar(async (anillo) => {
      $("btn-zona").classList.remove("activo");
      $("btn-zona").textContent = "Dibujar zona";
      $("aviso-dibujo").hidden = true;
      if (!anillo) return;
      $("info").innerHTML = `<p class="nota">Calculando…</p>`;
      const resumen = await resumirZona(anillo);
      if (!resumen) { $("info").innerHTML = `<p class="nota">La zona no cubre celdas del estado.</p>`; return; }
      seleccionar({ tipo: "zona", anillo, resumen });
    });
  };
  $("btn-estado").onclick = () => seleccionar({ tipo: "estado" });
  $("btn-preguntar").onclick = () => {
    $("chat").classList.add("abierto");
    Chat.preguntar(`Interpreta los resultados de ${etiquetaSel()} para el modelo ${nombreModelo(st.modelo)} ` +
      `(${nombrePeriodo(st.periodo)}): qué nivel de vulnerabilidad predomina, qué factores lo explican y qué tan robusto es entre modelos.`);
  };

  $("sel-modelo").onchange = async (e) => { st.modelo = e.target.value; ponerVuln(); await refrescarZona(); renderTodo(); };
  $("sel-periodo").onchange = async (e) => { st.periodo = e.target.value; ponerVuln(); await refrescarZona(); renderTodo(); };
  $("rng-opacidad").oninput = (e) => {
    st.opacidad = e.target.value / 100;
    if (map.getLayer("vuln")) map.setPaintProperty("vuln", "raster-opacity", st.opacidad);
  };
  $("sel-insumo").onchange = (e) => ponerInsumo(e.target.value);
  $("chk-satelite").onchange = (e) => map.setLayoutProperty("satelite", "visibility", e.target.checked ? "visible" : "none");

  async function refrescarZona() {
    if (st.sel.tipo === "zona") st.sel.resumen = await resumirZona(st.sel.anillo);
  }

  // ---------------------------------------------------------------- ficha
  function etiquetaSel() {
    if (st.sel.tipo === "municipio") return `el municipio de ${nombres[st.sel.cvegeo]}`;
    if (st.sel.tipo === "zona") return `la zona dibujada (${st.sel.resumen.area_km2} km²)`;
    return "el estado de Yucatán";
  }

  const fmt = (v, d = 1) => (v === null || v === undefined || Number.isNaN(v) ? "—" :
    Number(v).toLocaleString("es-MX", { maximumFractionDigits: d }));

  function barraApilada(pct) {
    if (!pct) return `<p class="nota">Sin datos para este modelo/periodo.</p>`;
    return `<div class="apilada">${pct.map((v, i) =>
      `<div style="width:${v}%;background:${catalog.clases[i].color}" title="${CLASES[i]}: ${v}%"></div>`).join("")}</div>
      <div class="apilada-et">${pct.map((v, i) => `<span>${CLASES[i][0]} ${fmt(v, 0)}%</span>`).join("")}</div>`;
  }

  function miniSerie(serie) {
    const ks = periodos.filter((p) => serie[p] !== undefined && serie[p] !== null);
    if (ks.length < 2) return "";
    const max = Math.max(...ks.map((k) => serie[k]), 1);
    return `<div class="subt">Evolución · % alta + muy alta (${nombreModelo(st.modelo)})</div>
      <div class="mini-serie">${ks.map((k) => `<div data-ref="${k === "climatologia" ? 1 : 0}"
        style="height:${(serie[k] / max) * 100}%" title="${nombrePeriodo(k)}: ${serie[k]}%"></div>`).join("")}</div>
      <div class="mini-serie-et">${ks.map((k) => `<span>${k === "climatologia" ? "ref" : k.slice(-2)}</span>`).join("")}</div>`;
  }

  function tablaFactores(f, lluviaPeriodo) {
    const filas = Object.entries(ETQ).filter(([k]) => f[k] !== undefined && f[k] !== null)
      .map(([k, [et, u]]) => `<tr><td>${et}</td><td class="num">${fmt(f[k], k.includes("dens") ? 3 : 1)} ${u}</td></tr>`);
    if (lluviaPeriodo) filas.push(`<tr><td>Lluvia en ${st.periodo}</td><td class="num">${fmt(lluviaPeriodo, 0)} mm</td></tr>`);
    return `<div class="subt">Factores</div><table class="tabla">${filas.join("")}</table>`;
  }

  function renderInfo() {
    const s = st.sel;
    let h = "";
    if (s.tipo === "zona") {
      const r = s.resumen;
      h += `<div class="dato-grande"><div><b>${fmt(r.area_km2, 0)}</b><span>km² dibujados</span></div>
        <div><b>${fmt(pctAlta(r.pct_clases))}%</b><span>alta o muy alta</span></div></div>`;
      h += barraApilada(r.pct_clases);
      h += `<div class="subt">Comparación de modelos · ${nombrePeriodo(st.periodo)}</div><table class="tabla">
        <tr><th>Modelo</th><th style="text-align:right">% alta + muy alta</th></tr>
        ${Object.entries(r.comparacion_modelos).map(([m, v]) =>
          `<tr><td>${nombreModelo(m)}</td><td class="num">${fmt(v.pct_alta_muy_alta)}</td></tr>`).join("")}</table>`;
      h += miniSerie(r.serie_pct_alta_muy_alta);
      h += tablaFactores(r.factores);
      h += `<div class="subt">Municipios en la zona</div><table class="tabla">${r.municipios.map((m) =>
        `<tr><td>${m.nombre}</td><td class="num">${fmt(m.area_km2, 0)} km²</td></tr>`).join("")}</table>
        <p class="nota">${r.nota}</p>`;
    } else {
      const d = s.tipo === "municipio" ? stats.municipios[s.cvegeo] : stats.estado;
      const pct = d.clases[st.modelo] ? d.clases[st.modelo][st.periodo] : null;
      const rk = d.ranking_alta && d.ranking_alta[st.modelo] ? d.ranking_alta[st.modelo][st.periodo] : null;
      h += `<div class="dato-grande"><div><b>${fmt(d.area_km2, 0)}</b><span>km²</span></div>
        <div><b>${fmt(pctAlta(pct))}%</b><span>alta o muy alta</span></div>
        ${rk ? `<div><b>${rk}/${stats.meta.n_municipios}</b><span>lugar estatal</span></div>` : ""}</div>`;
      h += barraApilada(pct);
      h += `<div class="subt">Comparación de modelos · ${nombrePeriodo(st.periodo)}</div><table class="tabla">
        <tr><th>Modelo</th><th style="text-align:right">% alta + muy alta</th></tr>
        ${Object.keys(d.clases).map((m) =>
          `<tr><td>${nombreModelo(m)}</td><td class="num">${fmt(pctAlta(d.clases[m][st.periodo]))}</td></tr>`).join("")}</table>`;
      const serie = d.clases[st.modelo] ? Object.fromEntries(Object.entries(d.clases[st.modelo]).map(([p, v]) => [p, pctAlta(v)])) : {};
      h += miniSerie(serie);
      h += tablaFactores(d.factores, d.lluvia_anual_mm && d.lluvia_anual_mm[st.periodo]);
      const fc = d.ferrocarril || {};
      if (fc.km_via) {
        const pv = fc.pct_via_por_clase && fc.pct_via_por_clase[st.modelo] && fc.pct_via_por_clase[st.modelo][st.periodo];
        h += `<div class="subt">Vía férrea</div><table class="tabla">
          <tr><td>Longitud en ${s.tipo === "estado" ? "el estado" : "el municipio"}</td><td class="num">${fmt(fc.km_via)} km</td></tr>
          ${pv ? `<tr><td>Tramo sobre vulnerabilidad alta o muy alta</td><td class="num">${fmt(pctAlta(pv))}%</td></tr>` : ""}</table>`;
      }
      const n = d.nitratos;
      if (n && n.pozos) {
        h += `<div class="subt">Nitratos medidos</div><table class="tabla">
          <tr><td>Pozos con dato</td><td class="num">${n.pozos}</td></tr>
          <tr><td>N-NO3 promedio</td><td class="num">${fmt(n.n_no3_media_mg_l, 2)} mg/L</td></tr>
          <tr><td>N-NO3 máximo</td><td class="num">${fmt(n.n_no3_max_mg_l, 2)} mg/L</td></tr></table>`;
      }
    }
    $("info").innerHTML = h;
  }

  function renderTodo() {
    const m = catalog.modelos.find((x) => x.id === st.modelo);
    $("desc-modelo").textContent = m ? m.descripcion : "";
    $("sel-titulo").textContent = st.sel.tipo === "municipio" ? nombres[st.sel.cvegeo]
      : st.sel.tipo === "zona" ? "Zona dibujada" : "Estado de Yucatán";
    $("btn-estado").hidden = st.sel.tipo === "estado";
    renderInfo();
    const sug = {
      estado: ["¿Qué municipios son más vulnerables y por qué?", "¿Qué tan de acuerdo están los modelos?",
        "¿Cómo cambia la vulnerabilidad entre años?", "¿Qué tanta vía férrea cruza zonas muy vulnerables?"],
      municipio: ["¿Qué factor explica más su vulnerabilidad?", "¿Cómo se compara con el promedio estatal?",
        "¿Los modelos coinciden aquí?", "¿Qué implica para los pozos de agua?"],
      zona: ["¿Qué tan vulnerable es esta zona?", "¿Qué factores dominan aquí?",
        "¿Conviene construir o perforar aquí?", "¿Qué municipios se ven involucrados?"],
    }[st.sel.tipo];
    Chat.actualizarContexto(`${etiquetaSel().replace(/^el |^la /, "")} · ${nombreModelo(st.modelo)} · ${nombrePeriodo(st.periodo)}`, sug);
  }

  // ---------------------------------------------------------------- chat -> mapa
  let mencionados = [];
  function resaltar(cves) {
    for (const c of mencionados) map.setFeatureState({ source: "municipios", id: c }, { menc: false });
    mencionados = cves.filter((c) => stats.municipios[c]);
    for (const c of mencionados) map.setFeatureState({ source: "municipios", id: c }, { menc: true });
  }

  function enfocar(cves) {
    const bbs = cves.map((c) => stats.municipios[c] && stats.municipios[c].bbox).filter(Boolean);
    if (!bbs.length) return;
    const b = bbs.reduce((a, x) => [Math.min(a[0], x[0]), Math.min(a[1], x[1]), Math.max(a[2], x[2]), Math.max(a[3], x[3])]);
    map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 60, maxZoom: 11, duration: 900 });
  }

  async function sincronizar(s) {
    if (!s) return;
    let recargar = false;
    if (s.modelo && s.modelo !== st.modelo && catalog.modelos.some((m) => m.id === s.modelo)) {
      st.modelo = s.modelo; $("sel-modelo").value = s.modelo; recargar = true;
    }
    if (s.periodo && s.periodo !== st.periodo && periodos.includes(s.periodo)) {
      st.periodo = s.periodo; $("sel-periodo").value = s.periodo; recargar = true;
    }
    if (recargar) { ponerVuln(); await refrescarZona(); }
    if (s.seleccionar && stats.municipios[s.seleccionar]) {
      seleccionar({ tipo: "municipio", cvegeo: s.seleccionar });
      enfocar(s.resaltar && s.resaltar.length ? s.resaltar : [s.seleccionar]);
    } else if (s.estado) {
      seleccionar({ tipo: "estado" });
      map.fitBounds(catalog.bounds, { padding: 30, duration: 900 });
    } else if (recargar) {
      renderTodo();
    }
    resaltar(s.resaltar && s.resaltar.length > 1 ? s.resaltar : []);
  }

  Chat.init({
    api: CFG.CHAT_API,
    municipios: Object.fromEntries(Object.entries(stats.municipios).map(([c, m]) => [m.nombre, c])),
    alResponder: (datos) => sincronizar(datos.sincronizar),
    alClicMunicipio: (cve) => { seleccionar({ tipo: "municipio", cvegeo: cve }); enfocar([cve]); },
    obtenerContexto: () => ({
      tipo: st.sel.tipo, cvegeo: st.sel.cvegeo || null, modelo: st.modelo, periodo: st.periodo,
      resumen: st.sel.tipo === "zona" ? st.sel.resumen : null,
    }),
  });
  renderTodo();
})();