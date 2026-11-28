// Dibujo de zonas y resumen estadístico con la malla de 1 km (todo en el navegador).
(function () {
  const CONTINUOS = ["elevacion_m", "dist_cenote_m", "dens_fracturas_km_km2", "antropico_pct", "lluvia_mm"];
  const SUMAS = ["cenotes_n", "fracturas_m", "via_ferrea_m"];

  function puntoEnPoligono(x, y, anillo) {
    let dentro = false;
    for (let i = 0, j = anillo.length - 1; i < anillo.length; j = i++) {
      const [xi, yi] = anillo[i], [xj, yj] = anillo[j];
      if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) dentro = !dentro;
    }
    return dentro;
  }

  function resumir(malla, anillo, opciones) {
    const { modelo, periodo, modelos, periodos, nombres } = opciones;
    let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
    for (const [x, y] of anillo) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
    const idx = [];
    for (let i = 0; i < malla.n; i++) {
      const x = malla.lon[i], y = malla.lat[i];
      if (x < x0 || x > x1 || y < y0 || y > y1) continue;
      if (puntoEnPoligono(x, y, anillo)) idx.push(i);
    }
    if (!idx.length) return null;

    const area = idx.reduce((s, i) => s + malla.area_km2[i], 0);
    const pctClases = (clave) => {
      const txt = malla.clases[clave];
      if (!txt) return null;
      const acc = [0, 0, 0, 0];
      let tot = 0;
      for (const i of idx) {
        const c = txt.charCodeAt(i) - 48;
        if (c > 0) { acc[c - 1] += malla.area_km2[i]; tot += malla.area_km2[i]; }
      }
      return tot ? acc.map((v) => +(v / tot * 100).toFixed(1)) : null;
    };

    const comparacion = {};
    for (const m of modelos) {
      const p = pctClases(`${m}|${periodo}`);
      if (p) comparacion[m] = { pct_clases: p, pct_alta_muy_alta: +(p[2] + p[3]).toFixed(1) };
    }
    const serie = {};
    for (const p of periodos) {
      const c = pctClases(`${modelo}|${p}`);
      if (c) serie[p] = +(c[2] + c[3]).toFixed(1);
    }

    const factores = {};
    for (const k of CONTINUOS) {
      const v = malla.valores[k];
      if (!v) continue;
      let s = 0, w = 0;
      for (const i of idx) { s += v[i] * malla.area_km2[i]; w += malla.area_km2[i]; }
      factores[k] = +(s / w).toFixed(2);
    }
    for (const k of SUMAS) {
      const v = malla.valores[k];
      if (!v) continue;
      const s = idx.reduce((a, i) => a + v[i], 0);
      if (k.endsWith("_m")) factores[k.replace(/_m$/, "_km")] = +(s / 1000).toFixed(2);
      else factores[k] = s;
    }

    const porMun = {};
    for (const i of idx) {
      const cve = malla.municipio[i];
      if (cve) porMun[cve] = (porMun[cve] || 0) + malla.area_km2[i];
    }
    const municipios = Object.entries(porMun)
      .sort((a, b) => b[1] - a[1]).slice(0, 8)
      .map(([cve, a]) => ({ cvegeo: cve, nombre: nombres[cve] || cve, area_km2: +a.toFixed(1) }));

    return {
      area_km2: +area.toFixed(1), celdas_1km: idx.length, modelo, periodo,
      pct_clases: comparacion[modelo] ? comparacion[modelo].pct_clases : null,
      comparacion_modelos: comparacion, serie_pct_alta_muy_alta: serie, factores, municipios,
      nota: "Resumen aproximado con malla de 1 km (clase dominante por celda).",
    };
  }

  class DibujoZona {
    constructor(map) {
      this.map = map;
      this.puntos = [];
      this.activo = false;
      this.cursor = null;
      map.addSource("zona", { type: "geojson", data: this._fc() });
      map.addLayer({ id: "zona-relleno", type: "fill", source: "zona", filter: ["==", "$type", "Polygon"],
        paint: { "fill-color": "#0f6e78", "fill-opacity": 0.12 } });
      map.addLayer({ id: "zona-linea", type: "line", source: "zona",
        paint: { "line-color": "#0f6e78", "line-width": 2.5, "line-dasharray": [2, 1] } });
      map.addLayer({ id: "zona-vertices", type: "circle", source: "zona", filter: ["==", "$type", "Point"],
        paint: { "circle-radius": 4, "circle-color": "#fff", "circle-stroke-color": "#0f6e78", "circle-stroke-width": 2 } });
      this._click = (e) => { this.puntos.push([e.lngLat.lng, e.lngLat.lat]); this._pintar(); };
      this._mover = (e) => { this.cursor = [e.lngLat.lng, e.lngLat.lat]; this._pintar(); };
      this._dbl = (e) => { e.preventDefault(); this.terminar(); };
      this._tecla = (e) => { if (e.key === "Escape") this.cancelar(); };
    }

    _fc(cerrado = false) {
      const f = [];
      const pts = this.puntos;
      if (cerrado && pts.length >= 3) {
        f.push({ type: "Feature", geometry: { type: "Polygon", coordinates: [[...pts, pts[0]]] } });
      } else if (pts.length) {
        const linea = this.cursor ? [...pts, this.cursor] : pts;
        if (linea.length >= 2) f.push({ type: "Feature", geometry: { type: "LineString", coordinates: linea } });
        if (pts.length >= 3) f.push({ type: "Feature", geometry: { type: "Polygon", coordinates: [[...linea, pts[0]]] } });
      }
      if (!cerrado) for (const p of pts) f.push({ type: "Feature", geometry: { type: "Point", coordinates: p } });
      return { type: "FeatureCollection", features: f };
    }

    _pintar(cerrado = false) { this.map.getSource("zona").setData(this._fc(cerrado)); }

    iniciar(alTerminar) {
      this.limpiar();
      this.activo = true;
      this.alTerminar = alTerminar;
      this.map.doubleClickZoom.disable();
      this.map.getCanvas().style.cursor = "crosshair";
      this.map.on("click", this._click);
      this.map.on("mousemove", this._mover);
      this.map.on("dblclick", this._dbl);
      window.addEventListener("keydown", this._tecla);
    }

    _salir() {
      this.activo = false;
      this.cursor = null;
      this.map.off("click", this._click);
      this.map.off("mousemove", this._mover);
      this.map.off("dblclick", this._dbl);
      window.removeEventListener("keydown", this._tecla);
      this.map.getCanvas().style.cursor = "";
      setTimeout(() => this.map.doubleClickZoom.enable(), 300);
    }

    terminar() {
      // el doble clic agrega puntos repetidos: se depuran
      const limpio = [];
      for (const p of this.puntos) {
        const u = limpio[limpio.length - 1];
        if (!u || Math.hypot(u[0] - p[0], u[1] - p[1]) > 1e-5) limpio.push(p);
      }
      this.puntos = limpio;
      this._salir();
      if (this.puntos.length < 3) { this.limpiar(); this.alTerminar && this.alTerminar(null); return; }
      this._pintar(true);
      this.alTerminar && this.alTerminar(this.puntos.slice());
    }

    cancelar() { this._salir(); this.limpiar(); this.alTerminar && this.alTerminar(null); }

    limpiar() { this.puntos = []; this.cursor = null; this._pintar(); }
  }

  window.Zona = { resumir, DibujoZona, puntoEnPoligono };
})();
