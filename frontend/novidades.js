"use strict";
/* Sininho de novidades: lê novidades.json e mostra o que mudou no sistema.
   O que cada pessoa já viu fica guardado neste aparelho, separado por usuário. */
(() => {
  const btn = document.getElementById("novBtn"), pop = document.getElementById("novPop"),
    badge = document.getElementById("novBadge"), lista = document.getElementById("novLista");
  if (!btn || !pop) return;
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const dataBR = d => { const [a, m, dd] = String(d || "").split("-"); return dd ? `${dd}/${m}/${a}` : ""; };
  let itens = [];
  const usuario = () => { try { return (typeof ME !== "undefined" && ME && (ME.email || ME.id)) || "anon"; } catch (_) { return "anon"; } };
  const chave = () => "fd_novidades_vistas:" + usuario();
  const vistas = () => { try { return new Set(JSON.parse(localStorage.getItem(chave()) || "[]")); } catch (_) { return new Set(); } };
  const marcar = () => { try { localStorage.setItem(chave(), JSON.stringify(itens.map(i => i.id))); } catch (_) { } };

  function atualizarContador() {
    const v = vistas(), n = itens.filter(i => !v.has(i.id)).length;
    badge.textContent = n > 9 ? "9+" : String(n); badge.hidden = n === 0;
    btn.setAttribute("aria-label", n ? `Novidades: ${n} não lida${n > 1 ? "s" : ""}` : "Novidades");
  }
  function desenhar() {
    const v = vistas();
    lista.innerHTML = itens.length ? itens.map(i => `<li class="nov-it${v.has(i.id) ? "" : " nova"}">
      <div class="nov-meta"><span class="nov-tipo t-${esc((i.tipo || "novidade").normalize("NFD").replace(/[^a-z]/gi, ""))}">${esc(i.tipo || "novidade")}</span><span>${esc(dataBR(i.data))}</span></div>
      <b>${esc(i.titulo)}</b><p>${esc(i.texto)}</p>${i.onde ? `<span class="nov-onde">Onde: ${esc(i.onde)}</span>` : ""}</li>`).join("")
      : `<li class="nov-vazio">Nenhuma novidade por enquanto.</li>`;
  }
  function abrir() { desenhar(); pop.hidden = false; btn.setAttribute("aria-expanded", "true"); marcar(); atualizarContador(); }
  function fechar() { pop.hidden = true; btn.setAttribute("aria-expanded", "false"); }
  btn.addEventListener("click", e => { e.stopPropagation(); pop.hidden ? abrir() : fechar(); });
  document.getElementById("novFechar").addEventListener("click", fechar);
  document.addEventListener("click", e => { if (!pop.hidden && !pop.contains(e.target)) fechar(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !pop.hidden) fechar(); });

  async function carregar() {
    try { const r = await fetch("novidades.json", { cache: "no-cache" }); itens = (await r.json()).itens || []; } catch (_) { itens = []; }
    atualizarContador();
  }
  // o usuário só é conhecido depois do login: reconfere o contador quando a barra superior aparece
  let ultimo = null;
  new MutationObserver(() => { const u = usuario(); if (u !== ultimo) { ultimo = u; atualizarContador(); } })
    .observe(document.getElementById("uName"), { childList: true, characterData: true, subtree: true });
  carregar();
  setInterval(carregar, 30 * 60 * 1000); // novidades publicadas com o sistema aberto aparecem sem recarregar
})();
