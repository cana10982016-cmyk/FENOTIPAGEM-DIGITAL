"use strict";
/* Glossário das siglas: lê glossario.json (a mesma fonte usada no laudo e no link do cliente),
   põe a explicação em palavras simples no "?" de cada índice e abre a lista completa. */
(() => {
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const temIDX = () => typeof IDX !== "undefined";
  let G = null;

  // texto do "?" dos índices: nome por extenso + o que mede + como ler, e depois o cálculo
  function explicar() {
    if (!G || !temIDX()) return;
    for (const [k, g] of Object.entries(G.siglas)) {
      const x = IDX[k]; if (!x || x._glos) continue;
      x._glos = true; x.descTec = x.desc;
      x.desc = `${k}: ${g.nome}. ${g.simples} ${g.leitura}` + (x.descTec && !x.campo ? ` Cálculo: ${x.descTec}` : "");
    }
    try { if (typeof setDesc === "function") setDesc(); } catch (_) { }
  }

  // diálogo com todas as siglas
  const dlg = document.createElement("dialog");
  dlg.id = "glosDlg"; dlg.setAttribute("aria-label", "Siglas dos índices");
  dlg.innerHTML = `<div class="glos-head"><b>O que significa cada sigla</b><button type="button" class="icon-btn" id="glosFechar" aria-label="Fechar"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button></div>
    <input type="search" id="glosBusca" placeholder="Procurar sigla ou palavra (ex.: NDVI, falha, doença)" aria-label="Procurar sigla">
    <div id="glosCorpo"></div>`;
  document.body.appendChild(dlg);
  const corpo = dlg.querySelector("#glosCorpo"), busca = dlg.querySelector("#glosBusca");
  dlg.querySelector("#glosFechar").onclick = () => dlg.close();
  dlg.addEventListener("click", e => { if (e.target === dlg) dlg.close(); });

  function visivel(k, g) {  // índices do drone só aparecem se o sistema já calcula (ex.: MATO)
    return ["campo", "estat"].includes(g.grupo) || !temIDX() || IDX[k];
  }
  function desenhar(filtro, foco) {
    if (!G) { corpo.innerHTML = `<p class="hint">Carregando…</p>`; return; }
    const f = (filtro || "").trim().toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
    const casa = (k, g) => !f || (k + " " + g.nome + " " + g.simples + " " + g.leitura).toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").includes(f);
    let h = "";
    for (const gr of G.grupos) {
      const ks = Object.entries(G.siglas).filter(([k, g]) => g.grupo === gr.id && visivel(k, g) && casa(k, g));
      if (!ks.length) continue;
      h += `<h3>${esc(gr.titulo)}</h3><dl>` + ks.map(([k, g]) => `<div class="glos-it${k === foco ? " foco" : ""}" data-k="${esc(k)}"><dt>${esc(k)}</dt>
        <dd><b>${esc(g.nome)}</b><span>${esc(g.simples)}</span><em>${esc(g.leitura)}</em></dd></div>`).join("") + "</dl>";
    }
    corpo.innerHTML = h || `<p class="hint">Nenhuma sigla encontrada.</p>`;
  }
  busca.addEventListener("input", () => desenhar(busca.value));
  function abrir(foco) {
    busca.value = ""; desenhar("", foco);
    if (!dlg.open) dlg.showModal();
    const el = foco && corpo.querySelector(`[data-k="${CSS.escape(foco)}"]`);
    if (el) el.scrollIntoView({ block: "center" }); else corpo.scrollTop = 0;
  }
  window.abrirGlossario = abrir;

  // pontos de entrada: menu lateral, painel do mapa, Resultados e legenda do mapa
  const links = document.querySelector(".nav-links .grp");
  if (links) {
    const a = document.createElement("a"); a.href = "#"; a.id = "glosNav";
    a.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5v-15Z"/><path d="M5 19.5A1.5 1.5 0 0 0 6.5 21H19M9 8h6M9 11.5h4"/></svg><span>Siglas dos índices</span>`;
    a.onclick = e => { e.preventDefault(); document.body.classList.remove("nav-open"); abrir(); };
    const team = document.getElementById("teamBtn");
    (team || links).insertAdjacentElement("afterend", a);
  }
  const lnk = (onde, pos, fn) => {
    const el = document.getElementById(onde); if (!el) return;
    const b = document.createElement("button"); b.type = "button"; b.className = "lnk glos-lnk"; b.textContent = "Ver todas as siglas";
    b.onclick = fn; el.insertAdjacentElement(pos, b);
  };
  const atual = id => () => { const s = document.getElementById(id); abrir(s && s.value); };
  lnk("idxDesc", "afterend", atual("idxSel"));
  lnk("lgDesc", "afterend", atual("idxSel"));
  const rLab = document.querySelector('label[for="rIdx"]');
  if (rLab) {
    const q = document.createElement("button"); q.type = "button"; q.className = "qm"; q.textContent = "?";
    q.setAttribute("aria-label", "O que significa este índice"); q.onclick = e => { e.preventDefault(); atual("rIdx")(); };
    rLab.appendChild(q);
  }

  fetch("glossario.json", { cache: "no-cache" }).then(r => r.json()).then(j => { G = j; explicar(); if (dlg.open) desenhar(busca.value); }).catch(() => { });
})();
