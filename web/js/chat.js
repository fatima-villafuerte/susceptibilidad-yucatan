// Panel del asistente: envía la pregunta + el contexto seleccionado a /api/chat.
(function () {
  const historial = [];
  let cfg = null;

  const $ = (id) => document.getElementById(id);

  function escapar(t) {
    return t.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  let reNombres = null;
  function prepararNombres(mapa) {
    const nombres = Object.keys(mapa || {}).sort((a, b) => b.length - a.length)
      .map((n) => escapar(n).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    reNombres = nombres.length ? new RegExp(`(?<![\\p{L}])(${nombres.join("|")})(?![\\p{L}])`, "gu") : null;
  }

  // nombres de municipio en la respuesta -> enlaces que mueven el mapa
  function enlazar(html) {
    if (!reNombres) return html;
    return html.split(/(<[^>]+>)/).map((trozo) => (trozo.startsWith("<") ? trozo :
      trozo.replace(reNombres, (n) => {
        const cve = cfg.municipios[n] || cfg.municipios[desescapar(n)];
        return cve ? `<a href="#" class="lnk-mun" data-cve="${cve}">${n}</a>` : n;
      }))).join("");
  }
  const desescapar = (t) => t.replace(/&amp;/g, "&").replace(/&#39;/g, "'").replace(/&quot;/g, '"');

  // Markdown mínimo y seguro: párrafos, listas, tablas, encabezados, **negritas**, *cursivas*
  function md(texto) {
    const lineas = escapar(String(texto).trim()).split("\n");
    const esLista = (l) => /^\s*([-*•]|\d+[.)])\s+/.test(l);
    const esTabla = (l) => /^\s*\|.*\|\s*$/.test(l);
    const celdas = (f) => f.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
    const esSeparador = (f) => celdas(f).every((c) => /^:?-{2,}:?$/.test(c));
    const out = [];
    let i = 0;
    while (i < lineas.length) {
      const l = lineas[i];
      if (!l.trim()) { i++; continue; }
      if (esTabla(l)) {
        const filas = [];
        while (i < lineas.length && esTabla(lineas[i])) filas.push(lineas[i++]);
        const conCab = filas.length > 1 && esSeparador(filas[1]);
        const cab = conCab ? `<thead><tr>${celdas(filas[0]).map((c) => `<th>${c}</th>`).join("")}</tr></thead>` : "";
        const cuerpo = filas.slice(conCab ? 2 : 0).filter((f) => !esSeparador(f))
          .map((f) => `<tr>${celdas(f).map((c) => `<td>${c}</td>`).join("")}</tr>`).join("");
        out.push(`<div class="tabla-chat"><table>${cab}<tbody>${cuerpo}</tbody></table></div>`);
      } else if (esLista(l)) {
        const items = [];
        while (i < lineas.length && esLista(lineas[i])) {
          const sangria = /^\s{2,}/.test(lineas[i]);
          items.push(`<li${sangria ? ' class="sub"' : ""}>${lineas[i].replace(/^\s*([-*•]|\d+[.)])\s+/, "")}</li>`);
          i++;
        }
        out.push(`<ul>${items.join("")}</ul>`);
      } else if (/^#{1,6}\s+/.test(l)) {
        out.push(`<p class="titulo-chat">${l.replace(/^#{1,6}\s+/, "")}</p>`);
        i++;
      } else {
        const par = [];
        while (i < lineas.length && lineas[i].trim() && !esLista(lineas[i]) && !esTabla(lineas[i]) && !/^#{1,6}\s+/.test(lineas[i])) par.push(lineas[i++]);
        out.push(`<p>${par.join("<br>")}</p>`);
      }
    }
    return out.join("")
      .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
      .replace(/(^|[^*\w])\*(?!\s)([^*<>]+?)\*(?!\w)/g, "$1<i>$2</i>");
  }

  function agregar(texto, clase, html = false) {
    const div = document.createElement("div");
    div.className = `msg ${clase}`;
    if (html) div.innerHTML = texto; else div.textContent = texto;
    $("chat-mensajes").appendChild(div);
    $("chat-mensajes").scrollTop = $("chat-mensajes").scrollHeight;
    return div;
  }

  async function preguntar(texto) {
    texto = (texto || "").trim();
    if (!texto) return;
    const boton = $("chat-form").querySelector("button");
    boton.disabled = true;
    agregar(texto, "msg-yo");
    const espera = agregar("Analizando los datos…", "msg-bot escribiendo");
    try {
      const r = await fetch(cfg.api, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mensaje: texto, historial: historial.slice(-8), contexto: cfg.obtenerContexto() }),
      });
      const datos = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(datos.error || `Error ${r.status}`);
      espera.remove();
      agregar(enlazar(md(datos.respuesta || "Sin respuesta.")), "msg-bot", true);
      historial.push({ role: "user", content: texto }, { role: "assistant", content: datos.respuesta || "" });
      if (cfg.alResponder) cfg.alResponder(datos);
    } catch (e) {
      espera.remove();
      agregar(`No pude responder: ${e.message}`, "msg-bot msg-error");
    } finally {
      boton.disabled = false;
    }
  }

  function actualizarContexto(etiqueta, sugerencias) {
    $("chat-contexto").textContent = `Contexto: ${etiqueta}`;
    const cont = $("chat-sugerencias");
    cont.innerHTML = "";
    for (const s of sugerencias) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = s;
      b.onclick = () => preguntar(s);
      cont.appendChild(b);
    }
  }

  function init(opciones) {
    cfg = opciones;
    prepararNombres(cfg.municipios);
    $("chat-mensajes").addEventListener("click", (e) => {
      const a = e.target.closest(".lnk-mun");
      if (!a) return;
      e.preventDefault();
      if (cfg.alClicMunicipio) cfg.alClicMunicipio(a.dataset.cve);
    });
    $("chat-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const t = $("chat-input").value;
      $("chat-input").value = "";
      preguntar(t);
    });
    $("chat-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("chat-form").requestSubmit(); }
    });
    $("btn-chat-movil").onclick = () => $("chat").classList.add("abierto");
    $("btn-cerrar-chat").onclick = () => $("chat").classList.remove("abierto");
  }

  window.Chat = { init, preguntar, actualizarContexto, md, enlazar: (h) => enlazar(h), _preparar: prepararNombres, _cfg: (c) => { cfg = c; } };
})();