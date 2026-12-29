/* Sincronização com o Avalia: instalar a extensão, ligar e desligar, e ver o que veio. O trabalho é da extensão (avalia-extensao/)
   e do servidor (backend/app/avalia.py). */
const AVA = { ext: null, est: null };
addEventListener("message", e => { if (e.source === window && e.origin === location.origin && e.data && e.data.tipo === "avalia-extensao") { AVA.ext = e.data; if ($("avaDlg").open) avaRender(); } });
const avaDiz = m => postMessage(m, location.origin);
const avaErro = f => async () => { $("avaErr").textContent = ""; try { await f(); } catch (e) { $("avaErr").textContent = e.message; } };
async function avaCarrega() { AVA.est = await API.get("/api/avalia/estado"); avaRender(); }
$("avaBtn").onclick = avaErro(async () => { AVA.est = null; avaRender(); $("avaDlg").showModal(); avaDiz({ tipo: "avalia-ola" }); await avaCarrega(); });
$("avaX").onclick = $("avaFecha").onclick = () => $("avaDlg").close();
$("avaLigar").onclick = avaErro(async () => { const r = await API.post("/api/avalia/chave"); avaDiz({ tipo: "avalia-chave", chave: r.chave }); await avaCarrega(); });
$("avaDesligar").onclick = avaErro(async () => { await API.del("/api/avalia/chave"); avaDiz({ tipo: "avalia-chave", chave: "" }); await avaCarrega(); });
// recarrega a página e volta a este painel
$("avaRecarrega").onclick = () => { sessionStorage.setItem("avaAbrir", "1"); location.reload(); };
if (sessionStorage.getItem("avaAbrir")) { sessionStorage.removeItem("avaAbrir"); const ob = new MutationObserver(() => { if (!$("vList").hidden) { ob.disconnect(); $("avaBtn").click(); } }); ob.observe($("vList"), { attributes: true, attributeFilter: ["hidden"] }); if (!$("vList").hidden) { ob.disconnect(); $("avaBtn").click(); } }
const avaHora = d => d ? new Date(d).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "–";
// a extensão só existe no Chrome (ou parente dele) do computador e só conversa com o endereço principal do app
const avaCel = () => /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
const avaChrome = () => /Chrome\//.test(navigator.userAgent) && !avaCel();
const avaCasa = E => !E.endereco || E.endereco === location.origin;
function avaSemExt() {
  const E = AVA.est, base = E.endereco || location.origin, app = `<b>${esc(base.replace(/^https?:\/\//, ""))}</b>`, t = m => `<p style="margin:12px 0 6px"><b>O botão Ligar sincronização ainda não aparece aqui.</b></p><p style="margin:0">${m}</p>`;
  if (avaCel()) return t(`A sincronização é ligada no computador. Abra ${app} no Google Chrome do computador.`);
  if (!avaChrome()) return t(`Esta janela não é do Google Chrome${matchMedia("(display-mode: standalone)").matches ? " (é o app instalado no computador)" : ""}, e a extensão só funciona nele. Abra o Chrome e entre em ${app}.`);
  if (!avaCasa(E)) return t(`Você está em um endereço antigo do app. Abra <a href="${esc(base)}">${esc(base.replace(/^https?:\/\//, ""))}</a> neste mesmo Chrome.`);
  return t("Esta página não encontrou a extensão. Se você acabou de instalar, clique em <b>Já instalei, recarregar</b>. Se já recarregou, confira em chrome://extensions, neste mesmo perfil do Chrome, se “Avalia para Fenotipagem InovaAgro” está ativada.") + `<p style="margin:14px 0 6px"><b>Para instalar (só uma vez)</b></p><ol style="margin:0;padding-left:20px;line-height:1.6">
    <li><a href="/avalia-extensao.zip" download>Baixe a extensão</a> e abra o arquivo .zip para extrair a pasta “avalia-fenotipagem”. Guarde a pasta: se ela for apagada, a extensão para.</li>
    <li>Na barra de endereço do Chrome, digite <b>chrome://extensions</b> e tecle Enter.</li>
    <li>Ligue “Modo do desenvolvedor”, no canto superior direito.</li>
    <li>Clique em “Carregar sem compactação” e escolha a pasta.</li>
    <li>Volte aqui e clique em <b>Já instalei, recarregar</b>.</li></ol>`;
}
function avaRender() {
  const X = AVA.ext, E = AVA.est, on = !!(X && X.ligada && E && E.ligado);
  $("avaLigar").hidden = !X || !E || on; $("avaDesligar").hidden = !E || !E.ligado; $("avaRecarrega").hidden = !!X || !E || !avaChrome() || !avaCasa(E);
  if (!E) { $("avaSt").innerHTML = '<p class="hint">Carregando…</p>'; $("avaLista").innerHTML = ""; return; }
  let h = "";
  if (!X) h = avaSemExt();
  else if (!on) h = "<p>A extensão está instalada. Clique em <b>Ligar sincronização</b>.</p>";
  else h = "<p><b>Ligada neste navegador.</b> Deixe uma aba do Avalia aberta e logada.</p>";
  if (E.ligado) h += `<p class="hint">Última conferência: ${E.ultima ? avaHora(E.ultima) : "ainda não houve. Abra ou recarregue o Avalia"}.</p>`;
  $("avaSt").innerHTML = h;
  const num = x => parseFloat((x.nome || "").replace("/", ".")) || 0, L = [...E.estudos].sort((a, b) => num(b) - num(a)), fez = L.filter(x => !x.antigo && !x.pedido), pend = L.filter(x => x.antigo || x.pedido);
  const st = x => x.erro ? `<span class="err">${esc(x.erro)}</span>` : x.tid ? `${esc(x.feito || "ligado")}${x.avisos.length ? `<details><summary>${x.avisos.length} aviso(s)</summary><ul style="margin:4px 0 0;padding-left:18px">${x.avisos.map(a => `<li>${esc(a)}</li>`).join("")}</ul></details>` : ""}` : "na fila";
  $("avaLista").innerHTML = (fez.length ? `<p style="margin:14px 0 6px"><b>Estudos sincronizados</b></p><div style="overflow:auto;max-height:260px"><table class="ed"><thead><tr><th>Estudo</th><th>Situação</th><th>Conferido</th></tr></thead><tbody>${fez.map(x => `<tr><td>${x.tid ? `<a href="#" data-abre="${x.tid}">${esc(x.nome)}</a>` : esc(x.nome)}</td><td>${st(x)}</td><td>${avaHora(x.em)}</td></tr>`).join("")}</tbody></table></div>` : "")
    + (pend.length ? `<details style="margin-top:14px"><summary><b>Já implantados no Avalia e fora do app (${pend.length})</b></summary><p class="hint">Estes não entram sozinhos. Escolha os que quer trazer.</p><div class="btns" style="margin:6px 0"><button class="btn" type="button" data-traz="${pend.filter(x => !x.pedido).map(x => x.id).join(",")}">Trazer todos</button></div><div style="overflow:auto;max-height:260px"><table class="ed"><tbody>${pend.map(x => `<tr><td>${esc(x.nome)}</td><td>${x.pedido ? (x.erro ? `<span class="err">${esc(x.erro)}</span>` : "pedido, entra na próxima conferência") : `<button class="btn" type="button" data-traz="${x.id}">Trazer</button>`}</td></tr>`).join("")}</tbody></table></div></details>` : "");
}
$("avaLista").onclick = e => {
  const a = e.target.closest("[data-abre]"), t = e.target.closest("[data-traz]");
  if (a) { e.preventDefault(); $("avaDlg").close(); openTrial(+a.dataset.abre, "ensaio"); }
  if (t && t.dataset.traz) avaErro(async () => { await API.post("/api/avalia/trazer", { ids: t.dataset.traz.split(",") }); const ab = !!$("avaLista").querySelector("details[open]"); await avaCarrega(); if (ab) [...$("avaLista").children].filter(d => d.tagName === "DETAILS").forEach(d => d.open = true); })();
};
