"use strict";
/* INOVAAGRO Fenotipagem — site. Fala com a API em /api. */

const $ = id => document.getElementById(id);
const fmt = (x, d) => x == null || !isFinite(x) ? "–" : Number(x).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let toastT; function toast(m) { const t = $("toast"); t.textContent = m; t.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => t.hidden = true, 3000); }
const sleep = ms => new Promise(r => setTimeout(r, ms));

/* ---------------------------------------------------------------- API */
// link do cliente (/p/<token>): mesmo visualizador, só leitura, sem login
const PUB = window.FD_PUB || null;
function pubApi(u) {
  const b = `/api/p/${encodeURIComponent(PUB)}`;
  return u.replace(/^\/api\/ensaios\/\d+\/estatistica/, b + "/estatistica").replace(/^\/api\/ensaios\/\d+$/, b + "/ensaio")
    .replace(/^\/api\/voos\/(\d+)\/previa\.png/, b + "/voos/$1/previa.png").replace(/^\/api\/fundo$/, b + "/fundo");
}
const API = {
  token: (() => { try { return localStorage.getItem("fd_token") || ""; } catch (_) { return ""; } })(),
  setToken(t) { this.token = t; try { t ? localStorage.setItem("fd_token", t) : localStorage.removeItem("fd_token"); } catch (_) { } },
  async req(method, url, body, raw) {
    const opt = { method, headers: {} };
    if (this.token) opt.headers.Authorization = "Bearer " + this.token;
    if (body instanceof FormData) opt.body = body;
    else if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    if (PUB) url = pubApi(url);
    const r = await fetch(url, opt);
    if (r.status === 401 && !PUB) { this.setToken(""); showLogin(); throw new Error("Sessão expirada."); }
    if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch (_) { } throw new Error(typeof m === "string" ? m : JSON.stringify(m)); }
    return raw ? r : r.json();
  },
  get(u) { return this.req("GET", u); }, post(u, b) { return this.req("POST", u, b ?? {}); },
  put(u, b) { return this.req("PUT", u, b); }, del(u) { return this.req("DELETE", u); }, upload(u, fd) { return this.req("POST", u, fd); },
};
async function download(url, name) {
  try {
    const r = await API.req("GET", url, undefined, true);
    const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = name;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  } catch (e) { toast(e.message); }
}

/* ---------------------------------------------------------------- telas */
const VIEWS = ["vLogin", "vList", "vTeam", "vWork"];
function show(v) {
  VIEWS.forEach(x => $(x).hidden = x !== v);
  const inApp = v !== "vLogin";
  $("nav").hidden = $("topbar").hidden = !inApp; document.body.classList.toggle("shell", inApp);
  document.body.classList.remove("nav-open");
  $("navTrial").hidden = v !== "vWork";
  $("backList").setAttribute("aria-current", v === "vList" ? "page" : "false");
  $("teamBtn").setAttribute("aria-current", v === "vTeam" ? "page" : "false");
  if (v === "vList") crumb("Fenotipagem", "Ensaios");
  if (v === "vTeam") crumb("Fenotipagem", "Equipe");
  if (ME) {
    $("uName").textContent = ME.nome || ME.email; $("uPapel").textContent = ME.admin ? "Administrador" : "Técnico";
    $("uAv").textContent = (ME.nome || ME.email).split(/[\s@.]+/).filter(Boolean).slice(0, 2).map(w => w[0].toUpperCase()).join("");
    $("teamBtn").hidden = !ME.admin;
  }
}
function crumb(g, t) { $("crumbGrp").textContent = g; $("crumbTitle").textContent = t; }
$("menuBtn").onclick = () => document.body.classList.toggle("nav-open");
$("navScrim").onclick = () => document.body.classList.remove("nav-open");
let ME = null;

function showLogin() { show("vLogin"); $("lEmail").focus(); }
$("loginForm").addEventListener("submit", async e => {
  e.preventDefault(); $("lErr").textContent = "";
  try { const r = await API.post("/api/auth/login", { email: $("lEmail").value, senha: $("lSenha").value }); API.setToken(r.token); ME = r.usuario; $("lSenha").value = ""; loadSatFontes(); openList(); }
  catch (err) { $("lErr").textContent = err.message; }
});
$("logoutBtn").onclick = () => { API.setToken(""); ME = null; showLogin(); };

/* trocar senha */
$("pwBtn").onclick = () => { $("pwForm").reset(); $("pwErr").textContent = ""; $("pwDlg").showModal(); $("pwAtual").focus(); };
$("pwCancel").onclick = () => $("pwDlg").close();
$("pwForm").addEventListener("submit", async e => {
  e.preventDefault(); $("pwErr").textContent = "";
  if ($("pwNova").value !== $("pwConf").value) { $("pwErr").textContent = "As duas senhas novas não são iguais."; return; }
  try { await API.put("/api/auth/senha", { atual: $("pwAtual").value, nova: $("pwNova").value }); $("pwDlg").close(); toast("Senha trocada"); }
  catch (err) { $("pwErr").textContent = err.message; }
});

/* no site da nuvem não há envio de imagens nem processamento */
let ENVIO = true, ODM = false;
fetch("/api/saude").then(r => r.json()).then(h => {
  ENVIO = h.envio !== false; ODM = !!h.odm && ENVIO;
  $("odmBox").hidden = !ODM; $("odmOff").hidden = ODM || !ENVIO;
  $("drop").hidden = !ENVIO; $("noUpload").hidden = ENVIO;
  if (!ENVIO) { $("runBtn").disabled = true; $("runBtn").title = "Processe pelo computador do servidor"; }
}).catch(() => { });

// lista de ensaios em ordem crescente pelo número no começo do nome ("194 - ICL"); os sem número ficam no fim, por nome
const numEnsaio = t => { const m = /^\s*(\d+)/.exec(t.nome || ""); return m ? +m[1] : Infinity; };
const ordemEnsaio = (a, b) => { const x = numEnsaio(a), y = numEnsaio(b); return x === y ? (a.nome || "").localeCompare(b.nome || "", "pt-BR", { numeric: true, sensitivity: "base" }) || a.id - b.id : x < y ? -1 : 1; };

async function openList() {
  show("vList");
  const box = $("trialCards"); box.innerHTML = '<p class="hint">Carregando…</p>';
  try {
    const list = (await API.get("/api/ensaios")).sort(ordemEnsaio);
    if (!list.length) { box.innerHTML = '<div class="card"><b>Nenhum ensaio ainda.</b><p class="hint">Clique em Novo ensaio para começar.</p></div>'; return; }
    box.innerHTML = `<div class="tlist-wrap"><table class="tlist"><thead><tr><th>Ensaio</th><th>Cliente</th><th>Local</th><th>Cultura</th><th class="n">Tratamentos</th><th class="n">Voos</th><th class="n">Atualizado</th></tr></thead><tbody>${list.map(t => `<tr class="trow" data-id="${t.id}" tabindex="0"><td><b>${esc(t.nome)}</b></td><td data-l="Cliente"${t.cliente ? "" : ' class="vazio"'}>${esc(t.cliente || "–")}</td><td data-l="Local"${t.local ? "" : ' class="vazio"'}>${esc(t.local || "–")}</td><td data-l="Cultura"${t.cultura ? "" : ' class="vazio"'}>${esc(t.cultura || "–")}</td><td class="n" data-l="Tratamentos">${t.tratamentos}</td><td class="n" data-l="Voos">${t.voos}</td><td class="n" data-l="Atualizado">${t.atualizado_em ? new Date(t.atualizado_em).toLocaleDateString("pt-BR") : ""}</td></tr>`).join("")}</tbody></table></div>`;
    box.querySelectorAll("tr[data-id]").forEach(r => { const go_ = () => openTrial(+r.dataset.id); r.onclick = go_; r.onkeydown = e => { if (e.key === "Enter") go_(); }; });
  } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
$("newTrial").onclick = async () => {
  try {
    const t = await API.post("/api/ensaios", { nome: "Novo ensaio", tratamentos: [{ code: "1", sigla: "C", nome: "Controle", ctrl: true }, { code: "2", sigla: "", nome: "" }] });
    openTrial(t.id, "ensaio");
  } catch (e) { toast(e.message); }
};

/* novo ensaio pelo Caderno de campo: o app lê tratamentos (números T), croqui, ficha e clima; a pessoa confere e cria */
// NC.tid: id do ensaio aberto quando a janela atualiza um ensaio que já existe; null quando cria um novo
const NC = { info: null, seq: 0, tid: null, sis: null, sisSeq: 0, lendo: false, guard: null, anexar: true };
const NC_INTRO = $("ncIntro").textContent;
function ncFecha() { $("ncDlg").close(); }
function ncAbre(tid) {
  NC.tid = tid; NC.info = null; NC.seq++; NC.sis = null; NC.sisSeq++; NC.lendo = false; $("ncCad").value = ""; $("ncXls").value = ""; $("ncSis").innerHTML = ""; $("ncXlsBox").hidden = !tid; $("ncTroca").checked = false; $("ncErr").textContent = ""; $("ncResumo").innerHTML = "";
  $("ncTit").textContent = tid ? "Atualizar ensaio pelo Caderno" : "Novo ensaio pelo Caderno";
  $("ncIntro").textContent = tid ? "Confira o que muda e clique em Atualizar ensaio; antes disso nada é alterado. Voos, posição do croqui no mapa e link do cliente ficam como estão." : NC_INTRO;
  $("ncOk").textContent = tid ? "Atualizar ensaio" : "Criar ensaio"; $("ncThHoje").hidden = !tid;
  NC.guard = null; NC.anexar = !tid; ncRender(); $("ncDlg").showModal(); $("ncDlg").scrollTop = 0;
}
$("newTrialCad").onclick = () => ncAbre(null);
$("cadAtualizar").onclick = async () => {
  await flushSave(); const tid = S.trial.id; ncAbre(tid);
  // Caderno e planilha guardados neste ensaio (criação pelo Caderno, Avalia, laudo): lê sem pedir os arquivos de novo
  const seq = NC.seq;
  try {
    const g = await API.get(`/api/ensaios/${tid}/caderno`); if (seq !== NC.seq) return;
    NC.guard = g; if (!g.caderno) NC.anexar = true;
    if (g.caderno) ncLer(null); else if (g.planilha) ncLerXls(); else ncRender();
  } catch (e) { if (seq === NC.seq) { NC.anexar = true; ncRender(); $("ncErr").textContent = "Não consegui ver os arquivos guardados: " + e.message; } }
};
/* arquivos guardados, com a data em que chegaram: sem anexar, a atualização usa estes */
function ncGuardados() {
  const el = $("ncGuard"), G = NC.guard; el.hidden = !NC.tid || (G && !G.caderno && !G.planilha);
  $("ncCadBox").hidden = !NC.anexar; $("ncXlsBox").hidden = !NC.tid || !NC.anexar;
  if (el.hidden) return;
  if (!G) { el.innerHTML = '<p class="hint" style="margin:0">Procurando os arquivos guardados neste ensaio…</p>'; return; }
  const lin = (t, g, inp, falta) => {
    const f = $(inp).files[0]; if (f) return `<div><b>${t}:</b> ${esc(f.name)} <small>(anexado agora)</small></div>`;
    if (!g) return `<div><b>${t}:</b> ${falta}</div>`;
    const d = g.em ? new Date(g.em) : null, dias = d ? Math.floor((Date.now() - d) / 864e5) : 0;
    return `<div><b>${t}:</b> ${esc(g.nome)}<br><small>${g.origem ? "Recebido do " + esc(g.origem) : "Guardado"}${d ? " em " + d.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }) : ", sem data"}</small>${dias >= 7 ? ` <small style="color:#8a4b00"><b>há ${dias} dias. Se houver um mais novo, troque.</b></small>` : ""}</div>`;
  };
  el.innerHTML = `<div style="display:grid;gap:8px;overflow-wrap:anywhere">${lin("Caderno", G.caderno, "ncCad", "nenhum guardado")}${lin("Planilha", G.planilha, "ncXls", "nenhuma guardada. As avaliações do ensaio ficam como estão.")}</div>` + (NC.anexar ? "" : `<div class="btns" style="margin:10px 0 0"><button class="btn" type="button" id="ncTrocar">${G.planilha ? "Trocar arquivos" : "Trocar ou anexar arquivos"}</button></div>`);
  if ($("ncTrocar")) $("ncTrocar").onclick = () => { NC.anexar = true; ncRender(); };
}
/* junta o Caderno ao ensaio aberto: o código e a sigla que o croqui usa não mudam; tratamento que não está no Caderno continua */
function ncJunta(info) {
  const T = S.trial, E = info.ensaio, low = v => String(v || "").trim().toLowerCase(), usados = new Set();
  const novos = E.tratamentos.map(n => {
    const a = T.tratamentos.find(t => !usados.has(t) && low(t.code) === low(n.code)) || T.tratamentos.find(t => !usados.has(t) && t.sigla && low(t.sigla) === low(n.sigla));
    if (!a) return { ...n };
    usados.add(a); return { ...a, sigla: a.sigla || n.sigla, nome: n.nome || a.nome, ctrl: !!n.ctrl, hoje: a.nome || "", era: true };
  });
  const sobra = T.tratamentos.filter(t => !usados.has(t)).map(t => ({ ...t, ctrl: false, hoje: t.nome || "", era: true }));
  const todos = [...novos, ...sobra], av = info.avisos = [...(info.avisos || [])], nm = t => t.sigla || t.code, antes = T.tratamentos.find(t => t.ctrl);
  if (antes && !todos.some(t => t.ctrl)) { const x = todos.find(t => t.code === antes.code); if (x) x.ctrl = true; }
  const agora = todos.find(t => t.ctrl);
  // só o modelo de um ensaio recém-criado (nomes vazios) não merece aviso
  if (sobra.length) av.push(`No app, mas não no Caderno: ${sobra.map(nm).join(", ")}. Continuam no ensaio; se não existem, remova depois na tabela de tratamentos.`);
  const so = novos.filter(t => !t.era); if (so.length && T.tratamentos.length) av.push(`No Caderno, mas não no app: ${so.map(nm).join(", ")}. Entram no ensaio; confira se o croqui os inclui.`);
  if (antes && agora && antes.code !== agora.code) av.push(`A testemunha muda de ${nm(antes)} para ${nm(agora)}: os ganhos passam a ser calculados sobre ela.`);
  E.tratamentos = todos;
  for (const k of ["cliente", "local", "cultura", "variedade"]) E[k] = E[k] || T[k] || "";
  E.nomeCad = E.nome; E.nome = T.nome || E.nome;
  E.observacoes = T.observacoes || String(E.observacoes || "").replace("Criado a partir do", "Atualizado pelo");
  // croqui já preenchido fica: trocar os códigos soltaria os resultados dos voos e as avaliações das parcelas
  // só com a escolha da pessoa, e nunca se já há valores de campo presos às parcelas atuais
  const Q = T.croqui || {}, ce = (q, r, c) => String(((q.cells || [])[r] || [])[c] || "").trim(), temVal = (T.campo || []).some(a => Object.values(a.valores || {}).some(v => Object.values(v || {}).some(x => x != null && x !== "")));
  E.manteve = (Q.cells || []).some(r => (r || []).some(v => v));
  E.igual = !!E.croqui && +Q.rows === E.croqui.rows && +Q.cols === E.croqui.cols && E.croqui.cells.every((l, r) => l.every((v, c) => (v || "") === ce(Q, r, c)));
  E.troca = E.manteve && !!E.croqui && !E.igual && !temVal; E.presa = E.manteve && !!E.croqui && !E.igual && temVal;
}
/* ficha nova por cima da atual; espaçamento e sigla dos dias são padrões do app, não vêm do Caderno, então o que já foi digitado vale */
function ncFichaNova() {
  const cur = S.trial.ficha || {}, F = { ...(NC.info.ensaio.ficha || {}) }, cl = F.clima; delete F.clima;
  for (const k of ["espacamento", "sigla_dias"]) if (cur[k]) delete F[k];
  return { ...cur, ...($("ncFicha").checked ? F : {}), ...($("ncClima").checked && cl ? { clima: cl } : {}) };
}
function ncMuda() {
  if (!NC.tid || !NC.info) { $("ncMuda").innerHTML = ""; return; }
  const cur = S.trial.ficha || {}, nova = ncFichaNova(), br = v => /^\d{4}-\d\d-\d\d$/.test(v) ? v.split("-").reverse().join("/") : v;
  const L = FICHA.filter(([k]) => String(nova[k] || "") !== String(cur[k] || ""));
  $("ncMuda").innerHTML = L.length ? `<label style="display:block;margin:12px 0 6px;font-weight:600">O que muda na ficha</label><div style="overflow:auto"><table class="ed"><thead><tr><th>Campo</th><th>Hoje no app</th><th>Fica</th></tr></thead><tbody>${L.map(([k, l]) => `<tr><td>${esc(l.replace(/ \(ex\..*\)$/, ""))}</td><td>${esc(br(String(cur[k] || "–")))}</td><td>${esc(br(String(nova[k])))}</td></tr>`).join("")}</tbody></table></div>` : '<p class="hint">Nada muda na ficha.</p>';
}
/* croqui que fica depois de atualizar: o atual, ou o do Caderno na mesma posição do mapa */
function ncCroqui() {
  const E = NC.info && NC.info.ensaio, Q = S.trial.croqui || {}; if (!E || !E.croqui || (E.manteve && !(E.troca && $("ncTroca").checked))) return Q;
  return { ...Q, rows: E.croqui.rows, cols: E.croqui.cols, cells: E.croqui.cells };
}
const ncTrts = () => NC.info.ensaio.tratamentos.map(({ hoje, era, ...t }) => ({ ...t, sigla: (t.sigla || "").trim(), nome: (t.nome || "").trim(), ctrl: !!t.ctrl }));
/* planilha .xls: lida com os tratamentos e o croqui que vão ficar, por isso relê quando o Caderno ou o croqui muda */
async function ncLerXls() {
  const f = $("ncXls").files[0], seq = ++NC.sisSeq, tid = NC.tid; NC.sis = null; NC.lendo = !!tid && !!(f || (NC.guard && NC.guard.planilha)); ncRender();
  if (!NC.lendo) { $("ncSis").innerHTML = ""; return; }
  $("ncSis").innerHTML = '<p class="hint">Lendo a planilha…</p>';
  try {
    const fd = new FormData(); if (f) fd.append("planilha", f);
    fd.append("previa", JSON.stringify({ tratamentos: NC.info ? ncTrts() : S.trial.tratamentos, croqui: ncCroqui() }));
    const lida = await API.upload(`/api/ensaios/${tid}/campo/sistema`, fd);
    if (seq !== NC.sisSeq || !S.trial || S.trial.id !== tid) return;
    NC.sis = lida;
    const troca = NC.info && NC.info.ensaio.troca && !$("ncTroca").checked && (lida.fora.length || lida.repetidas.length);
    $("ncSis").innerHTML = (troca ? '<div class="aviso" style="margin:0 0 10px"><b>Nem todas as parcelas da planilha batem com o croqui atual.</b> Para importar todas, marque “Usar o croqui do Caderno no lugar do atual” antes de atualizar.</div>' : "") + sisResumo(lida);
  } catch (e) { if (seq !== NC.sisSeq) return; $("ncSis").innerHTML = `<p class="err">A planilha não vai entrar: ${esc(e.message)}</p>`; }
  NC.lendo = false; ncRender();
}
$("ncXls").onchange = ncLerXls; $("ncTroca").onchange = ncLerXls;
$("ncXlsDrop").onclick = () => $("ncXls").click();
$("ncXlsDrop").onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("ncXls").click(); } };
$("ncFicha").onchange = ncMuda; $("ncClima").onchange = ncMuda;
$("ncCancel").onclick = ncFecha; $("ncX").onclick = ncFecha;
$("ncDlg").addEventListener("click", e => {
  if (e.target !== $("ncDlg")) return;
  const r = $("ncDlg").getBoundingClientRect();
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) ncFecha();
});
// caixa de arrastar: o arquivo solto em qualquer ponto da janela vai para o campo ncCad
$("ncDrop").onclick = () => $("ncCad").click();
$("ncDrop").onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("ncCad").click(); } };
$("ncDlg").addEventListener("dragover", e => { if (!e.dataTransfer.types.includes("Files")) return; e.preventDefault(); $("ncDrop").classList.add("over"); });
$("ncDlg").addEventListener("dragleave", e => { if (!$("ncDlg").contains(e.relatedTarget)) $("ncDrop").classList.remove("over"); });
$("ncDlg").addEventListener("drop", e => {
  if (!e.dataTransfer.types.includes("Files")) return;
  e.preventDefault(); $("ncDrop").classList.remove("over");
  const fs = e.dataTransfer.files;
  const L = [...fs], cad = L.filter(f => /\.docx$/i.test(f.name)), xls = NC.tid ? L.filter(f => /\.(xls|html?)$/i.test(f.name)) : [], fora = L.find(f => !cad.includes(f) && !xls.includes(f));
  if (fora) { $("ncErr").textContent = NC.tid ? `“${fora.name}” não é o Caderno (.docx) nem a planilha do sistema (.xls).` : `“${fora.name}” não é um Caderno em Word (.docx).`; return; }
  if (NC.tid) NC.anexar = true;
  if (cad.length > 1 || xls.length > 1) { $("ncErr").textContent = NC.tid ? "Solte um Caderno e uma planilha por vez." : "Solte um Caderno por vez."; return; }
  $("ncErr").textContent = "";
  const poe = (id, f) => { const d = new DataTransfer(); d.items.add(f); $(id).files = d.files; };
  if (xls.length) poe("ncXls", xls[0]);
  if (cad.length) { poe("ncCad", cad[0]); $("ncCad").onchange(); } else if (xls.length) ncLerXls();
});
$("ncCad").onchange = () => { const f = $("ncCad").files[0]; if (f) ncLer(f); else { NC.seq++; NC.info = null; ncRender(); } };
async function ncLer(f) {
  NC.info = null; ncRender();
  const seq = ++NC.seq;
  $("ncResumo").innerHTML = `<p class="hint">Lendo o Caderno${f ? "" : " guardado"}…</p>`; $("ncErr").textContent = "";
  try {
    const fd = new FormData(); if (f) fd.append("caderno", f);
    const info = await API.upload(NC.tid ? `/api/ensaios/${NC.tid}/caderno/ler` : "/api/ensaios/caderno/ler", fd);
    if (seq !== NC.seq) return;
    if (NC.tid) { if (!S.trial || S.trial.id !== NC.tid) return; ncJunta(info); }
    NC.info = info; const E = info.ensaio;
    $("ncNome").value = E.nome || ""; $("ncCli").value = E.cliente || ""; $("ncLocal").value = E.local || ""; $("ncCult").value = E.cultura || ""; $("ncVar").value = E.variedade || "";
    const cl = (E.ficha || {}).clima; $("ncClima").disabled = !cl; $("ncFicha").checked = true;
    // clima de outra fonte (Open-Meteo, estação) só é trocado se a pessoa marcar
    const cc = NC.tid ? (S.trial.ficha || {}).clima : null; $("ncClima").checked = !!cl && (!cc || cc.fonte === cl.fonte);
    $("ncClimaTxt").textContent = cl ? `Clima do Caderno (${cl.dias.length} dias)${cc ? `, no lugar do atual (${cc.fonte || "sem fonte"}, ${(cc.dias || []).length} dias)` : ""}` : "Clima (o Caderno não traz)";
  } catch (err) { if (seq === NC.seq) { $("ncResumo").innerHTML = ""; $("ncErr").textContent = err.message; } }
  if (seq !== NC.seq) return;
  if (NC.tid) await ncLerXls(); else ncRender();
}
function ncRender() {
  ncGuardados();
  const I = NC.info, g = I && I.guardado, arq = $("ncCad").files[0] || (g ? { name: g.nome } : null);
  $("ncDrop").classList.toggle("tem", !!arq);
  $("ncDrop").innerHTML = arq ? `<b>${esc(arq.name)}</b><br><small>Arraste outro ou clique para trocar</small>` : "<b>Arraste o Caderno aqui</b> ou clique para escolher<br><small>.docx</small>";
  if (g && !$("ncCad").files[0]) $("ncDrop").innerHTML = `<b>${esc(g.nome)}</b><br><small>Caderno já guardado neste ensaio${g.em ? " em " + new Date(g.em).toLocaleDateString("pt-BR") : ""}. Arraste outro ou clique para trocar</small>`;
  const px = $("ncXls").files[0]; $("ncXlsDrop").classList.toggle("tem", !!px);
  $("ncXlsDrop").innerHTML = px ? `<b>${esc(px.name)}</b><br><small>Arraste outra ou clique para trocar</small>` : "<b>Arraste a planilha aqui</b> ou clique para escolher<br><small>.xls, opcional</small>";
  $("ncEd").hidden = !I; $("ncOk").disabled = NC.lendo || !(I || NC.sis); $("ncTrocaBox").hidden = !(I && I.ensaio.troca); ncMuda();
  if (!I) { if (!arq) $("ncResumo").innerHTML = ""; return; }
  const E = I.ensaio, F = E.ficha || {};
  const linhas = [...(NC.tid ? [["Caderno", E.nomeCad || "–"]] : []), ["Delineamento", `${I.delineamento || "–"} · ${I.n_rep || "?"} repetições · parcela ${I.parcela || "–"}`],
    ["Instalação", F.data_instalacao ? F.data_instalacao.split("-").reverse().join("/") + ` (${I.aplicacoes} aplicação${I.aplicacoes === 1 ? "" : "ões"})` : "–"],
    ["Avaliações no Caderno", (I.aval || []).join("; ") || "–"]];
  let h = `<table><tbody>${linhas.map(r => `<tr><th>${esc(r[0])}</th><td>${esc(r[1])}</td></tr>`).join("")}</tbody></table>`;
  (I.avisos || []).forEach(a => h += `<div class="aviso">${esc(a)}</div>`);
  if (I.existente) h += `<div class="aviso">Já existe um ensaio chamado “${esc(I.existente.nome)}”. <a href="#" id="ncAbrir">Abrir o que já existe</a> ou mude o nome abaixo para criar outro.</div>`;
  $("ncResumo").innerHTML = h;
  if (I.existente) $("ncAbrir").onclick = e => { e.preventDefault(); ncFecha(); openTrial(I.existente.id, "ensaio"); };
  $("ncTrts").tBodies[0].innerHTML = E.tratamentos.map((t, i) => `<tr><td>${esc(t.code)}</td><td><input type="text" data-i="${i}" data-k="sigla" value="${esc(t.sigla || "")}" style="width:64px"${t.era && t.sigla ? ' readonly title="Sigla usada no croqui"' : ""}></td>${NC.tid ? `<td>${esc(t.era ? t.hoje || "–" : "novo")}</td>` : ""}<td><input type="text" data-i="${i}" data-k="nome" value="${esc(t.nome || "")}"></td><td><input type="radio" name="ncCtrl" data-i="${i}"${t.ctrl ? " checked" : ""} aria-label="Testemunha ${esc(t.sigla || t.code)}"></td></tr>`).join("");
  const C_ = E.croqui, ctrl = new Set(E.tratamentos.filter(t => t.ctrl).map(t => t.code));
  const mapaTxt = E.troca ? "Fica na mesma área do mapa: confira em Croqui se a posição das parcelas bate com o campo (Girar 90° muda o lado em que começa a 1ª linha) e processe os voos de novo, porque os índices são por parcela." : "Depois é só posicionar no mapa em Croqui.";
  $("ncCroqui").innerHTML = E.manteve && !(E.troca && $("ncTroca").checked) ? `<p class="hint" style="margin:6px 0 0">${E.igual ? "O croqui do ensaio já é igual ao do Caderno." : E.presa ? "O croqui do Caderno é diferente, mas o atual fica: já há avaliações de campo ligadas às parcelas dele." : "O croqui atual do ensaio fica como está."}</p>` : C_ ? `<p class="hint" style="margin:0 0 6px">${C_.rows} linhas × ${C_.cols} colunas, como no Caderno (código = tratamento + bloco, ex.: 3B). ${mapaTxt}</p><div style="overflow:auto"><table><tbody>${C_.cells.map(r => `<tr>${r.map(v => `<td${ctrl.has(String(v).replace(/[A-Z]$/, "")) ? ' class="ctrl"' : ""}>${esc(v || "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
    : '<p class="hint" style="margin:0">Sem croqui no Caderno: monte em Croqui depois de criar.</p>';
}
$("ncTrts").addEventListener("input", e => {
  const i = e.target.dataset.i; if (i == null || !NC.info) return;
  const T = NC.info.ensaio.tratamentos;
  if (e.target.type === "radio") { T.forEach((t, j) => t.ctrl = j === +i); ncRender(); } else T[+i][e.target.dataset.k] = e.target.value;
});
$("ncForm").onsubmit = async ev => {
  ev.preventDefault(); if (NC.lendo) return;
  if (NC.tid) return ncAtualiza();
  if (!NC.info) return;
  const E = NC.info.ensaio, nome = $("ncNome").value.trim();
  if (!nome) { $("ncErr").textContent = "Dê um nome ao ensaio."; return; }
  let ficha = $("ncFicha").checked ? { ...(E.ficha || {}) } : {};
  if (!$("ncClima").checked) delete ficha.clima; else if (!$("ncFicha").checked && E.ficha && E.ficha.clima) ficha = { clima: E.ficha.clima };
  const body = { nome, cliente: $("ncCli").value.trim(), local: $("ncLocal").value.trim(), cultura: $("ncCult").value.trim(), variedade: $("ncVar").value.trim(),
    observacoes: E.observacoes || "", tratamentos: E.tratamentos.map(t => ({ code: t.code, sigla: (t.sigla || "").trim(), nome: (t.nome || "").trim(), ...(t.ctrl ? { ctrl: true } : {}) })), ficha };
  if (E.croqui) body.croqui = E.croqui;
  $("ncOk").disabled = true; $("ncErr").textContent = "";
  try {
    const t = await API.post("/api/ensaios", body); let guardou = true;
    // guarda o Caderno no ensaio: o laudo em Word usa este arquivo sem pedir de novo
    const cf = $("ncCad").files[0];
    if (cf) { try { const fd = new FormData(); fd.append("caderno", cf); await API.upload(`/api/ensaios/${t.id}/caderno`, fd); } catch (_) { guardou = false; } }
    ncFecha(); toast(guardou ? "Ensaio criado a partir do Caderno" : "Ensaio criado, mas o arquivo do Caderno não ficou guardado"); openTrial(t.id, "ensaio");
  } catch (err) { $("ncErr").textContent = err.message; $("ncOk").disabled = false; }
};
async function ncAtualiza() {
  if (!NC.info && !NC.sis) return;
  const tid = NC.tid, T = S.trial, cf = $("ncCad").files[0]; if (!T || T.id !== tid) { ncFecha(); return; }
  const v = id => $(id).value.trim();
  const body = NC.info ? { nome: v("ncNome"), cliente: v("ncCli"), local: v("ncLocal"), cultura: v("ncCult"), variedade: v("ncVar"), observacoes: NC.info.ensaio.observacoes || "",
    tratamentos: ncTrts(), ficha: ncFichaNova(), croqui: ncCroqui() } : {};
  if (NC.info && !body.nome) { $("ncErr").textContent = "Dê um nome ao ensaio."; return; }
  // planilha guardada (não anexada agora): não troca o que foi digitado à mão no app
  if (NC.sis) body.campo = campoJunta(T.campo, NC.sis.avaliacoes, !$("ncXls").files[0]);
  $("ncOk").disabled = true; $("ncErr").textContent = "";
  try {
    await API.put("/api/ensaios/" + tid, body);
    let guardou = true;
    if (cf) { try { const fd = new FormData(); fd.append("caderno", cf); await API.upload(`/api/ensaios/${tid}/caderno`, fd); } catch (_) { guardou = false; } }
    const px = $("ncXls").files[0];
    if (px && NC.sis) { try { const fd = new FormData(); fd.append("planilha", px); await API.upload(`/api/ensaios/${tid}/planilha`, fd); } catch (_) { guardou = false; } }
    ncFecha(); await openTrial(tid, "ensaio"); toast(guardou ? "Ensaio atualizado" : "Ensaio atualizado, mas um dos arquivos não ficou guardado");
  } catch (err) { $("ncErr").textContent = err.message; $("ncOk").disabled = false; }
}

/* equipe */
$("teamBtn").onclick = e => { e.preventDefault(); flushSave(); openTeam(); };
async function openTeam() {
  show("vTeam");
  const us = await API.get("/api/usuarios");
  $("teamBody").innerHTML = us.map(u => `<tr><td>${esc(u.nome)}</td><td>${esc(u.email)}</td><td>${u.admin ? "Administrador" : "Técnico"}${u.ativo ? "" : " (inativo)"}</td>
    <td>${u.ativo && u.id !== ME.id ? `<button class="btn" data-off="${u.id}">Desativar</button>` : ""}</td></tr>`).join("");
}
$("teamBody").addEventListener("click", async e => { const id = e.target.dataset.off; if (!id) return; await API.del("/api/usuarios/" + id); openTeam(); });
$("teamForm").addEventListener("submit", async e => {
  e.preventDefault(); $("nErr").textContent = "";
  try { await API.post("/api/usuarios", { nome: $("nNome").value, email: $("nEmail").value, senha: $("nSenha").value, admin: $("nAdmin").checked }); e.target.reset(); toast("Pessoa cadastrada"); openTeam(); }
  catch (err) { $("nErr").textContent = err.message; }
});

/* ---------------------------------------------------------------- índices */
const IDX = {
  CC: { l: "Cobertura vegetal (CC)", u: "%", d: 1, desc: "Porcentagem de pixels classificados como planta (ExG acima do limiar)." },
  ExG: { l: "Excesso de verde (ExG)", u: "", d: 3, desc: "2g − r − b, com r, g, b normalizados pela soma RGB. Woebbecke et al. (1995)." },
  ExGR: { l: "ExG − ExR", u: "", d: 3, desc: "ExG − (1,4r − g). Acima de zero indica vegetação. Meyer & Neto (2008)." },
  VARI: { l: "VARI", u: "", d: 3, desc: "(G − R) / (G + R − B). Gitelson et al. (2002)." },
  GLI: { l: "GLI", u: "", d: 3, desc: "(2G − R − B) / (2G + R + B). Louhaichi et al. (2001)." },
  NGRDI: { l: "NGRDI", u: "", d: 3, desc: "(G − R) / (G + R), também chamado GRVI. Tucker (1979)." },
  MGRVI: { l: "MGRVI", u: "", d: 3, desc: "(G² − R²) / (G² + R²). Bendig et al. (2015)." },
  RGBVI: { l: "RGBVI", u: "", d: 3, desc: "(G² − B·R) / (G² + B·R). Bendig et al. (2015)." },
  TGI: { l: "TGI", u: "", d: 3, desc: "G − 0,39R − 0,61B (escala 0–1). Índice triangular de verde, ligado à clorofila; funciona com câmera RGB comum. Hunt et al. (2013)." },
  NGBDI: { l: "NGBDI", u: "", d: 3, desc: "(G − B) / (G + B). Diferença normalizada verde-azul; complementa o NGRDI em câmeras RGB. Du & Noguchi (2017)." },
  LAB_L: { l: "Claridade da planta (L*)", u: "", d: 1, desc: "L* do espaço de cor CIELab, só nos pixels de planta: 0 é preto, 100 é branco. Folha mais clara ou amarelada tem L* maior." },
  LAB_A: { l: "Verde da planta (a*)", u: "", d: 2, inv: true, desc: "a* do CIELab nos pixels de planta: quanto mais negativo, mais verde. Sobe (fica menos negativo) com amarelecimento, seca e doença." },
  LAB_B: { l: "Amarelo da planta (b*)", u: "", d: 2, desc: "b* do CIELab nos pixels de planta: positivo é amarelo. Ajuda a ver deficiência de nitrogênio e senescência." },
  ExGveg: { l: "ExG da planta", u: "", d: 3, desc: "ExG médio só dos pixels de planta: vigor do verde sem a influência do solo exposto." },
  SINT: { l: "Sintoma avermelhado no dossel", u: "%", d: 2, inv: true, desc: "Porcentagem do dossel com pixels avermelhados dentro da folhagem (estria vermelha, ferrugem, queima). Inclui um pouco de solo visto por buracos do dossel: é um índice relativo, compare tratamentos e calibre com a nota de campo. Melhor com voo baixo (1–2 cm/px)." },
  ExR: { l: "Excesso de vermelho do dossel (ExR)", u: "", d: 3, inv: true, desc: "1,4r − g só nos pixels do dossel (sem o solo entre as linhas). Sobe quando as folhas avermelham. Meyer & Neto (2008)." },
  RCC: { l: "Fração do vermelho do dossel (RCC)", u: "", d: 4, inv: true, desc: "R / (R + G + B) só nos pixels do dossel. Sobe com lesões avermelhadas e folhas secando." },
  GRVI: { l: "GRVI do dossel", u: "", d: 3, desc: "(G − R) / (G + R) só nos pixels do dossel. Cai quando a folha perde verde e ganha vermelho; usado para ferrugem da cana com RGB (Simões & Amaral, 2022). Tucker (1979)." },
  TEX_CON: { l: "Textura: contraste", u: "", d: 2, desc: "Contraste da matriz de coocorrência (GLCM) do canal verde no dossel: diferenças entre pixels vizinhos. Lesões e estrias aumentam. Haralick et al. (1973)." },
  TEX_HOM: { l: "Textura: homogeneidade", u: "", d: 3, desc: "Homogeneidade da GLCM do dossel: folha lisa e uniforme dá valor alto; manchas e estrias baixam. Haralick et al. (1973)." },
  TEX_ENT: { l: "Textura: entropia", u: "bits", d: 2, desc: "Entropia da GLCM do dossel: quanto mais variada a textura da folhagem, maior. Haralick et al. (1973)." },
  SOLO: { l: "Solo visível", u: "%", d: 1, inv: true, desc: "Porcentagem da parcela com solo à vista (nem planta nem sombra). Cai à medida que o dossel fecha; junto com o CV da altura, mostra a uniformidade da parcela." },
  MATO: { l: "Mato (plantas daninhas)", u: "%", d: 1, inv: true, desc: "Porcentagem da área da parcela com mato, como grama-seda. A cana é reconhecida pela posição na linha de plantio e pela cor e textura do centro da linha; o que foge disso e forma mancha é mato. O mato não conta na cobertura (CC) e não tapa falhas. Use em grade para ver as reboleiras. Precisa de linhas visíveis (antes de o dossel fechar). Baseado em Di Girolamo-Neto et al. (2019)." },
  FALHA: { l: "Falhas de plantio", u: "%", d: 1, inv: true, desc: "Porcentagem do comprimento das linhas sem planta em trechos de 0,5 m ou mais (critério de Stolf). Quanto menor, melhor." },
  FALHA_MHA: { l: "Falhas por hectare", u: "m/ha", d: 0, inv: true, desc: "Metros de falha (trechos sem cana de 0,5 m ou mais) por hectare de linha medida: falhas em m ÷ (comprimento das linhas × espaçamento)." },
  FALHA_N: { l: "Nº de falhas por 100 m de linha", u: "", d: 1, inv: true, desc: "Quantos trechos de falha há a cada 100 m de linha. Junto com as falhas em m/ha, separa muitas falhas curtas de poucas falhas longas." },
  ESTANDE: { l: "Estande (linha com cana)", u: "m/ha", d: 0, desc: "Metros de linha com cana por hectare (linha medida menos as falhas). Com 1,5 m de espaçamento, o máximo é 6.667 m/ha." },
  ALT: { l: "Altura de plantas", u: "m", d: 2, desc: "Altura do dossel pelo modelo 3D (DSM) menos o terreno: o DSM do voo de solo exposto, quando marcado (Martello et al., 2025), ou o solo estimado nos carreadores e entrelinhas do próprio voo. Percentil 95 dentro da parcela." },
  ALT_P50: { l: "Altura mediana do dossel", u: "m", d: 2, desc: "Metade dos pixels de planta da parcela está abaixo desta altura. Se fica bem abaixo da altura (p95), o dossel é irregular." },
  ALT_CV: { l: "Desuniformidade da altura (CV)", u: "%", d: 1, inv: true, desc: "Coeficiente de variação da altura dos pixels de planta. Sobe com falhas, touceiras fracas e acamamento. Percentis e CV da altura pelo DSM previram a população de colmos com R² 0,79 em cana na Austrália." },
  CRESC: { l: "Crescimento em altura", u: "cm/dia", d: 2, desc: "Quanto a altura (DSM) subiu por dia desde o voo anterior que mediu a mesma parcela. Compara parcela com parcela entre datas, por isso alinhe as datas antes (Croqui › Alinhar as datas)." },
  VOL: { l: "Volume do dossel", u: "m³/m²", d: 3, desc: "Cobertura × altura: metros cúbicos de dossel por m² de parcela. Junta as duas medidas que mais explicam o TCH (Sumesh et al., 2021)." },
  NDVI: { l: "NDVI", u: "", d: 3, desc: "(NIR − R) / (NIR + R). Precisa de câmera multiespectral com banda infravermelha. Rouse et al. (1974)." },
  NDRE: { l: "NDRE", u: "", d: 3, desc: "(NIR − RedEdge) / (NIR + RedEdge). Sensível ao nitrogênio e à clorofila em dossel fechado. Barnes et al. (2000)." },
  GNDVI: { l: "GNDVI", u: "", d: 3, desc: "(NIR − G) / (NIR + G). Gitelson et al. (1996)." },
};
const IDXK = Object.keys(IDX);
// só mostra os índices que existem nos resultados do ensaio (ex.: NDVI só com imagem multiespectral)
function idxAvail() {
  const have = new Set(); for (const f of (S && S.flights) || []) for (const r of Object.values(f.resultados || {})) { for (const k in r) if (r[k] != null) have.add(k); break; }
  const ks = IDXK.filter(k => have.has(k)); return ks.length ? ks : IDXK.filter(k => !["FALHA", "FALHA_MHA", "FALHA_N", "ESTANDE", "MATO", "SOLO", "ALT", "ALT_P50", "ALT_CV", "CRESC", "VOL", "NDVI", "NDRE", "GNDVI", "SINT", "ExR", "RCC", "GRVI", "TEX_CON", "TEX_HOM", "TEX_ENT"].includes(k));
}
function fillIdxSel(id) { const el = $(id), v = el.value, ks = idxAvail(), h = ks.map(k => `<option value="${k}">${IDX[k].l}</option>`).join(""); if (el.dataset.h !== h) { el.innerHTML = h; el.dataset.h = h; el.value = ks.includes(v) ? v : "CC"; } }
const FAMILIA_INV = k => IDX[k] && IDX[k].inv;

/* ---------------------------------------------------------------- estado do ensaio */
const S = { trial: null, flights: [], bmp: {}, bmpK: {}, cur: null, step: "mapa", view: { s: 1, tx: 0, ty: 0 }, pick: null, masks: {} };
const curFlight = () => S.flights.find(f => f.id === S.cur) || null;
const readyFlights = () => S.flights.filter(f => f.previa_w && S.bmp[f.id]);
const C = () => S.trial.croqui;

async function openTrial(id, step) {
  show("vWork"); S.bmp = {}; S.bmpK = {}; S.masks = {}; S.cur = null; S.pcModo = null; S.pcCliques = {}; S.al = null;
  avSis = null; avSisSeq++; $("avSis").hidden = true; // a prévia da planilha é do ensaio anterior
  try { S.trial = await API.get("/api/ensaios/" + id); } catch (e) { toast(e.message); openList(); return; }
  const c = S.trial.croqui;
  S.trial.croqui = Object.assign({ kind: null, corners: null, rows: 4, cols: 6, margin: 8, gx: 4, gy: 5, cells: [] }, c || {});
  S.trial.ajustes = Object.assign({ thr_mode: "otsu", thr_value: 0.05 }, S.trial.ajustes || {});
  S.flights = S.trial.voos; fillIdxSel("idxSel"); fillIdxSel("rIdx"); fillTrial(); fillCroq(); renderFlights(); renderDateRadios();
  $("thrMode").value = S.trial.ajustes.thr_mode; $("thrVal").value = S.trial.ajustes.thr_value; $("thrFixedF").hidden = S.trial.ajustes.thr_mode !== "fixed";
  $("espac").value = S.trial.ajustes.espac_m ?? 1.5; $("falhaMin").value = S.trial.ajustes.falha_min_m ?? 0.5; $("matoChk").checked = S.trial.ajustes.mato !== false; setDesc();
  $("recM").value = S.trial.ajustes.recorte_m ?? 2; recStatus();
  $("saved").textContent = "";
  go(step || (S.flights.length ? "mapa" : "ensaio"));
  await loadPreviews(); pollIfBusy();
}
$("backList").onclick = e => { e.preventDefault(); flushSave(); openList(); };

async function loadPreviews() {
  for (const f of S.flights) {
    // a prévia muda quando o voo é recortado: recarrega se o tamanho ou os limites mudarem
    const key = JSON.stringify([f.previa_w, f.previa_h, f.limites]);
    if (!f.previa_w || (S.bmp[f.id] && S.bmpK[f.id] === key) || f.status === "preparando") continue;
    try {
      const r = await API.req("GET", `/api/voos/${f.id}/previa.png?v=${encodeURIComponent(key.length + ":" + f.previa_w + "x" + f.previa_h + ":" + (f.limites || []).join(","))}`, undefined, true);
      const troca = !!S.bmpK[f.id]; S.bmp[f.id] = await createImageBitmap(await r.blob()); S.bmpK[f.id] = key; delete S.masks[f.id];
      if (troca && f.id === S.cur) fitView();
      if (!S.cur) { S.cur = f.id; fitView(); }
    } catch (e) { console.warn(e); }
  }
  if (!S.cur && readyFlights().length) S.cur = readyFlights()[0].id;
  renderFlights(); renderDateRadios(); renderAlinhar(); renderPC(); renderCmp(); draw();
}
async function refreshTrial() {
  const t = await API.get("/api/ensaios/" + S.trial.id);
  S.flights = t.voos; S.trial.voos = t.voos; await loadPreviews(); markDone();
}
let polling = false;
async function pollIfBusy() {
  if (polling) return; polling = true;
  try {
    while (S.trial && S.flights.some(f => ["preparando", "calculando", "montando"].includes(f.status))) {
      await sleep(S.flights.some(f => f.status === "montando") ? 8000 : 2500); if (!S.trial) break; await refreshTrial(); runStatusFromFlights();
    }
  } finally { polling = false; }
  runStatusFromFlights(); recStatus(); renderAlinhar(); alResumo(); renderPC(); pcRecarregar(); if (S.step === "resultados") renderResults();
}

/* salvar automático */
let saveT = null, dirty = false;
function save() { campoRev++; dirty = true; $("saved").textContent = "Salvando…"; clearTimeout(saveT); saveT = setTimeout(flushSave, 700); }
async function flushSave() {
  if (PUB) { dirty = false; return; }
  if (!dirty || !S.trial) return; dirty = false; clearTimeout(saveT);
  const t = S.trial;
  try {
    await API.put("/api/ensaios/" + t.id, { nome: t.nome, cliente: t.cliente, local: t.local, cultura: t.cultura, variedade: t.variedade, observacoes: t.observacoes, tratamentos: t.tratamentos, croqui: t.croqui, ajustes: t.ajustes, campo: t.campo || [], ficha: t.ficha || {} });
    $("saved").textContent = "Salvo";
  } catch (e) { $("saved").textContent = "Não salvou"; toast(e.message); }
}
window.addEventListener("beforeunload", () => { if (dirty) flushSave(); });

/* ---------------------------------------------------------------- navegação */
function go(step) {
  S.step = step;
  document.querySelectorAll("#steps a").forEach(b => b.setAttribute("aria-current", b.dataset.s === step ? "page" : "false"));
  document.body.classList.remove("nav-open");
  document.querySelectorAll("#side section").forEach(s => s.hidden = s.dataset.p !== step);
  const res = step === "resultados", cmp = step === "campo", pv = step === "voo", lau = step === "laudos", full = res || cmp || pv || lau;
  $("results").hidden = !res; $("laudosView").hidden = !lau; $("campoView").hidden = !cmp; $("vooView").hidden = !pv; $("view").hidden = full; $("side").hidden = full;
  $("work").style.gridTemplateColumns = full ? "1fr" : ""; $("work").dataset.step = step;
  if (step !== "mapa" && step !== "croqui") setFull(false);
  if (step === "mapa" && S.procSet !== S.trial.id) { S.procSet = S.trial.id; $("procBox").open = !S.flights.some(f => f.tem_resultados); }
  if (lau) { flushSave(); } else if (res) { flushSave(); renderResults(); } else if (cmp) { renderCampo(); } else if (pv) { if (window.renderPlanoVoo) window.renderPlanoVoo(); } else { resize(); draw(); }
  if (step !== "croqui") { setPick(null); if (S.pcModo) { S.pcModo = null; pcBadge(); } }
  markDone();
}
function markDone() {
  if (!S.trial) return;
  const ok = { ensaio: S.trial.tratamentos.length > 0, voo: !!(((S.trial.ajustes || {}).plano_voo || {}).area || []).length, imagens: S.flights.some(f => f.status === "pronto" || f.status === "processado"), croqui: !!C().corners && parsedPlots().valid, mapa: S.flights.some(f => f.tem_resultados), campo: (S.trial.campo || []).some(a => Object.keys(a.valores || {}).length) };
  document.querySelectorAll("#steps a").forEach(b => b.classList.toggle("done", !!ok[b.dataset.s]));
  syncMSteps();
  $("trialName").textContent = S.trial.nome || "Ensaio";
  crumb(S.trial.nome || "Ensaio", { ensaio: "Ensaio", voo: "Plano de voo", imagens: "Voos", croqui: "Croqui", mapa: "Mapa", campo: "Campo", resultados: "Resultados", laudos: "Laudos" }[S.step] || "");
}
document.querySelectorAll("#steps a").forEach(b => b.addEventListener("click", e => { e.preventDefault(); go(b.dataset.s); }));
/* barra de etapas no celular: espelho do menu lateral, sempre à vista */
function syncMSteps() {
  const bar = $("mSteps"); if (!bar) return;
  if (!bar.children.length) {
    bar.innerHTML = $("steps").innerHTML;
    bar.querySelectorAll("a").forEach(b => b.addEventListener("click", e => { e.preventDefault(); go(b.dataset.s); window.scrollTo(0, 0); }));
  }
  let cur = null;
  bar.querySelectorAll("a").forEach(b => { const src = document.querySelector(`#steps a[data-s="${b.dataset.s}"]`); const on = src.getAttribute("aria-current") === "page"; b.setAttribute("aria-current", on ? "page" : "false"); b.classList.toggle("done", src.classList.contains("done")); if (on) cur = b; });
  if (cur && bar.offsetParent) bar.scrollTo({ left: cur.offsetLeft - (bar.clientWidth - cur.offsetWidth) / 2, behavior: "smooth" });
}

/* ---------------------------------------------------------------- ensaio */
const TF = { tNome: "nome", tCliente: "cliente", tLocal: "local", tCultura: "cultura", tVar: "variedade", tObs: "observacoes" };
function fillTrial() { for (const [k, f] of Object.entries(TF)) $(k).value = S.trial[f] || ""; renderTrts(); renderFicha(); }
/* ficha do ensaio e clima */
const FICHA = [["titulo", "Título do relatório", 2], ["responsavel", "Responsável técnico"], ["cidade_emissao", "Cidade de emissão"],
  ["fazenda", "Fazenda"], ["municipio", "Município / UF"], ["latitude", "Latitude (ex.: -19,30 ou 19°18'S)"], ["longitude", "Longitude (ex.: -48,40)"],
  ["altitude", "Altitude (m)"], ["solo", "Solo"], ["koppen", "Clima (Köppen)"], ["chuva_anual", "Chuva média anual (mm)"], ["corte", "Corte"],
  ["espacamento", "Espaçamento (m)"], ["area_parcela", "Área da parcela (m²)"], ["data_instalacao", "Instalação / 1ª aplicação", 0, "date"],
  ["data_colheita", "Colheita", 0, "date"], ["sigla_dias", "Sigla dos dias (ex.: DA1A, DAP)"], ["tbase", "Temperatura base para graus-dia (°C, padrão 12)"], ["producao_anterior", "Produção do corte anterior"],
  ["aplicacao", "Aplicação (equipamento, condições)", 2]];
function renderFicha() {
  const F = S.trial.ficha || (S.trial.ficha = {});
  let h = "", pend = [];
  const flush = () => { if (pend.length) { h += `<div class="row2">${pend.join("")}</div>`; pend = []; } };
  FICHA.forEach(([k, l, w, ty]) => {
    const f = `<div class="field"><label for="fi_${k}">${esc(l)}</label><input type="${ty || "text"}" id="fi_${k}" data-k="${k}" value="${esc(F[k] || "")}"></div>`;
    if (w === 2) { flush(); h += f; } else { pend.push(f); if (pend.length === 2) flush(); }
  });
  flush(); $("fichaFields").innerHTML = h; renderClima();
}
$("fichaFields").addEventListener("input", e => { const k = e.target.dataset.k; if (!k) return; S.trial.ficha = S.trial.ficha || {}; S.trial.ficha[k] = e.target.value; save(); });
function renderClima() {
  const cl = (S.trial.ficha || {}).clima, v = $("climaView");
  $("climaDel").hidden = !cl;
  if (!cl || !(cl.dias || []).length) { v.innerHTML = ""; return; }
  const D = cl.dias, ch = D.reduce((a, x) => a + (+x.chuva || 0), 0), tx = D.filter(x => x.tmax != null), tn = D.filter(x => x.tmin != null);
  const br = d => d.split("-").reverse().join("/");
  const M = {}; D.forEach(x => { const m = M[x.d.slice(0, 7)] || (M[x.d.slice(0, 7)] = { c: 0, tx: [], tn: [] }); m.c += +x.chuva || 0; if (x.tmax != null) m.tx.push(x.tmax); if (x.tmin != null) m.tn.push(x.tmin); });
  const daily = D.length <= 62, pts = daily ? D.map(x => ({ l: br(x.d).slice(0, 5), c: +x.chuva || 0, tx: x.tmax, tn: x.tmin }))
    : Object.entries(M).sort().map(([m, o]) => ({ l: m.slice(5) + "/" + m.slice(2, 4), c: o.c, tx: o.tx.length ? o.tx.reduce((a, b) => a + b) / o.tx.length : null, tn: o.tn.length ? o.tn.reduce((a, b) => a + b) / o.tn.length : null }));
  const W = 420, H = 190, L = 34, R = 386, T = 10, B = 170, n = pts.length, bw = (R - L) / n, cm = Math.max(1, ...pts.map(p => p.c)) * 1.15;
  const ts = pts.flatMap(p => [p.tx, p.tn]).filter(x => x != null), lo = Math.min(...ts) - 2, hi = Math.max(...ts) + 2;
  const yc = c => B - c / cm * (B - T), yt = t => B - (t - lo) / (hi - lo) * (B - T), st = Math.max(1, Math.ceil(n / 8));
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Chuva e temperatura">`;
  [0, .5, 1].forEach(f => s += `<line class="gl" x1="${L}" x2="${R}" y1="${yc(cm * f)}" y2="${yc(cm * f)}"/><text class="ax" x="${L - 4}" y="${yc(cm * f) + 4}" text-anchor="end">${fmt(cm * f, 0)}</text>` + (ts.length ? `<text class="ax" x="${R + 4}" y="${yc(cm * f) + 4}">${fmt(lo + (hi - lo) * f, 0)}°</text>` : ""));
  pts.forEach((p, i) => { s += `<rect x="${L + i * bw + bw * .15}" y="${yc(p.c)}" width="${bw * .7}" height="${B - yc(p.c)}" fill="#5b9bd5"><title>${p.l}: ${fmt(p.c, 1)} mm</title></rect>`; if (i % st === 0) s += `<text class="ax" x="${L + (i + .5) * bw}" y="${B + 14}" text-anchor="middle">${p.l}</text>`; });
  if (ts.length) [["tx", "#dc2626"], ["tn", "#d97706"]].forEach(([k, c]) => s += `<polyline fill="none" stroke="${c}" stroke-width="1.8" points="${pts.map((p, i) => p[k] == null ? "" : `${L + (i + .5) * bw},${yt(p[k])}`).join(" ")}"/>`);
  s += `</svg><p class="resumo"><span style="color:#5b9bd5">■</span> chuva ${daily ? "diária" : "mensal"} (mm) · <span style="color:#dc2626">━</span> temp. máxima · <span style="color:#d97706">━</span> temp. mínima (°C)</p>`;
  const tm = tx.length && tn.length ? (tx.reduce((a, x) => a + x.tmax, 0) / tx.length + tn.reduce((a, x) => a + x.tmin, 0) / tn.length) / 2 : null;
  const G = S.trial.graus_dia, gv = G ? S.flights.filter(f => G.voos[String(f.id)] != null) : [];
  const gtxt = G && gv.length ? `<p class="resumo">Graus-dia acumulados desde ${br(G.inicio)} (Tb ${fmt(G.tb, 0)} °C): ${gv.map(f => `${esc(f.rotulo)} ${fmt(G.voos[String(f.id)], 0)} GD`).join(" · ")}. Usados como eixo de tempo nos gráficos de evolução, para comparar voos de safras diferentes.</p>` : "";
  v.innerHTML = `<p class="resumo">${esc(cl.fonte || "")} · ${br(D[0].d)} a ${br(D[D.length - 1].d)} · chuva ${fmt(ch, 0)} mm${tm != null ? ` · temperatura média ${fmt(tm, 1)} °C` : ""}</p>${s}${gtxt}`;
}
async function climaReq(body) {
  await flushSave();
  try { const t = await API.post(`/api/ensaios/${S.trial.id}/clima`, body); S.trial.ficha = t.ficha; S.trial.graus_dia = t.graus_dia; renderClima(); toast("Clima atualizado"); return true; }
  catch (e) { toast(e.message); return false; }
}
$("climaBuscar").onclick = async () => { $("climaBuscar").disabled = true; $("climaBuscar").textContent = "Buscando…"; await climaReq({ modo: "buscar" }); $("climaBuscar").disabled = false; $("climaBuscar").textContent = "Buscar pelas coordenadas"; };
$("climaColarBtn").onclick = () => { $("climaColarBox").hidden = !$("climaColarBox").hidden; if (!$("climaColarBox").hidden) $("climaTxt").focus(); };
$("climaColarOk").onclick = async () => { if (await climaReq({ modo: "colar", texto: $("climaTxt").value })) { $("climaColarBox").hidden = true; $("climaTxt").value = ""; } };
$("climaDel").onclick = async () => { try { const t = await API.del(`/api/ensaios/${S.trial.id}/clima`); S.trial.ficha = t.ficha; S.trial.graus_dia = t.graus_dia; renderClima(); } catch (e) { toast(e.message); } };
for (const [k, f] of Object.entries(TF)) $(k).addEventListener("input", e => { S.trial[f] = e.target.value; markDone(); save(); });
function renderTrts() {
  $("trtBody").innerHTML = S.trial.tratamentos.map((t, i) => `<tr>
   <td style="width:46px"><input type="text" data-i="${i}" data-f="code" value="${esc(t.code)}" aria-label="Número"></td>
   <td style="width:64px"><input type="text" data-i="${i}" data-f="sigla" value="${esc(t.sigla)}" aria-label="Sigla"></td>
   <td><input type="text" data-i="${i}" data-f="nome" value="${esc(t.nome)}" aria-label="Produto e dose"></td>
   <td style="text-align:center"><input type="radio" name="ctrl" data-i="${i}" ${t.ctrl ? "checked" : ""} aria-label="Controle"></td>
   <td><button class="x" data-del="${i}" aria-label="Remover">×</button></td></tr>`).join("");
}
$("trtBody").addEventListener("input", e => {
  const i = +e.target.dataset.i;
  if (e.target.type === "radio") S.trial.tratamentos.forEach((t, j) => t.ctrl = j === i); else S.trial.tratamentos[i][e.target.dataset.f] = e.target.value;
  croqStatus(); draw(); save();
});
$("trtBody").addEventListener("click", e => { if (e.target.dataset.del != null) { S.trial.tratamentos.splice(+e.target.dataset.del, 1); renderTrts(); croqStatus(); save(); } });
$("addTrt").onclick = () => { const T = S.trial.tratamentos; T.push({ code: String(T.length + 1), sigla: "", nome: "", ctrl: T.length === 0 }); renderTrts(); save(); };
$("delTrial").onclick = () => $("delConfirm").hidden = false;
$("delNo").onclick = () => $("delConfirm").hidden = true;
$("delYes").onclick = async () => { try { await API.del("/api/ensaios/" + S.trial.id); S.trial = null; $("delConfirm").hidden = true; toast("Ensaio excluído"); openList(); } catch (e) { toast(e.message); } };

/* ---------------------------------------------------------------- voos */
const drop = $("drop");
drop.onclick = () => $("fileIn").click();
drop.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("fileIn").click(); } };
drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
drop.ondragleave = () => drop.classList.remove("over");
drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); };
$("fileIn").onchange = e => { if (e.target.files[0]) upload(e.target.files[0]); e.target.value = ""; };
// data no nome do arquivo: 2026-08-29, 20260829 ou 29-08-2026 (só aceita datas válidas)
function guessDate(n) {
  const ok = (y, m, d) => { y = +y; m = +m; d = +d; if (y < 1990 || y > 2100 || m < 1 || m > 12 || d < 1 || d > 31) return ""; const dt = new Date(y, m - 1, d); return dt.getMonth() === m - 1 ? `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}` : ""; };
  for (const m of n.matchAll(/(?<!\d)(\d{4})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)/g)) { const r = ok(m[1], m[2], m[3]); if (r) return r; }
  for (const m of n.matchAll(/(?<!\d)(\d{2})[-_.](\d{2})[-_.](\d{4})(?!\d)/g)) { const r = ok(m[3], m[2], m[1]); if (r) return r; }
  return "";
}
async function upload(file) {
  try { await API.get("/api/espaco?tamanho=" + file.size); } catch (er) { $("upProg").hidden = false; $("upBar").style.width = "0"; $("upTxt").textContent = er.message; return; }
  const fd = new FormData(); fd.append("arquivo", file);
  const date = $("upDate").value || guessDate(file.name);
  fd.append("data_voo", date);
  fd.append("rotulo", $("upLabel").value || (date ? date.split("-").reverse().join("/") : file.name));
  const xhr = new XMLHttpRequest(); xhr.open("POST", `/api/ensaios/${S.trial.id}/voos`); xhr.setRequestHeader("Authorization", "Bearer " + API.token);
  $("upProg").hidden = false; $("upTxt").textContent = `Enviando ${file.name}…`; $("upBar").style.width = "0";
  xhr.upload.onprogress = e => { if (e.lengthComputable) { const p = e.loaded / e.total * 100; $("upBar").style.width = p + "%"; $("upTxt").textContent = `Enviando ${file.name}: ${fmt(p, 0)}% de ${fmt(e.total / 1048576, 0)} MB`; } };
  xhr.onload = async () => {
    if (xhr.status >= 200 && xhr.status < 300) { $("upTxt").textContent = "Arquivo recebido. O servidor está preparando a imagem…"; $("upLabel").value = ""; $("upDate").value = ""; await refreshTrial(); renderFlights(); pollIfBusy().then(() => { $("upProg").hidden = true; }); }
    else { let m = xhr.statusText; try { m = JSON.parse(xhr.responseText).detail; } catch (_) { } $("upTxt").textContent = "Falhou: " + m; }
  };
  xhr.onerror = () => { $("upTxt").textContent = "A conexão caiu durante o envio. Tente de novo."; };
  xhr.send(fd);
}
const STATUS = { fotos: ["Fotos incompletas", "err"], montando: ["Montando", "run"], recebido: ["Recebido", ""], preparando: ["Preparando", "run"], pronto: ["Pronto", "ok"], calculando: ["Calculando", "run"], processado: ["Processado", "ok"], erro: ["Erro", "err"] };
// qualidade do voo: resolução, cobertura do croqui, nitidez, sombra de nuvem e estouro
function qualBox(q) {
  const el = document.createElement("div"); el.className = "qual " + (q.nivel || "ok");
  const tag = { ok: "Qualidade boa", atencao: "Qualidade: atenção", ruim: "Qualidade: problema" }[q.nivel] || "Qualidade";
  const nums = [q.cobertura_pct != null ? `cobre ${fmt(q.cobertura_pct, 0)}% do croqui` : "", q.nitidez != null ? `nitidez ${q.nitidez}/100` : "",
    q.sombra_pct != null ? `sombra ${fmt(q.sombra_pct, 0)}%` : ""].filter(Boolean).join(" · ");
  el.innerHTML = `<b>${tag}</b>${nums ? ` <span class="mut">${nums}</span>` : ""}${(q.avisos || []).length ? `<ul>${q.avisos.map(a => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}`;
  return el;
}
function renderFlights() {
  const L = $("imgList"); L.innerHTML = "";
  if (!S.flights.length) { L.innerHTML = '<p class="hint">Nenhum voo ainda.</p>'; return; }
  S.flights.forEach(f => {
    const d = document.createElement("div"); d.className = "imgcard";
    const th = document.createElement("canvas"); th.width = 128; th.height = 96;
    const b = S.bmp[f.id]; if (b) { const x = th.getContext("2d"); const k = Math.max(128 / b.width, 96 / b.height); x.drawImage(b, (128 - b.width * k) / 2, (96 - b.height * k) / 2, b.width * k, b.height * k); }
    d.appendChild(th);
    let st = STATUS[f.status] || [f.status, ""];
    if (f.status === "montando") st = [f.odm_progresso == null ? "Na fila do OpenDroneMap" : f.odm_progresso < 0 ? `Enviando fotos ${fmt(-f.odm_progresso, 0)}%` : `Montando ${fmt(f.odm_progresso, 0)}%`, "run"];
    const m = document.createElement("div");
    m.innerHTML = `<input type="text" value="${esc(f.rotulo)}" aria-label="Rótulo do voo"><div class="meta">${esc(f.arquivo)} · ${fmt(f.tamanho / 1048576, 1)} MB<br>
      ${f.largura ? `${f.largura}×${f.altura} px · ` : ""}${f.gsd_m ? fmt(f.gsd_m * 100, 1) + " cm/px" : f.status === "pronto" || f.status === "processado" ? "sem georref." : ""} <span class="badge ${st[1]}">${st[0]}</span></div>`;
    m.querySelector("input").onchange = async e => { f.rotulo = e.target.value; await API.put("/api/voos/" + f.id, { rotulo: f.rotulo }); renderDateRadios(); };
    // modelo de altura (DSM) e bandas da câmera
    const ex = document.createElement("div"); ex.className = "meta extra";
    const ref = f.dsm_arquivo && +(S.trial.ajustes || {}).dtm_voo === f.id, ai = f.altura_info || {};
    const base = ref ? "este é o voo de solo: o terreno para a altura dos outros voos" : ai.tipo === "dtm" ? `altura = DSM − voo de solo${ai.desnivel_m != null && Math.abs(ai.desnivel_m) >= .05 ? ` (diferença de ${fmt(ai.desnivel_m, 2)} m entre os voos corrigida)` : ""}` :
      ai.tipo === "estimado" ? `altura = DSM − solo estimado nos carreadores e entrelinhas${ai.frac_solo != null && ai.frac_solo < .08 ? " · <b>pouco solo visível: a altura pode sair baixa; use um voo de solo</b>" : ""}` : ai.tipo === "parcela" ? "altura = p95 − p5 dentro da parcela" : "";
    ex.innerHTML = (f.dsm_arquivo ? `Altura: <b>${esc(f.dsm_arquivo)}</b> <button class="lnk" data-a="rmdsm">remover</button> · <button class="lnk" data-a="solo" title="Voo feito com o solo exposto (logo após o plantio ou o corte). O DSM dele vira o terreno, e a altura dos outros voos passa a ser DSM − terreno.">${ref ? "✓ voo de solo (referência)" : "usar como voo de solo"}</button>${base ? `<br><small>${base}</small>` : ""}<br>` : `<button class="lnk" data-a="dsm">+ Altura (DSM)</button>`) +
      (f.status === "pronto" || f.status === "processado" ? ` · <button class="lnk" data-a="baixar">baixar ortomosaico</button>${f.dsm_arquivo ? ` · <button class="lnk" data-a="baixardsm">baixar DSM</button>` : ""}` : "") +
      ` · <button class="lnk" data-a="bnd">Bandas${f.bandas && (f.bandas.nir || f.bandas.re) ? " (multiespectral)" : ""}</button>` +
      `<div class="bnd" hidden>${["r", "g", "b", "re", "nir"].map(k => `<label>${{ r: "R", g: "G", b: "B", re: "RedEdge", nir: "NIR" }[k]}<input type="number" min="0" max="20" data-b="${k}" value="${(f.bandas || {})[k] ?? { r: 1, g: 2, b: 3, re: 0, nir: 0 }[k]}"></label>`).join("")}
        <small>Nº da banda no arquivo (0 = não tem). Câmera RGB: 1, 2, 3, 0, 0.</small><button class="btn" data-a="bndok">Aplicar</button></div>`;
    ex.onclick = async e => {
      const a = e.target.dataset.a; if (!a) return;
      if (a === "bnd") { ex.querySelector(".bnd").hidden = !ex.querySelector(".bnd").hidden; return; }
      if (a === "baixar" || a === "baixardsm") { try { const r = await API.post(`/api/voos/${f.id}/baixar?tipo=${a === "baixardsm" ? "dsm" : "orto"}`); location.href = r.url; } catch (er) { toast(er.message); } return; }
      if (!ENVIO) { toast("Faça isso pelo computador do servidor."); return; }
      try {
        if (a === "dsm") { const inp = document.createElement("input"); inp.type = "file"; inp.accept = ".tif,.tiff"; inp.onchange = async () => { if (!inp.files[0]) return; const fd = new FormData(); fd.append("arquivo", inp.files[0]); toast("Enviando o DSM…"); try { await API.get("/api/espaco?tamanho=" + inp.files[0].size); await API.upload("/api/voos/" + f.id + "/dsm", fd); toast("DSM recebido. Com o croqui pronto, a altura das plantas é calculada sozinha em instantes."); await refreshTrial(); renderFlights(); } catch (er) { toast(er.message); } }; inp.click(); }
        if (a === "rmdsm") { await API.del("/api/voos/" + f.id + "/dsm"); await refreshTrial(); renderFlights(); }
        if (a === "solo") {
          S.trial.ajustes.dtm_voo = ref ? null : f.id; dirty = true; await flushSave();
          if (S.flights.some(x => x.tem_resultados && x.dsm_arquivo)) { await API.post(`/api/ensaios/${S.trial.id}/processar`); toast(ref ? "Voo de solo removido. Recalculando a altura com o solo estimado…" : "Voo de solo marcado. Recalculando a altura dos outros voos (DSM − terreno)…"); }
          await refreshTrial(); renderFlights(); pollIfBusy();
        }
        if (a === "bndok") { const bandas = {}; ex.querySelectorAll("[data-b]").forEach(i => bandas[i.dataset.b] = +i.value || 0); await API.put("/api/voos/" + f.id, { bandas }); toast("Bandas salvas. A imagem será preparada de novo."); await refreshTrial(); renderFlights(); pollIfBusy(); }
      } catch (er) { toast(er.message); }
    };
    m.appendChild(ex);
    d.appendChild(m);
    const del = document.createElement("button"); del.className = "x"; del.textContent = "×"; del.setAttribute("aria-label", "Excluir voo");
    del.onclick = async () => { if (del.dataset.sure !== "1") { del.dataset.sure = "1"; del.textContent = "Excluir?"; setTimeout(() => { del.dataset.sure = ""; del.textContent = "×"; }, 3000); return; }
      await API.del("/api/voos/" + f.id); delete S.bmp[f.id]; if (S.cur === f.id) S.cur = null; await refreshTrial(); renderFlights(); renderDateRadios(); fitView(); };
    d.appendChild(del);
    if (f.erro) { const e = document.createElement("p"); e.className = "err"; e.textContent = f.erro; d.appendChild(e); }
    if (f.pode_montar && ENVIO) {
      const v = document.createElement("div"); v.className = "status"; v.innerHTML = `As ${f.odm_fotos} fotos continuam no servidor: não precisa enviar de novo. <div class="btns" style="margin-top:6px"><button class="btn primary">Montar de novo</button></div>`;
      v.querySelector("button").onclick = async e => { e.target.disabled = true; try { await API.post(`/api/voos/${f.id}/montar`); toast("Montagem iniciada."); await refreshTrial(); renderFlights(); pollIfBusy(); } catch (er) { e.target.disabled = false; toast(er.message); } };
      m.appendChild(v);
    }
    if (f.status === "processado" && croqMudou(f)) {
      const v = document.createElement("div"); v.className = "status warn"; v.innerHTML = 'O croqui mudou depois do cálculo: os índices deste voo ainda são das parcelas antigas. <div class="btns" style="margin-top:6px"><button class="btn primary">Recalcular este voo</button></div>';
      v.querySelector("button").onclick = async () => { try { await flushSave(); await API.post(`/api/ensaios/${S.trial.id}/processar?voo=${f.id}`); toast("Recalculando este voo…"); await refreshTrial(); renderFlights(); pollIfBusy(); } catch (e) { toast(e.message); } };
      m.appendChild(v);
    }
    const q = f.qualidade; if (q && ["pronto", "processado", "calculando"].includes(f.status)) m.appendChild(qualBox(q));
    L.appendChild(d);
  });
}

/* ---------------------------------------------------------------- montagem pelas fotos (OpenDroneMap) */
$("odmDir").onclick = () => $("odmDirIn").click();
$("odmFiles").onclick = () => $("odmFilesIn").click();
["odmDirIn", "odmFilesIn"].forEach(id => $(id).onchange = e => { const fs = [...e.target.files]; e.target.value = ""; if (window.conferirFotos) window.conferirFotos(fs); else sendPhotos(fs); });
async function sendPhotos(all, dataFotos) {
  const fotos = all.filter(f => /\.(jpe?g|tiff?|png|dng)$/i.test(f.name));
  if (fotos.length < 5) { toast(fotos.length ? "São necessárias pelo menos 5 fotos." : "Nenhuma foto encontrada nessa pasta."); return; }
  const txt = $("odmTxt"), bar = $("odmBar"); $("odmProg").hidden = false; $("odmDir").disabled = $("odmFiles").disabled = true;
  const total = fotos.reduce((a, f) => a + f.size, 0); let sent = 0, criado = false;
  bar.style.width = "0"; txt.textContent = "Conferindo o espaço no servidor…";
  try {
    const date = $("upDate").value || dataFotos || guessDate(fotos[0].name);
    const f = await API.post(`/api/ensaios/${S.trial.id}/fotos`, { rotulo: $("upLabel").value || (date ? date.split("-").reverse().join("/") : "Fotos do drone"), data_voo: date || "", qualidade: $("odmQual").value, tamanho: total }); criado = true;
    for (let i = 0; i < fotos.length; i += 8) {
      const fd = new FormData(); fotos.slice(i, i + 8).forEach(x => fd.append("fotos", x, x.name));
      for (let tent = 0; ; tent++) { try { await API.upload(`/api/voos/${f.id}/fotos`, fd); break; } catch (er) { if (tent >= 2) throw er; await sleep(2000); } }
      sent += fotos.slice(i, i + 8).reduce((a, x) => a + x.size, 0);
      bar.style.width = (sent / total * 100) + "%"; txt.textContent = `Enviando fotos: ${Math.min(i + 8, fotos.length)} de ${fotos.length} (${fmt(sent / 1048576, 0)} de ${fmt(total / 1048576, 0)} MB)`;
    }
    await API.post(`/api/voos/${f.id}/montar`);
    txt.textContent = `${fotos.length} fotos recebidas. A montagem começou. Pode fechar esta tela: o andamento aparece no cartão do voo.`;
    $("upLabel").value = ""; $("upDate").value = "";
    await refreshTrial(); renderFlights(); pollIfBusy();
  } catch (er) { const msg = er.message.replace(/\.$/, ""); txt.textContent = criado ? "O envio parou: " + msg + ". O voo ficou como “Fotos incompletas”; exclua e envie de novo." : msg + "."; await refreshTrial(); renderFlights(); }
  finally { $("odmDir").disabled = $("odmFiles").disabled = false; }
}

/* ---------------------------------------------------------------- coordenadas */
// "mundo": lon/lat (imagens georreferenciadas) ou fração da imagem (0–1)
function kindFor(f) { return f && f.limites ? "lonlat" : "frac"; }
function toPix(f, p) {
  if (C().kind === "lonlat") { if (!f.limites) return [NaN, NaN]; const [w, s, e, n] = f.limites; return [(p[0] - w) / (e - w) * f.previa_w, (n - p[1]) / (n - s) * f.previa_h]; }
  return [p[0] * f.previa_w, p[1] * f.previa_h];
}
function toWorld(f, q) {
  if (C().kind === "lonlat") { const [w, s, e, n] = f.limites; return [w + q[0] / f.previa_w * (e - w), n - q[1] / f.previa_h * (n - s)]; }
  return [q[0] / f.previa_w, q[1] / f.previa_h];
}

/* ---------------------------------------------------------------- croqui */
function fitCorners() {
  const f = curFlight(); if (!f) { toast("Envie um voo primeiro"); return; }
  C().kind = kindFor(f);
  const a = [f.previa_w * .2, f.previa_h * .25], b = [f.previa_w * .8, f.previa_h * .75];
  const novos = [[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]].map(p => toWorld(f, p));
  if (croqDaData(f)) C().por_voo = { ...(C().por_voo || {}), [f.id]: novos }; else C().corners = novos;
  draw(); croqStatus(); renderCroqData(); save();
}
$("fitCorners").onclick = fitCorners;
const CQ = { cRows: "rows", cCols: "cols", cMargin: "margin", gX: "gx", gY: "gy" };
function fillCroq() { for (const [k, f] of Object.entries(CQ)) $(k).value = C()[f]; $("cRet").checked = C().retangular !== false; const pm = C().parcela_m || []; $("pLarg").value = pm[0] || ""; $("pComp").value = pm[1] || ""; renderCroqTbl();
  // parcelas com código próprio (1A, 3B…) aparecem no mapa desde a abertura; só com a sigla (T1), o código seria repetido
  const pp = parsedPlots(); $("lyPlotId").checked = pp.valid && !pp.rep && pp.plots.some(p => /\d[-_ ]?[A-Za-z]$/.test(p.id)); }
for (const [k, f] of Object.entries(CQ)) $(k).addEventListener("input", e => {
  if (e.target.value === "") return; const v = Math.max(+e.target.min || 0, Math.min(+e.target.max || 99, parseInt(e.target.value) || 0));
  C()[f] = v; if (f === "rows" || f === "cols") renderCroqTbl(); croqStatus(); draw(); save();
});
function cell(r, c) { return (C().cells[r] || [])[c] || ""; }
function renderCroqTbl() {
  const { rows, cols } = C(); let h = "<tr><th></th>" + Array.from({ length: cols }, (_, c) => `<th>${c + 1}</th>`).join("") + "</tr>";
  for (let r = 0; r < rows; r++) { h += `<tr><th>${r + 1}</th>`; for (let c = 0; c < cols; c++) h += `<td><input type="text" data-r="${r}" data-c="${c}" value="${esc(cell(r, c))}" aria-label="Linha ${r + 1}, coluna ${c + 1}"></td>`; h += "</tr>"; }
  $("croqTbl").innerHTML = h; croqStatus();
}
$("croqTbl").addEventListener("input", e => { const r = +e.target.dataset.r, c = +e.target.dataset.c; (C().cells[r] || (C().cells[r] = []))[c] = e.target.value.trim(); croqStatus(); draw(); save(); });
$("croqTbl").addEventListener("paste", e => { const t = e.clipboardData.getData("text"); if (!/[\t\n]/.test(t)) return; e.preventDefault(); applyPaste(t, +e.target.dataset.r || 0, +e.target.dataset.c || 0); });
function applyPaste(t, r0 = 0, c0 = 0) {
  const rows = t.replace(/\r/g, "").split("\n").filter(l => l.trim()).map(l => l.split(/\t|;|\s+/).map(s => s.trim()).filter(Boolean));
  if (!rows.length) return;
  if (r0 === 0 && c0 === 0) { C().rows = rows.length; C().cols = Math.max(...rows.map(r => r.length)); $("cRows").value = C().rows; $("cCols").value = C().cols; C().cells = []; }
  rows.forEach((row, i) => row.forEach((v, j) => { (C().cells[r0 + i] || (C().cells[r0 + i] = []))[c0 + j] = v; }));
  renderCroqTbl(); draw(); save();
}
$("pasteBtn").onclick = () => { $("pasteBox").hidden = !$("pasteBox").hidden; };
$("pasteApply").onclick = () => { applyPaste($("pasteTxt").value); $("pasteBox").hidden = true; };
$("geojsonBtn").onclick = async () => { await flushSave(); if (C().kind !== "lonlat") { toast("O GeoJSON precisa de um voo georreferenciado"); return; } download(`/api/ensaios/${S.trial.id}/parcelas.geojson`, `ensaio-${S.trial.id}-parcelas.geojson`); };
$("randDBC").onclick = () => {
  const T = S.trial.tratamentos, n = T.length, { rows, cols } = C(); if (!n) { toast("Cadastre os tratamentos primeiro"); return; }
  const nb = Math.floor(rows * cols / n); if (nb < 1) { toast("O croqui tem menos parcelas que tratamentos"); return; }
  const seq = []; for (let b = 0; b < nb; b++) { const p = T.map(t => t.code); for (let i = p.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1));[p[i], p[j]] = [p[j], p[i]]; } p.forEach(code => seq.push(code + String.fromCharCode(65 + b))); }
  C().cells = []; let k = 0; for (let r = 0; r < rows; r++) { C().cells[r] = []; for (let c = 0; c < cols; c++) C().cells[r][c] = seq[k++] || ""; }
  renderCroqTbl(); draw(); save(); toast(`Sorteio feito: ${n} tratamentos × ${nb} blocos`);
};
function parseCell(v, r) {
  const T = S.trial.tratamentos, by = c => T.find(t => String(t.code).toLowerCase() === c.toLowerCase() || (t.sigla && t.sigla.toLowerCase() === c.toLowerCase()));
  const m = v.match(/^(.+?)[-_ ]?([A-Za-z])$/); if (m && by(m[1])) return { trt: by(m[1]), bloco: m[2].toUpperCase() };
  if (by(v)) return { trt: by(v), bloco: String.fromCharCode(65 + r) }; return { trt: null, bloco: null };
}
function parsedPlots() {
  const out = []; let bad = 0; const { rows, cols } = C(), seen = {};
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) { const v = cell(r, c); if (v) seen[v] = (seen[v] || 0) + 1; }
  // o mesmo código em várias células (ex.: só a sigla T1): cada parcela ganha um código pela posição (igual ao servidor)
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) { const v = cell(r, c); if (!v) continue; const p = parseCell(v, r); if (!p.trt) bad++; out.push({ id: seen[v] > 1 ? `${v}-L${r + 1}C${c + 1}` : v, r, c, trt: p.trt, bloco: p.bloco }); }
  const rep = Object.values(seen).some(n => n > 1);
  return { plots: out, bad, rep, valid: out.length > 0 && bad === 0 };
}
function croqStatus() {
  const p = parsedPlots(), el = $("croqStatus"), blocks = new Set(p.plots.filter(x => x.bloco).map(x => x.bloco));
  el.classList.toggle("warn", p.bad > 0 || !p.plots.length || p.rep);
  el.textContent = !p.plots.length ? "Preencha a identificação das parcelas." : p.bad ? `${p.bad} parcela(s) com tratamento não encontrado no cadastro.` : `${p.plots.length} parcelas · ${new Set(p.plots.map(x => x.trt.code)).size} tratamentos · ${blocks.size} blocos.` + (p.rep ? " Há códigos repetidos: cada parcela foi identificada pela posição (linha e coluna). Para a análise em blocos (DBC), escreva o nº do tratamento + a letra do bloco (ex.: 1A, 2A, 1B)." : "");
  const f0 = curFlight(), ar = f0 && areasParcelas(f0), fm = (v, d = 1) => v.toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
  if (ar && p.plots.length) {
    const dif = ar.max > 0 ? (ar.max - ar.min) / ar.max : 0;
    el.innerHTML = esc(el.textContent) + `<br>Parcela no croqui: ${fm(ar.cw)} × ${fm(ar.ch)} m (${fm(ar.cw * ar.ch, 0)} m²)` + (C().margin > 0 ? `; área útil sem a bordadura: ${fm(ar.lw)} × ${fm(ar.lh)} m (${fm(ar.lw * ar.lh, 0)} m²).` : ".")
      + (dif > 0.02 ? ` <b>As parcelas estão com tamanhos diferentes (de ${fm(ar.min, 0)} a ${fm(ar.max, 0)} m²)</b> porque o croqui não está retangular. <div class="btns" style="margin-top:6px"><button class="btn" id="cIgualar">Igualar as parcelas</button></div>` : "");
    if (dif > 0.02) el.classList.add("warn");
    if ($("cIgualar")) $("cIgualar").onclick = igualarParcelas;
  }
  markDone();
}
function bil(q, u, v) { return [(1 - u) * (1 - v) * q[0][0] + u * (1 - v) * q[1][0] + u * v * q[2][0] + (1 - u) * v * q[3][0], (1 - u) * (1 - v) * q[0][1] + u * (1 - v) * q[1][1] + u * v * q[2][1] + (1 - u) * v * q[3][1]]; }
function plotQuad(cp, r, c, u0 = 0, u1 = 1, v0 = 0, v1 = 1) {
  const { rows, cols, margin } = C(), m = margin / 100 / 2;
  const a0 = (c + m) / cols, a1 = (c + 1 - m) / cols, b0 = (r + m) / rows, b1 = (r + 1 - m) / rows, U = t => a0 + (a1 - a0) * t, V = t => b0 + (b1 - b0) * t;
  return [bil(cp, U(u0), V(v0)), bil(cp, U(u1), V(v0)), bil(cp, U(u1), V(v1)), bil(cp, U(u0), V(v1))];
}
// croqui próprio de uma data (C().por_voo[id]); data sem ajuste usa o croqui padrão, igual para todas
function cornersOf(f) { const pv = f && (C().por_voo || {})[f.id]; return pv && pv.length === 4 ? pv : C().corners; }
function cornersPix(f) { const cs = cornersOf(f); return cs ? cs.map(p => toPix(f, p)) : null; }
// a data aberta edita o seu próprio croqui (não é a de referência, imagem georreferenciada e há mais de uma data)
// data que já tem croqui próprio edita sempre o dela, mesmo sendo a referência: é o que aparece no mapa
const croqProprio = f => ((C().por_voo || {})[f.id] || []).length === 4;
function croqDaData(f) { return !!(f && C().kind === "lonlat" && f.limites && C().corners && (croqProprio(f) || (alGeo().length >= 2 && f.id !== alRefId()))); }
function cornersEditaveis(f) {
  if (!croqDaData(f)) return C().corners;
  const pv = C().por_voo = C().por_voo || {};
  if (!pv[f.id]) pv[f.id] = C().corners.map(p => [p[0], p[1]]);
  return pv[f.id];
}
function renderCroqData() {
  const el = $("croqData"), f = curFlight(); if (!el) return;
  if (!f || !C().corners || C().kind !== "lonlat" || (alGeo().length < 2 && !croqProprio(f))) { el.hidden = true; return; }
  el.hidden = false;
  const proprio = croqProprio(f);
  el.innerHTML = f.id === alRefId() && !proprio
    ? `<b>${esc(vooLabel(f))}</b> é a data de referência: os cantos que você arrastar aqui valem para todas as datas sem croqui próprio.`
    : proprio ? `<b>${esc(vooLabel(f))}</b> tem croqui próprio (só esta data). Depois de ajustar, clique em Recalcular esta data.
        <div class="btns" style="margin-top:6px"><button class="btn primary" id="cdCalc">Recalcular esta data</button><button class="btn" id="cdVira">Usar este como padrão</button><button class="btn" id="cdPadrao">Voltar ao croqui padrão</button></div>`
    : `<b>${esc(vooLabel(f))}</b> usa o croqui padrão. Arraste os cantos ou o croqui pelo meio para ajustar só esta data.`;
  if ($("cdPadrao")) $("cdPadrao").onclick = () => { delete C().por_voo[f.id]; save(); renderCroqData(); draw(); toast("Esta data voltou ao croqui padrão. Recalcule para atualizar os índices."); };
  if ($("cdVira")) $("cdVira").onclick = () => {
    C().corners = C().por_voo[f.id].map(p => [p[0], p[1]]); delete C().por_voo[f.id];
    const n = Object.keys(C().por_voo).length; save(); croqStatus(); renderCroqData(); draw();
    toast("Este passou a ser o croqui padrão." + (n ? " As datas com croqui próprio continuam com o delas." : ""));
  };
  if ($("cdCalc")) $("cdCalc").onclick = async () => {
    try { await flushSave(); await API.post(`/api/ensaios/${S.trial.id}/processar?voo=${f.id}`); toast("Recalculando esta data…"); await refreshTrial(); pollIfBusy(); }
    catch (e) { toast(e.message); }
  };
}

/* índices calculados com parcelas que não são mais as do croqui (ex.: croqui trocado pelo do Caderno) */
function croqMudou(f) {
  const r = Object.keys(f.resultados || {}); if (!f.tem_resultados || !r.length) return false;
  const p = parsedPlots(); if (!p.valid) return false;
  const ids = new Set(p.plots.map(x => x.id)); return r.some(id => !ids.has(id));
}
$("cGirar").onclick = () => {
  const f = curFlight(); if (!f || !C().corners) { toast("Marque os 4 cantos do croqui primeiro"); return; }
  const cs = cornersEditaveis(f), g = [cs[3], cs[0], cs[1], cs[2]].map(p => [p[0], p[1]]); g.forEach((q, k) => { cs[k] = q; });
  save(); croqStatus(); renderCroqData(); draw(); toast("Parcelas giradas 90° na mesma área. Depois recalcule os índices.");
};

/* ---------------------------------------------------------------- parcelas do mesmo tamanho */
// croqui retangular = todas as parcelas com a mesma área. As contas são feitas em metros (lon/lat) ou em pixels (sem georreferência).
const retOn = () => C().retangular !== false;
function metr(f, cs) {
  if (C().kind === "lonlat") {
    const lon0 = cs[0][0], lat0 = cs[0][1], kx = 111320 * Math.cos(lat0 * Math.PI / 180), ky = 110540;
    return { pts: cs.map(p => [(p[0] - lon0) * kx, (p[1] - lat0) * ky]), back: q => [lon0 + q[0] / kx, lat0 + q[1] / ky] };
  }
  const W = f ? f.previa_w : 1, H = f ? f.previa_h : 1;
  return { pts: cs.map(p => [p[0] * W, p[1] * H]), back: q => [q[0] / W, q[1] / H] };
}
const vsub = (a, b) => [a[0] - b[0], a[1] - b[1]], vadd = (a, b) => [a[0] + b[0], a[1] + b[1]], vmul = (a, k) => [a[0] * k, a[1] * k];
const vdot = (a, b) => a[0] * b[0] + a[1] * b[1], vnorm = a => { const n = Math.hypot(a[0], a[1]) || 1; return [a[0] / n, a[1] / n]; };
// eixos do croqui: u ao longo da borda de cima (canto 1 → 2), v da borda de cima para a de baixo
function eixos(P) {
  const u = vnorm(vadd(vsub(P[1], P[0]), vsub(P[2], P[3])));
  let v = [-u[1], u[0]]; if (vdot(vadd(vsub(P[3], P[0]), vsub(P[2], P[1])), v) < 0) v = vmul(v, -1);
  return { u, v };
}
// arrastar o canto i mantendo o retângulo: o canto oposto fica parado e o croqui não gira
function cantoRetangular(f, cs, i, w) {
  const T = metr(f, [...cs, w]), P = T.pts.slice(0, 4), { u, v } = eixos(P), j = (i + 2) % 4, d = vsub(T.pts[4], P[j]);
  const a = vdot(d, u), b = vdot(d, v); if (Math.abs(a) < 1e-9 || Math.abs(b) < 1e-9) return null;
  const out = []; out[j] = P[j]; out[i] = vadd(P[j], vadd(vmul(u, a), vmul(v, b)));
  const k = (i + 1) % 4, l = (i + 3) % 4, Au = vadd(P[j], vmul(u, a)), Bv = vadd(P[j], vmul(v, b));
  if (i % 2 === 0) { out[k] = Bv; out[l] = Au; } else { out[k] = Au; out[l] = Bv; }
  return out.map(T.back);
}
// o retângulo que melhor cabe nos 4 cantos atuais (mesmo centro, giro, largura e altura médias)
function esquadrar(f, cs) {
  const T = metr(f, cs), P = T.pts, { u, v } = eixos(P), c = vmul(P.reduce(vadd, [0, 0]), .25);
  const w = (Math.abs(vdot(vsub(P[1], P[0]), u)) + Math.abs(vdot(vsub(P[2], P[3]), u))) / 4;
  const h = (Math.abs(vdot(vsub(P[3], P[0]), v)) + Math.abs(vdot(vsub(P[2], P[1]), v))) / 4;
  return [[-w, -h], [w, -h], [w, h], [-w, h]].map(([x, y]) => T.back(vadd(c, vadd(vmul(u, x), vmul(v, y)))));
}
function girar(f, cs, ang) {
  const T = metr(f, cs), P = T.pts, c = vmul(P.reduce(vadd, [0, 0]), .25), co = Math.cos(ang), si = Math.sin(ang);
  return P.map(p => { const d = vsub(p, c); return T.back(vadd(c, [d[0] * co - d[1] * si, d[0] * si + d[1] * co])); });
}
// tamanho das parcelas (sem a bordadura) no croqui desta data, em metros
function areasParcelas(f) {
  const cs = cornersOf(f); if (!cs || C().kind !== "lonlat") return null;
  const T = metr(f, cs), { rows, cols } = C(), A = [], area = q => Math.abs(q.reduce((s, p, i) => { const n = q[(i + 1) % 4]; return s + p[0] * n[1] - n[0] * p[1]; }, 0)) / 2;
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) A.push(area(plotQuad(T.pts, r, c)));
  const q = plotQuad(T.pts, 0, 0), lw = Math.hypot(...vsub(q[1], q[0])), lh = Math.hypot(...vsub(q[3], q[0])), P = T.pts;
  const cw = (Math.hypot(...vsub(P[1], P[0])) + Math.hypot(...vsub(P[2], P[3]))) / 2 / cols, ch = (Math.hypot(...vsub(P[3], P[0])) + Math.hypot(...vsub(P[2], P[1]))) / 2 / rows;
  return { min: Math.min(...A), max: Math.max(...A), lw, lh, cw, ch };
}
// alça de girar: acima do meio da borda de cima (na tela)
function alcaGiro(f) {
  const cp = cornersPix(f); if (!cp) return null; const s = cp.map(scr), c = vmul(s.reduce(vadd, [0, 0]), .25), m = vmul(vadd(s[0], s[1]), .5);
  return { m, h: vadd(m, vmul(vnorm(vsub(m, c)), 32)), c };
}
function igualarParcelas() {
  const f = curFlight(); if (!f || !C().corners) return;
  C().corners = esquadrar(f, C().corners);
  for (const k of Object.keys(C().por_voo || {})) C().por_voo[k] = esquadrar(f, C().por_voo[k]);
  C().retangular = true; $("cRet").checked = true; croqStatus(); renderCroqData(); draw(); save();
  toast("Croqui retangular: todas as parcelas com o mesmo tamanho. Recalcule os índices.");
}
// tamanho digitado da parcela (largura = ao longo das colunas, comprimento = ao longo das linhas), com o canto 1 parado
function comTamanho(f, cs, w, l) {
  const T = metr(f, cs), P = T.pts, { u, v } = eixos(P), W = w * C().cols, L = l * C().rows;
  return [P[0], vadd(P[0], vmul(u, W)), vadd(P[0], vadd(vmul(u, W), vmul(v, L))), vadd(P[0], vmul(v, L))].map(T.back);
}
$("pAplicar").onclick = () => {
  const f = curFlight(), w = parseFloat(String($("pLarg").value).replace(",", ".")), l = parseFloat(String($("pComp").value).replace(",", "."));
  if (!(w > 0 && l > 0)) { toast("Digite a largura e o comprimento da parcela em metros"); return; }
  if (!f || !C().corners) { toast("Marque os 4 cantos do croqui primeiro"); return; }
  if (C().kind !== "lonlat") { toast("O tamanho em metros precisa de uma imagem georreferenciada"); return; }
  C().parcela_m = [w, l]; C().retangular = true; $("cRet").checked = true;
  C().corners = comTamanho(f, C().corners, w, l);
  for (const k of Object.keys(C().por_voo || {})) C().por_voo[k] = comTamanho(f, C().por_voo[k], w, l);
  croqStatus(); renderCroqData(); draw(); save();
  toast(`Parcelas com ${$("pLarg").value} × ${$("pComp").value} m. O canto 1 ficou parado; arraste o croqui ou gire se precisar. Depois recalcule os índices.`);
};
$("cRet").onchange = () => { if ($("cRet").checked) igualarParcelas(); else { C().retangular = false; save(); croqStatus(); draw(); } };

/* ---------------------------------------------------------------- processar */
$("thrMode").onchange = () => { S.trial.ajustes.thr_mode = $("thrMode").value; $("thrFixedF").hidden = $("thrMode").value !== "fixed"; S.masks = {}; draw(); save(); };
$("thrVal").oninput = () => { S.trial.ajustes.thr_value = +$("thrVal").value; S.masks = {}; draw(); save(); };
$("espac").onchange = () => { const v = +$("espac").value; if (v >= 0.3 && v <= 5) { S.trial.ajustes.espac_m = v; save(); } };
$("matoChk").onchange = () => { S.trial.ajustes.mato = $("matoChk").checked; save(); };
$("falhaMin").onchange = () => { const v = +$("falhaMin").value; if (v >= 0.1 && v <= 5) { S.trial.ajustes.falha_min_m = v; save(); } };
$("runBtn").onclick = async () => {
  await flushSave();
  try { await API.post(`/api/ensaios/${S.trial.id}/processar`); $("runStatus").hidden = false; $("runStatus").classList.remove("warn"); $("runStatus").textContent = "Calculando no servidor…"; await refreshTrial(); pollIfBusy(); }
  catch (e) { $("runStatus").hidden = false; $("runStatus").classList.add("warn"); $("runStatus").textContent = e.message; }
};
function runStatusFromFlights() {
  const st = $("runStatus"); if (!S.flights.length) { st.hidden = true; return; }
  const busy = S.flights.filter(f => f.status === "calculando").length, err = S.flights.filter(f => f.erro), done = S.flights.filter(f => f.tem_resultados);
  if (!busy && !done.length && !err.length) { st.hidden = true; return; }
  st.hidden = false; st.classList.toggle("warn", err.length > 0);
  st.textContent = busy ? `Calculando ${busy} voo(s)…` : `${done.length} de ${S.flights.length} voo(s) processado(s).` + (err.length ? " " + err.map(f => `${f.rotulo}: ${f.erro}`).join(" ") : "");
  if (!busy) { $("lyPlot").checked = true; draw(); renderFlights(); }
}
function thrFor(f) { return S.trial.ajustes.thr_mode === "fixed" ? +S.trial.ajustes.thr_value : (f.otsu ?? .05); }
function buildMask(f) {
  const b = S.bmp[f.id], c = document.createElement("canvas"); c.width = b.width; c.height = b.height; const x = c.getContext("2d"); x.drawImage(b, 0, 0);
  const o = x.getImageData(0, 0, c.width, c.height), d = o.data, t = thrFor(f);
  for (let j = 0; j < d.length; j += 4) { if (!d[j + 3]) continue; const s = d[j] + d[j + 1] + d[j + 2]; const e = s < 60 ? 0 : (2 * d[j + 1] - d[j] - d[j + 2]) / s;
    if (e > t) { d[j] = 40; d[j + 1] = 230; d[j + 2] = 80; d[j + 3] = 150; } else { d[j] = 200; d[j + 1] = 60; d[j + 2] = 40; d[j + 3] = 90; } }
  x.putImageData(o, 0, 0); return c;
}

/* ---------------------------------------------------------------- visualizador */
const cv = $("cv"), ctx = cv.getContext("2d"); let DPR = 1;
function resize() { const r = cv.getBoundingClientRect(); DPR = window.devicePixelRatio || 1; cv.width = Math.max(1, r.width * DPR); cv.height = Math.max(1, r.height * DPR); }
window.addEventListener("resize", () => { if (!$("vWork").hidden) { resize(); draw(); } });
function fitView() { const f = curFlight(); if (!f || !S.bmp[f.id]) return; resize(); const W = cv.width / DPR, H = cv.height / DPR, s = Math.min(W / f.previa_w, H / f.previa_h) * .96; S.view = { s, tx: (W - f.previa_w * s) / 2, ty: (H - f.previa_h * s) / 2 }; draw(); }
const scr = p => [p[0] * S.view.s + S.view.tx, p[1] * S.view.s + S.view.ty];
const unscr = p => [(p[0] - S.view.tx) / S.view.s, (p[1] - S.view.ty) / S.view.s];
const RAMP = [[215, 48, 31], [252, 141, 89], [254, 224, 139], [217, 239, 139], [145, 207, 96], [26, 152, 80]];
function rampC(t, a = 1) { t = Math.max(0, Math.min(1, t)); const p = t * (RAMP.length - 1), i = Math.min(RAMP.length - 2, Math.floor(p)), f = p - i, A = RAMP[i], B = RAMP[i + 1]; return `rgba(${A.map((v, k) => Math.round(v + (B[k] - v) * f)).join(",")},${a})`; }
const curIdx = () => $("idxSel").value || "CC";
function rangeFor(res, k, grid) { let mn = Infinity, mx = -Infinity; for (const p of Object.values(res)) { const vs = grid ? (p.cells || []).map(c => c && c[k]) : [p[k]]; for (const v of vs) { if (v == null || !isFinite(v)) continue; mn = Math.min(mn, v); mx = Math.max(mx, v); } } return [mn, mx]; }
function poly(q) { ctx.beginPath(); q.forEach((p, i) => { const s = scr(p); i ? ctx.lineTo(s[0], s[1]) : ctx.moveTo(s[0], s[1]); }); ctx.closePath(); }
function draw() {
  if (!S.trial || S.step === "resultados" || $("vWork").hidden) return;
  const f = curFlight(), bmp = f && S.bmp[f.id];
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0); ctx.clearRect(0, 0, cv.width, cv.height);
  $("emptyMsg").hidden = !!bmp;
  if (!bmp) { const busy = S.flights.some(x => x.status === "preparando"); $("emptyTitle").textContent = busy ? "Preparando a imagem…" : "Nenhum voo pronto"; $("emptyText").textContent = busy ? "O servidor está lendo o ortomosaico." : "Vá em Voos e envie um ortomosaico."; return; }
  const satOn = $("lySat").checked && !!f.limites && drawSat(f); $("satAttr").hidden = !(satOn && satOk);
  ctx.imageSmoothingEnabled = S.view.s < 2; const off = alOff(f); ctx.drawImage(bmp, S.view.tx + off[0] * S.view.s, S.view.ty + off[1] * S.view.s, f.previa_w * S.view.s, f.previa_h * S.view.s);
  alDrawRef(f);
  const mapStep = S.step === "mapa";
  if (mapStep && $("lyMask").checked) { if (!S.masks[f.id]) S.masks[f.id] = buildMask(f); ctx.drawImage(S.masks[f.id], S.view.tx + off[0] * S.view.s, S.view.ty + off[1] * S.view.s, f.previa_w * S.view.s, f.previa_h * S.view.s); }
  const cmp = cmpFlight(f); if (cmp) cmpDrawImg(f, cmp);
  updateScale(f);
  const cp = cornersPix(f); if (!cp || cp.some(p => !isFinite(p[0]))) { $("mapLegend").hidden = true; return; }
  fillIdxSel("idxSel");
  const pp = parsedPlots(), res = f.resultados && Object.keys(f.resultados).length ? f.resultados : null, k = curIdx();
  const resB = cmp && cmp.resultados && Object.keys(cmp.resultados).length ? cmp.resultados : null, anyRes = res || resB;
  const showPlot = mapStep && anyRes && $("lyPlot").checked, showGrid = mapStep && anyRes && $("lyGrid").checked;
  let rng = [Infinity, -Infinity];
  for (const rr of [res, resB]) if (rr) { const g = rangeFor(rr, k, showGrid && !showPlot); rng = [Math.min(rng[0], g[0]), Math.max(rng[1], g[1])]; }
  if (!isFinite(rng[0])) rng = [0, 1];
  const gh = $("gridHint"), semGrade = mapStep && $("lyGrid").checked && !(res && Object.values(res).some(r => r && r.cells && r.cells.some(c => c && c[k] != null)));
  const umaCel = mapStep && $("lyGrid").checked && C().gx * C().gy <= 1;
  gh.hidden = !(semGrade || umaCel);
  if (umaCel) gh.textContent = "A grade está com 1 × 1 célula, igual à parcela inteira. Em Croqui, aumente \"Grade: células na largura/altura\" (ex.: 3 × 4) e processe de novo para ver a variação dentro da parcela.";
  else if (semGrade) gh.textContent = res ? "Este voo não tem valores em grade para este índice. Abra Processamento e clique em Processar índices para recalcular." : "Processe os índices deste voo para ver a grade.";
  const inv = FAMILIA_INV(k), nrm = v => { const t = rng[1] > rng[0] ? (v - rng[0]) / (rng[1] - rng[0]) : .5; return inv ? 1 - t : t; };
  renderLegend(k, rng, inv, f, !!(anyRes && (showPlot || showGrid) && isFinite(rng[0])), showGrid && !showPlot);
  const OP = +$("opac").value / 100;
  const { rows, cols, gx, gy } = C(), byRC = {}; pp.plots.forEach(p => byRC[p.r + "," + p.c] = p);
  const plotLoop = res => {
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
    const p = byRC[r + "," + c], q = plotQuad(cp, r, c), R = p && res ? res[p.id] : null;
    if (showGrid && R && R.cells) R.cells.forEach((cl, i) => { if (!cl || cl[k] == null) return; const gi = i % gx, gj = Math.floor(i / gx); const e = .07; poly(plotQuad(cp, r, c, (gi + e) / gx, (gi + 1 - e) / gx, (gj + e) / gy, (gj + 1 - e) / gy)); ctx.fillStyle = colFor(nrm(cl[k]), OP * .5); ctx.fill(); ctx.strokeStyle = colFor(nrm(cl[k]), 1); ctx.lineWidth = 2; ctx.stroke(); });
    poly(q);
    if (showPlot && R && !showGrid && R[k] != null) { ctx.fillStyle = colFor(nrm(R[k]), OP); ctx.fill(); ctx.strokeStyle = colFor(nrm(R[k]), 1); ctx.lineWidth = 2.5; }
    else if (showPlot && R && R[k] != null) { ctx.strokeStyle = colFor(nrm(R[k]), 1); ctx.lineWidth = 3; }
    else if (showGrid && R && R.cells) { ctx.strokeStyle = "rgba(255,255,255,.55)"; ctx.lineWidth = 1; }
    else { ctx.strokeStyle = p ? (p.trt ? "rgba(255,255,255,.95)" : "rgba(255,170,60,.95)") : "rgba(255,255,255,.35)"; ctx.lineWidth = S.step === "croqui" ? 1.5 : 2; }
    ctx.stroke();
    const lab = []; if (p && (S.step === "croqui" || $("lyTrt").checked) && p.trt) lab.push(p.trt.sigla || p.trt.code); if (p && (S.step === "croqui" || $("lyPlotId").checked)) lab.push(p.id);
    if (lab.length) {
      const ctr = scr(bil(q, .5, .5)), fs = Math.max(10, Math.min(16, S.view.s * Math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1]) / 5));
      ctx.font = `600 ${fs}px "IBM Plex Sans",Inter,system-ui,sans-serif`; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.lineWidth = 3; ctx.strokeStyle = "rgba(0,0,0,.6)"; ctx.fillStyle = "#fff";
      const t = lab.join(" · "); ctx.strokeText(t, ctr[0], ctr[1]); ctx.fillText(t, ctr[0], ctr[1]);
      if (showPlot && R && !showGrid && R[k] != null) { const v = fmt(R[k], IDX[k].d); ctx.font = `500 ${fs * .85}px "IBM Plex Sans",Inter,system-ui,sans-serif`; ctx.strokeText(v, ctr[0], ctr[1] + fs * 1.1); ctx.fillText(v, ctr[0], ctr[1] + fs * 1.1); }
    }
  }
  };
  if (cmp) {
    const X = cmpX(), H = cv.height / DPR, W = cv.width / DPR;
    ctx.save(); ctx.beginPath(); ctx.rect(0, 0, X, H); ctx.clip(); plotLoop(res); ctx.restore();
    ctx.save(); ctx.beginPath(); ctx.rect(X, 0, W - X, H); ctx.clip(); plotLoop(resB); ctx.restore();
    cmpDrawLine(f, cmp, X);
  } else plotLoop(res);
  if (S.step === "croqui" && f.limites && C().kind === "lonlat") {
    const mp = mppPrev(f), mg = +$("recM").value || 0;
    if (mp) { const oq = offsetQuad(cp, mg / mp); ctx.strokeStyle = "#7ee05a"; ctx.lineWidth = 2; ctx.setLineDash([10, 6]); poly(oq); ctx.stroke(); ctx.setLineDash([]); }
  }
  if (S.step === "croqui") {
    ctx.strokeStyle = "#ffd54a"; ctx.lineWidth = 2; ctx.setLineDash([6, 4]); poly(cp); ctx.stroke(); ctx.setLineDash([]);
    const al = alcaGiro(f);
    if (al) { ctx.strokeStyle = "#ffd54a"; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(al.m[0], al.m[1]); ctx.lineTo(al.h[0], al.h[1]); ctx.stroke(); ctx.beginPath(); ctx.arc(al.h[0], al.h[1], 9, 0, 7); ctx.fillStyle = "#fff"; ctx.fill(); ctx.strokeStyle = "#222"; ctx.stroke(); ctx.fillStyle = "#222"; ctx.font = '700 12px "IBM Plex Sans",Inter,system-ui,sans-serif'; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText("⟳", al.h[0], al.h[1] + .5); }
    cp.forEach((pt, i) => { const s = scr(pt); ctx.beginPath(); ctx.arc(s[0], s[1], 9, 0, 7); ctx.fillStyle = "#ffd54a"; ctx.fill(); ctx.strokeStyle = "#222"; ctx.lineWidth = 1.5; ctx.stroke(); ctx.fillStyle = "#222"; ctx.font = '700 11px "IBM Plex Sans",Inter,system-ui,sans-serif'; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(String(i + 1), s[0], s[1] + .5); });
  }
  pcDraw(f);
  if (document.body.classList.contains("mapa-cheio")) syncFullCtl();
  if (S.pick && S.pick.pts.length) S.pick.pts.forEach(w => { const s = scr(w); ctx.beginPath(); ctx.arc(s[0], s[1], 7, 0, 7); ctx.fillStyle = "#4fc3f7"; ctx.fill(); });
}
let drag = null; const ptrs = new Map();
function evPt(e) { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }
cv.addEventListener("pointerdown", e => {
  cv.setPointerCapture(e.pointerId); const p = evPt(e); ptrs.set(e.pointerId, p); const f = curFlight(); if (!f || !S.bmp[f.id]) return;
  if (ptrs.size === 2) { const [a, b] = [...ptrs.values()]; drag = { pinch: true, d: Math.hypot(a[0] - b[0], a[1] - b[1]), s: S.view.s, c: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] }; return; }
  if (S.pcModo && pcClick(f, p)) return;
  if (cmpFlight(f) && Math.abs(p[0] - cmpX()) < 14) { drag = { cortina: true }; return; }
  if (S.pick) {
    S.pick.pts.push(unscr(p));
    if (S.pick.pts.length === 4) { let novos = S.pick.pts.map(q => toWorld(f, q)); if (!croqDaData(f)) C().kind = kindFor(f); if (retOn()) novos = esquadrar(f, novos); if (croqDaData(f)) C().por_voo = { ...(C().por_voo || {}), [f.id]: novos }; else { C().kind = kindFor(f); C().corners = novos; } setPick(null); croqStatus(); save(); toast("Cantos marcados. Arraste para ajustar."); }
    else setPick(S.pick);
    draw(); return;
  }
  if (S.step === "croqui" && C().corners) {
    const cp = cornersPix(f), i = cp.findIndex(c => { const s = scr(c); return Math.hypot(s[0] - p[0], s[1] - p[1]) < 14; });
    if (i >= 0) { drag = { corner: i, base: cornersOf(f).map(q => [q[0], q[1]]) }; return; }
    const al = alcaGiro(f);
    if (al && Math.hypot(al.h[0] - p[0], al.h[1] - p[1]) < 14) { drag = { giro: true, c: al.c, a0: Math.atan2(p[1] - al.c[1], p[0] - al.c[0]), base: cornersOf(f).map(q => [q[0], q[1]]) }; cornersEditaveis(f); return; }
    // arrastar o croqui pelo meio move o croqui (na referência, o padrão; nas outras datas, só o desta data)
    if (noPoly(cp.map(scr), p)) { const cs = cornersEditaveis(f); drag = { croqData: true, w0: toWorld(f, unscr(p)), base: cs.map(q => [q[0], q[1]]) }; cv.style.cursor = "move"; renderCroqData(); return; }
  }
  drag = { pan: true, x: p[0], y: p[1], tx: S.view.tx, ty: S.view.ty }; cv.style.cursor = "grabbing";
});
cv.addEventListener("pointermove", e => {
  const p = evPt(e); if (ptrs.has(e.pointerId)) ptrs.set(e.pointerId, p); const f = curFlight(); if (!f || !S.bmp[f.id]) return;
  if (drag && drag.pinch && ptrs.size === 2) { const [a, b] = [...ptrs.values()]; zoomAt(drag.c, drag.s * Math.hypot(a[0] - b[0], a[1] - b[1]) / drag.d / S.view.s); return; }
  if (drag && drag.cortina) { S.cortina = Math.max(.02, Math.min(.98, p[0] / (cv.width / DPR))); hideTip(); draw(); return; }
  if (drag && drag.corner != null) {
    const cs = cornersEditaveis(f), w = toWorld(f, unscr(p));
    if (retOn()) { const r = cantoRetangular(f, drag.base, drag.corner, w); if (r) r.forEach((q, k) => { cs[k] = q; }); }
    else cs[drag.corner] = w;
    renderCroqData(); draw(); return;
  }
  if (drag && drag.giro) {
    // na tela o y cresce para baixo; em metros, para cima: o ângulo troca de sinal (lon/lat)
    const da = Math.atan2(p[1] - drag.c[1], p[0] - drag.c[0]) - drag.a0, cs = cornersEditaveis(f);
    girar(f, drag.base, C().kind === "lonlat" ? -da : da).forEach((q, k) => { cs[k] = q; }); draw(); hideTip(); return;
  }
  if (drag && drag.croqData) {
    const w = toWorld(f, unscr(p)), dx = w[0] - drag.w0[0], dy = w[1] - drag.w0[1];
    const cs = cornersEditaveis(f); drag.base.forEach((q, k) => { cs[k] = [q[0] + dx, q[1] + dy]; }); draw(); hideTip(); return;
  }
  if (drag && drag.pan) { if (!drag.moved && Math.hypot(p[0] - drag.x, p[1] - drag.y) < 5) return; drag.moved = true; S.view.tx = drag.tx + p[0] - drag.x; S.view.ty = drag.ty + p[1] - drag.y; draw(); hideTip(); return; }
  hover(p);
});
const endPtr = e => { const d = drag; ptrs.delete(e.pointerId); if (d && (d.corner != null || d.croqData || d.giro)) { save(); croqStatus(); } if (ptrs.size < 2 && d && d.pinch) drag = null; if (!ptrs.size) { drag = null; cv.style.cursor = ""; } if (e.type === "pointerup" && d && d.pan && !d.moved) clickAt(evPt(e)); };
cv.addEventListener("pointerup", endPtr); cv.addEventListener("pointercancel", endPtr); cv.addEventListener("pointerleave", () => { if (!S.pin) hideTip(); });
cv.addEventListener("wheel", e => { e.preventDefault(); zoomAt(evPt(e), Math.exp(-e.deltaY * .0015)); }, { passive: false });
function zoomAt(c, f) { const s = Math.max(.02, Math.min(60, S.view.s * f)), k = s / S.view.s; S.view.tx = c[0] - (c[0] - S.view.tx) * k; S.view.ty = c[1] - (c[1] - S.view.ty) * k; S.view.s = s; draw(); }
$("zin").onclick = () => zoomAt([cv.width / DPR / 2, cv.height / DPR / 2], 1.4); $("zout").onclick = () => zoomAt([cv.width / DPR / 2, cv.height / DPR / 2], 1 / 1.4); $("zfit").onclick = fitView;
const CORNER = ["superior esquerdo", "superior direito", "inferior direito", "inferior esquerdo"];
function setPick(p) { S.pick = p; cv.classList.toggle("pick", !!p); $("pickCorners").classList.toggle("on", !!p); const b = $("modeBadge"); b.hidden = !p; if (p) b.textContent = `Clique no canto ${CORNER[p.pts.length]} (${p.pts.length + 1}/4)`; }
$("pickCorners").onclick = () => { if (!curFlight() || !S.bmp[S.cur]) { toast("Envie um voo primeiro"); return; } setPick(S.pick ? null : { pts: [] }); draw(); };
document.addEventListener("keydown", e => { if (e.key !== "Escape") return; if (S.pick) { setPick(null); draw(); } else if (S.pin) hideTip(); else if (document.body.classList.contains("mapa-cheio")) setFull(false); });
function inQuad(q, p) { let s0 = 0; for (let i = 0; i < 4; i++) { const a = q[i], b = q[(i + 1) % 4], c = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]), sg = Math.sign(c); if (!sg) continue; if (!s0) s0 = sg; else if (sg !== s0) return false; } return true; }
function hideTip() { $("tip").hidden = true; $("tip").classList.remove("pin"); S.pin = null; }
function plotAt(p) { const f = curFlight(), cp = f && cornersPix(f); if (!cp) return null; const w = unscr(p), hit = parsedPlots().plots.find(x => inQuad(plotQuad(cp, x.r, x.c), w)); return hit ? { hit, cp, w } : null; }
// célula da grade sob o cursor (camada "Índice em grade")
function cellAt(at, R) {
  if (!R || !R.cells || !$("lyGrid").checked) return null; const { gx, gy } = C();
  for (let i = 0; i < R.cells.length; i++) { const cl = R.cells[i]; if (!cl) continue; const gi = i % gx, gj = Math.floor(i / gx); if (inQuad(plotQuad(at.cp, at.hit.r, at.hit.c, gi / gx, (gi + 1) / gx, gj / gy, (gj + 1) / gy), at.w)) return { cl, n: i + 1 }; }
  return null;
}
function tipHtml(at, f, pin) {
  const hit = at.hit, R = f.resultados && f.resultados[hit.id], k = curIdx();
  let h = (pin ? '<button class="tipx" id="tipX" aria-label="Fechar">×</button>' : "") + `<b>Parcela ${esc(hit.id)}</b><br>${hit.trt ? esc((hit.trt.sigla || hit.trt.code) + " · " + hit.trt.nome) : "tratamento não cadastrado"}${hit.bloco ? " · bloco " + hit.bloco : ""}`;
  if (pin || cmpFlight(curFlight())) h += `<br><span class="mut">${esc(vooLabel(f))}</span>`;
  const c = cellAt(at, R);
  if (c && c.cl[k] != null) h += `<div class="tipcell">Célula ${c.n} da grade: <b>${fmt(c.cl[k], IDX[k].d)}${IDX[k].u ? " " + IDX[k].u : ""}</b> de ${esc(IDX[k].l)}</div>`;
  if (R) h += "<table>" + ["CC", "SOLO", "MATO", "FALHA", "ALT", "CRESC", "ALT_CV", "ExG", "VARI", "GLI", "SINT", "GRVI", "NDVI", "NDRE"].filter(x => R[x] != null).map(x => `<tr${x === k ? ' class="cur"' : ""}><td>${x}</td><td>${fmt(R[x], IDX[x].d)}${IDX[x].u ? " " + IDX[x].u : ""}</td></tr>`).join("") + (R.falha_m != null ? `<tr><td>Falhas</td><td>${fmt(R.falha_m, 1)} de ${fmt(R.linha_m, 0)} m${R.n_falhas != null ? " · " + R.n_falhas + " trechos" : ""}</td></tr>` : "") + (R.FALHA_MHA != null ? `<tr><td>Falhas/ha</td><td>${fmt(R.FALHA_MHA, 0)} m/ha${R.stolf ? " · " + esc(R.stolf) : ""}</td></tr>` : "") + (R.mato_m2 ? `<tr><td>Mato</td><td>${fmt(R.mato_m2, 1)} m²</td></tr>` : "") + (R.area ? `<tr><td>Área</td><td>${fmt(R.area, 1)} m²</td></tr>` : "") + "</table>";
  if (pin) h += '<div id="tipExtra"></div>';
  return h;
}
function placeTip(p) { const t = $("tip"); t.hidden = false; const vr = $("view").getBoundingClientRect(), tw = t.offsetWidth || 200, th = t.offsetHeight || 150; let x = p[0] + 14, y = p[1] + 14; if (x + tw > vr.width - 4) x = p[0] - tw - 10; if (y + th > vr.height - 4) y = p[1] - th - 10; t.style.left = Math.max(4, x) + "px"; t.style.top = Math.max(4, y) + "px"; }
function hover(p) {
  if (S.pin) return;
  const f = sideFlight(p); if (!f || S.step === "imagens") { hideTip(); return; }
  const at = plotAt(p); if (!at) { hideTip(); return; }
  $("tip").innerHTML = tipHtml(at, f, false); placeTip(p);
}
// clique na parcela: pop-up fixo com a média do tratamento, a letra do teste e a diferença para a testemunha
async function clickAt(p) {
  if (S.step !== "mapa") return;
  const f = sideFlight(p), at = f && plotAt(p); if (!at) { hideTip(); return; }
  const hit = at.hit, k = curIdx(), t = $("tip");
  S.pin = { id: hit.id }; t.classList.add("pin"); t.innerHTML = tipHtml(at, f, true); placeTip(p);
  $("tipX").onclick = hideTip;
  if (!f.tem_resultados || !hit.trt) return;
  try {
    const an = await getStats(f.id, k, 0.05); if (!S.pin || S.pin.id !== hit.id) return;
    const g = (an.grupos || []).find(g => String(g.code) === String(hit.trt.code)); if (!g) return;
    const ctl = S.trial.tratamentos.find(x => x.ctrl), isCtl = ctl && String(ctl.code) === String(hit.trt.code), u = IDX[k].u ? " " + IDX[k].u : "";
    let h = `<div class="tipst">${esc(IDX[k].l)}, média do tratamento: <b>${fmt(g.media, IDX[k].d)}${u}</b>${g.letras ? ` <span class="let">${esc(g.letras)}</span>` : ""}`;
    if (isCtl) h += "<br>É a testemunha.";
    else if (g.ganho_pct != null && ctl) h += `<br><b>${g.ganho_pct >= 0 ? "+" : "−"}${fmt(Math.abs(g.ganho_pct), 1)}%</b> em relação à testemunha (${esc(ctl.sigla || ctl.code)})`;
    const tn = ($("rTest").selectedOptions[0] || {}).textContent || "";
    h += `<br><span class="mut">Letras: ${esc(tn)} a 5%. Médias seguidas da mesma letra não diferem.</span></div>`;
    $("tipExtra").innerHTML = h; placeTip(p);
  } catch { /* sem estatística para este voo/índice */ }
}
/* ---------------------------------------------------------------- visual do mapa */
// rótulo do voo: "01/10/26 · 60 DAP" (dias contados da instalação, com a sigla da ficha) ou a data + o nome dado ao voo
// graus-dia acumulados desde a instalação (ficha de clima), quando há clima para a data do voo
const gdVoo = f => { const g = S.trial && S.trial.graus_dia; return g && f && g.voos[String(f.id)] != null ? g.voos[String(f.id)] : null; };
function vooLabel(f) {
  if (!f) return "";
  const dt = f.data_voo ? f.data_voo.split("-").reverse().map((x, i) => i === 2 ? x.slice(2) : x).join("/") : "", F = (S.trial && S.trial.ficha) || {};
  let extra = "";
  if (f.data_voo && F.data_instalacao) { const n = Math.round((Date.parse(f.data_voo + "T12:00:00") - Date.parse(F.data_instalacao + "T12:00:00")) / 864e5); if (isFinite(n) && n >= 0) extra = `${n} ${F.sigla_dias || "DAP"}`; }
  const rot = (f.rotulo || "").trim(), rotOk = rot && rot.length <= 24 && !/\.(tiff?|jpe?g|png)$/i.test(rot) && rot !== dt && rot !== f.data_voo.split("-").reverse().join("/");
  if (!extra && rotOk) extra = rot;
  const gd = gdVoo(f); if (gd != null) extra = [extra, fmt(gd, 0) + " GD"].filter(Boolean).join(" · ");
  return [dt, extra].filter(Boolean).join(" · ") || rot || "Voo";
}
// 5 classes de mesma amplitude entre o mínimo e o máximo (paleta ColorBrewer RdYlGn)
const CL5 = ["#d7191c", "#fdae61", "#ffffbf", "#a6d96a", "#1a9641"];
const hexA = (h, a) => `rgba(${parseInt(h.slice(1, 3), 16)},${parseInt(h.slice(3, 5), 16)},${parseInt(h.slice(5, 7), 16)},${a})`;
const classes = () => $("corModo").value === "cl5";
function colFor(t, a = 1) { if (!classes()) return rampC(t, a); t = Math.max(0, Math.min(1, t)); return hexA(CL5[Math.min(4, Math.floor(t * 5))], a); }
function renderLegend(k, rng, inv, f, on, grid) {
  const box = $("mapLegend"); box.hidden = !on; if (!on) return;
  const d = IDX[k].d, u = IDX[k].u;
  $("lgTitle").textContent = IDX[k].l + (u ? (IDX[k].l.endsWith(")") ? `, ${u}` : ` (${u})`) : "");
  $("lgSub").textContent = vooLabel(f) + (grid ? " · em grade" : " · por parcela") + (inv ? " · menor é melhor" : "");
  $("lgDesc").textContent = IDX[k].desc;
  let h;
  if (classes()) { const w = (rng[1] - rng[0]) / 5; h = '<div class="lgcl">' + [4, 3, 2, 1, 0].map(i => `<div><i style="background:${CL5[inv ? 4 - i : i]}"></i>${fmt(rng[0] + w * i, d)} a ${fmt(rng[0] + w * (i + 1), d)}</div>`).join("") + "</div>"; }
  else h = `<div class="legend"><span>${fmt(rng[0], d)}</span><span class="bar"${inv ? ' style="transform:scaleX(-1)"' : ""}></span><span>${fmt(rng[1], d)}</span></div>`;
  if ($("lgBody").dataset.h !== h) { $("lgBody").innerHTML = h; $("lgBody").dataset.h = h; }
}
// metros por pixel da prévia (a prévia georreferenciada está em lon/lat, WGS84)
function mppPrev(f) {
  if (f.limites) { const [w, s, e, n] = f.limites; return (e - w) * 111320 * Math.cos((s + n) / 2 * Math.PI / 180) / f.previa_w; }
  return f.gsd_m && f.largura && f.previa_w ? f.gsd_m * f.largura / f.previa_w : null;
}
function updateScale(f) {
  const el = $("scaleBar"), m = f && mppPrev(f); if (!m) { el.hidden = true; return; }
  const mps = m / S.view.s, tgt = mps * 110, p = 10 ** Math.floor(Math.log10(tgt)), nice = [5, 2, 1].map(x => x * p).find(v => v <= tgt) || p;
  el.hidden = false; $("scaleSb").style.width = Math.round(nice / mps) + "px";
  $("scaleTxt").textContent = nice >= 1000 ? `${fmt(nice / 1000, 0)} km` : nice >= 1 ? `${fmt(nice, 0)} m` : `${fmt(nice * 100, 0)} cm`;
}
// fundo de satélite (Esri World Imagery) em volta do ortomosaico
// a Esri não tem foto no zoom 19 em boa parte do campo (devolve um quadro cinza "Map data not yet
// available"), então o zoom máximo começa em 18 e desce sozinho se aparecer esse quadro
const satCache = new Map(); let satRaf = 0, satOk = false, satMaxZ = 18;
// fontes do fundo: Esri sempre; Google (chave no servidor, ladrilhos passam por ele) e Mapbox quando configurados
const SAT = { fonte: "esri", token: null, gk: null, fontes: [{ id: "esri", nome: "Esri" }], credK: "" };
const SAT_MAXZ = { esri: 18, mapbox: 19, google: 20 };
const SAT_ATTR = { esri: "© Esri", mapbox: "© Mapbox © OpenStreetMap © Maxar", google: "© Google" };
function satUrl(z, x, y) {
  if (SAT.fonte === "google" && SAT.gk) return `/api/fundo/google/${z}/${x}/${y}?k=${encodeURIComponent(SAT.gk)}`;
  if (SAT.fonte === "mapbox" && SAT.token) return `https://api.mapbox.com/styles/v1/mapbox/satellite-v9/tiles/256/${z}/${x}/${y}?access_token=${encodeURIComponent(SAT.token)}`;
  return `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${z}/${y}/${x}`;
}
function setSatFonte(id) {
  if (!SAT.fontes.some(f => f.id === id)) id = SAT.fontes[0].id;
  SAT.fonte = id; satMaxZ = SAT_MAXZ[id] || 18; satOk = false; satCache.clear(); SAT.credK = "";
  $("satFonte").value = id; $("satAttrTxt").textContent = SAT_ATTR[id] || ""; draw();
}
// o Google pede para mostrar os créditos das fotos da área vista
function satCredito(f, z) {
  if (SAT.fonte !== "google" || !SAT.gk) return; const [w, s, e, n] = f.limites, key = `${f.id}/${z}`;
  if (SAT.credK === key) return; SAT.credK = key;
  fetch(`/api/fundo/google/credito?k=${encodeURIComponent(SAT.gk)}&zoom=${z}&n=${n}&s=${s}&e=${e}&w=${w}`).then(r => r.json())
    .then(d => { if (SAT.credK === key) $("satAttrTxt").textContent = "© Google" + (d.texto ? " · " + d.texto : ""); }).catch(() => { });
}
async function loadSatFontes() {
  try {
    const r = await API.get("/api/fundo"); SAT.token = r.mapbox_token; SAT.gk = r.google; SAT.fontes = r.fontes && r.fontes.length ? r.fontes : SAT.fontes;
    $("satFonte").innerHTML = SAT.fontes.map(f => `<option value="${f.id}">${esc(f.nome)}</option>`).join("");
    $("satFonteBox").hidden = SAT.fontes.length < 2; setSatFonte(PREF.satFonte || SAT.fontes[0].id);
  } catch (_) { }
}
const satRedraw = () => { if (!satRaf) satRaf = requestAnimationFrame(() => { satRaf = 0; draw(); }); };
function satVazio(im) { // quadro liso cinza = sem foto nesse zoom
  try { const c = document.createElement("canvas"); c.width = c.height = 16; const x = c.getContext("2d"); x.drawImage(im, 0, 0, 16, 16);
    const d = x.getImageData(0, 0, 16, 16).data; let mn = 255, mx = 0, cor = 0;
    for (let i = 0; i < d.length; i += 4) { const v = (d[i] + d[i + 1] + d[i + 2]) / 3; mn = Math.min(mn, v); mx = Math.max(mx, v); cor = Math.max(cor, Math.abs(d[i] - d[i + 2])); }
    return cor < 6 && mx - mn < 70; } catch (e) { return false; }
}
function satImg(z, x, y) {
  const key = `${z}/${y}/${x}`; let im = satCache.get(key);
  if (!im) {
    im = new Image(); im.decoding = "async"; im.crossOrigin = "anonymous";
    im.onload = () => { if (satVazio(im)) { im.vazio = true; if (z > 12 && z <= satMaxZ) satMaxZ = z - 1; } else satOk = true; satRedraw(); };
    im.onerror = () => { im.vazio = true; if (z > 12 && z <= satMaxZ) satMaxZ = z - 1; satRedraw(); };
    im.src = satUrl(z, x, y);
    satCache.set(key, im); if (satCache.size > 800) satCache.delete(satCache.keys().next().value);
  }
  return im;
}
function drawSat(f) {
  const [w, s, e, n] = f.limites; if (!(e > w && n > s)) return false;
  const W = cv.width / DPR, H = cv.height / DPR, toPrev = (lon, lat) => [(lon - w) / (e - w) * f.previa_w, (n - lat) / (n - s) * f.previa_h];
  const lonOf = x => w + x / f.previa_w * (e - w), latOf = y => n - y / f.previa_h * (n - s), a0 = unscr([0, 0]), a1 = unscr([W, H]);
  const latc = (s + n) / 2, mps = mppPrev(f) / S.view.s;
  const z = Math.max(2, Math.min(satMaxZ, Math.round(Math.log2(156543.03 * Math.cos(latc * Math.PI / 180) / mps)))), N = 2 ** z;
  const tx = lon => Math.floor((lon + 180) / 360 * N), ty = lat => { lat = Math.max(-85, Math.min(85, lat)) * Math.PI / 180; return Math.floor((1 - Math.log(Math.tan(lat) + 1 / Math.cos(lat)) / Math.PI) / 2 * N); };
  const lonT = x => x / N * 360 - 180, latT = y => 180 / Math.PI * Math.atan(Math.sinh(Math.PI - 2 * Math.PI * y / N));
  const x0 = Math.max(0, tx(lonOf(a0[0]))), x1 = Math.min(N - 1, tx(lonOf(a1[0]))), y0 = Math.max(0, ty(latOf(a0[1]))), y1 = Math.min(N - 1, ty(latOf(a1[1])));
  if ((x1 - x0 + 1) * (y1 - y0 + 1) > 160) return false;
  satCredito(f, z);
  ctx.imageSmoothingEnabled = true;
  for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) {
    const a = scr(toPrev(lonT(x), latT(y))), b = scr(toPrev(lonT(x + 1), latT(y + 1))), dw = b[0] - a[0] + .5, dh = b[1] - a[1] + .5, im = satImg(z, x, y);
    if (im.complete && im.naturalWidth && !im.vazio) { ctx.drawImage(im, a[0], a[1], dw, dh); continue; }
    for (let d = 1; d <= 5; d++) { // enquanto carrega (ou se faltar foto), usa o ladrilho de um zoom menor ampliado
      const pi = im.vazio && d === 1 ? satImg(z - 1, x >> 1, y >> 1) : satCache.get(`${z - d}/${y >> d}/${x >> d}`); if (!pi || !pi.complete || !pi.naturalWidth || pi.vazio) continue;
      const sz = 256 >> d; ctx.drawImage(pi, (x - ((x >> d) << d)) * sz, (y - ((y >> d) << d)) * sz, sz, sz, a[0], a[1], dw, dh); break;
    }
  }
  return true;
}
// tela cheia: esconde o painel e mostra data e índice sobre o mapa
function setFull(on) {
  const was = document.body.classList.contains("mapa-cheio"); if (was === on) return;
  document.body.classList.toggle("mapa-cheio", on); $("zfull").setAttribute("aria-pressed", String(on)); $("zfull").title = on ? "Sair da tela cheia (Esc)" : "Tela cheia";
  hideTip(); requestAnimationFrame(() => { resize(); draw(); });
}
$("zfull").onclick = () => setFull(!document.body.classList.contains("mapa-cheio"));
function syncFullCtl() {
  const ds = $("dtSel"), h = readyFlights().map(f => `<option value="${f.id}">${esc(vooLabel(f))}</option>`).join("");
  if (ds.dataset.h !== h) { ds.innerHTML = h; ds.dataset.h = h; } if (S.cur != null) ds.value = String(S.cur);
  fillIdxSel("idxSel2"); $("idxSel2").value = $("idxSel").value; $("fullCtl").hidden = S.step !== "mapa";
}
$("dtSel").onchange = () => { S.cur = +$("dtSel").value; renderDateRadios(); hideTip(); draw(); };
$("idxSel2").onchange = () => { $("idxSel").value = $("idxSel2").value; setDesc(); hideTip(); draw(); };
// preferências de visualização (só neste navegador)
const PREF = (() => { try { return JSON.parse(localStorage.getItem("fd_mapa") || "{}"); } catch { return {}; } })();
const savePref = () => { try { localStorage.setItem("fd_mapa", JSON.stringify(PREF)); } catch { /* navegador sem armazenamento */ } };
if (PREF.cor) $("corModo").value = PREF.cor; if (PREF.op != null) $("opac").value = PREF.op; if (PREF.sat === false) $("lySat").checked = false;
$("opacV").textContent = $("opac").value + "%";
$("corModo").onchange = () => { PREF.cor = $("corModo").value; savePref(); draw(); };
$("opac").oninput = () => { $("opacV").textContent = $("opac").value + "%"; PREF.op = +$("opac").value; savePref(); draw(); };
$("lySat").onchange = () => { PREF.sat = $("lySat").checked; savePref(); draw(); };
$("satFonte").onchange = () => { PREF.satFonte = $("satFonte").value; savePref(); setSatFonte(PREF.satFonte); };
$("idxHelp").onclick = () => { const d = $("idxDesc"); d.hidden = !d.hidden; $("idxHelp").setAttribute("aria-expanded", String(!d.hidden)); };
$("lgHelp").onclick = () => { $("lgDesc").hidden = !$("lgDesc").hidden; };
// afasta os lados de um quadrilátero convexo d unidades para fora (igual ao servidor)
function offsetQuad(q, d) {
  const area = q.reduce((a, p, i) => { const n = q[(i + 1) % 4]; return a + p[0] * n[1] - n[0] * p[1]; }, 0), sg = area > 0 ? 1 : -1;
  const L = q.map((a, i) => { const b = q[(i + 1) % 4], t = [b[0] - a[0], b[1] - a[1]], l = Math.hypot(t[0], t[1]) || 1; return [[a[0] + t[1] * sg / l * d, a[1] - t[0] * sg / l * d], t]; });
  return L.map((_, i) => { const [a1, t1] = L[(i + 3) % 4], [a2, t2] = L[i], den = t1[0] * t2[1] - t1[1] * t2[0]; if (Math.abs(den) < 1e-12) return a2; const s = ((a2[0] - a1[0]) * t2[1] - (a2[1] - a1[1]) * t2[0]) / den; return [a1[0] + t1[0] * s, a1[1] + t1[1] * s]; });
}
function recStatus() {
  const rec = S.flights.filter(f => f.recortado), busy = S.flights.some(f => f.status === "preparando"), el = $("recStatus");
  $("recUndo").hidden = !rec.length;
  el.hidden = !(rec.length || busy); el.classList.remove("warn");
  el.textContent = busy ? "Recortando e preparando a imagem…" : `${rec.length} de ${S.flights.length} voo(s) recortado(s) com margem de ${fmt((S.trial.ajustes || {}).recorte_m ?? 0, 1)} m.`;
}
$("recM").oninput = () => draw();
$("recBtn").onclick = async () => {
  await flushSave();
  try { await API.post(`/api/ensaios/${S.trial.id}/recorte`, { margem_m: +$("recM").value || 0 }); S.trial.ajustes = { ...(S.trial.ajustes || {}), recorte_m: +$("recM").value || 0 }; await refreshTrial(); recStatus(); pollIfBusy(); }
  catch (e) { const el = $("recStatus"); el.hidden = false; el.classList.add("warn"); el.textContent = e.message; }
};
$("recUndo").onclick = async () => {
  try { await API.del(`/api/ensaios/${S.trial.id}/recorte`); await refreshTrial(); recStatus(); pollIfBusy(); }
  catch (e) { const el = $("recStatus"); el.hidden = false; el.classList.add("warn"); el.textContent = e.message; }
};
/* ---------------------------------------------------------------- alinhamento entre datas */
// S.al = ajuste manual ainda não salvo: {fid, dx, dy} em metros (leste, norte)
const alRefId = () => +(S.trial.ajustes || {}).voo_ref || +$("alRef").value || 0;
const alGeo = () => S.flights.filter(f => f.georref && f.limites && ["pronto", "processado", "erro", "preparando", "calculando"].includes(f.status));
function noPoly(q, p) {
  let d = false;
  for (let i = 0, j = q.length - 1; i < q.length; j = i++) {
    if ((q[i][1] > p[1]) !== (q[j][1] > p[1]) && p[0] < (q[j][0] - q[i][0]) * (p[1] - q[i][1]) / (q[j][1] - q[i][1]) + q[i][0]) d = !d;
  }
  return d;
}
function alOff(f) {
  if (!S.al || S.al.fid !== f.id || !f.limites) return [0, 0];
  const [, s, , n] = f.limites, mx = mppPrev(f), my = (n - s) * 110540 / f.previa_h;
  return [S.al.dx / mx, -S.al.dy / my];
}
function alDrawRef(f) {
  const op = +$("alOp").value / 100, ref = S.flights.find(x => x.id === alRefId());
  if (S.step !== "croqui" || !op || !ref || ref.id === f.id || !ref.limites || !f.limites || !S.bmp[ref.id]) return;
  const [W, Sx, E, N] = f.limites, px = (lon, lat) => [(lon - W) / (E - W) * f.previa_w, (N - lat) / (N - Sx) * f.previa_h];
  const [w, s, e, n] = ref.limites, a = scr(px(w, n)), b = scr(px(e, s));
  ctx.globalAlpha = op; ctx.drawImage(S.bmp[ref.id], a[0], a[1], b[0] - a[0], b[1] - a[1]); ctx.globalAlpha = 1;
}
function alTxt(f) {
  if (f.id === alRefId()) return "Esta é a data de referência: as outras datas são movidas para cima dela.";
  const a = f.alinhamento;
  if (!a) return "Ainda não alinhada com a referência.";
  if (a.aviso) return a.aviso;
  if (a.metodo === "desfeito") return "Na posição original do GPS.";
  const dx = +a.dx_m || 0, dy = +a.dy_m || 0;
  if (Math.hypot(dx, dy) < 0.03) return "Já estava no mesmo lugar da referência.";
  return `Movida ${fmt(Math.abs(dx), 2)} m para ${dx > 0 ? "leste" : "oeste"} e ${fmt(Math.abs(dy), 2)} m para ${dy > 0 ? "norte" : "sul"} em relação ao GPS (${a.metodo === "auto" ? "automático" : "ajuste à mão"}).`;
}
function renderAlinhar() {
  if (!S.trial) return;
  croqStatus();
  renderCroqData();
  const geo = alGeo(), opts = l => l.map(f => `<option value="${f.id}">${esc(vooLabel(f))}</option>`).join("");
  const byDate = [...geo].sort((a, b) => (a.data_voo || "").localeCompare(b.data_voo || "") || a.id - b.id);
  const el = $("alRef"), h = opts(byDate);
  if (el.dataset.h !== h) { el.innerHTML = h; el.dataset.h = h; }
  const ref = +(S.trial.ajustes || {}).voo_ref;
  el.value = byDate.some(f => f.id === ref) ? ref : (byDate[0] || {}).id || "";
  $("alBtn").disabled = geo.length < 2;
  const box = $("alBox"); box.hidden = geo.length < 2;
  const cs = $("alCurSel"), hc = opts(byDate.filter(f => S.bmp[f.id]));
  if (cs.dataset.h !== hc) { cs.innerHTML = hc; cs.dataset.h = hc; }
  if (S.cur) cs.value = S.cur;
  const f = curFlight(); if (!f) return;
  const ehRef = f.id === alRefId(), a = f.alinhamento || {};
  const busy = f.status === "preparando" || f.status === "calculando";  // só a data aberta: as outras podem estar calculando
  $("alInfo").textContent = alTxt(f); $("alInfo").classList.toggle("warn", !!a.aviso);
  box.querySelectorAll("[data-al]").forEach(b => b.disabled = ehRef || busy || !f.limites);
  const pend = S.al && S.al.fid === f.id && (S.al.dx || S.al.dy);
  $("alSave").disabled = !pend || busy; $("alCancel").hidden = !pend;
  $("alUndo").hidden = ehRef || !(+a.dx_m || +a.dy_m) || busy;
  $("alPend").textContent = pend ? `A salvar: ${fmt(Math.abs(S.al.dx), 2)} m para ${S.al.dx >= 0 ? "leste" : "oeste"} e ${fmt(Math.abs(S.al.dy), 2)} m para ${S.al.dy >= 0 ? "norte" : "sul"}. Ao salvar, os índices desta data são recalculados.`
    : busy ? "Esta data está sendo recalculada no servidor. Espere terminar (alguns minutos) para ajustar de novo."
    : ehRef ? "Esta é a data de referência: aqui os cantos do croqui podem ser arrastados. Abra outra data para conferir." : "Para mover a imagem desta data por baixo do croqui, use as setas (ou as setas do teclado) e clique em Salvar ajuste. Para mexer no croqui só desta data, arraste os cantos ou o meio dele no mapa.";
}
function alNudge(ex, ny) {
  const f = curFlight(); if (!f || f.id === alRefId() || !f.limites || ["preparando", "calculando"].includes(f.status)) return;
  const p = +$("alPasso").value || 0.1;
  if (!S.al || S.al.fid !== f.id) S.al = { fid: f.id, dx: 0, dy: 0 };
  S.al.dx = Math.round((S.al.dx + ex * p) * 1000) / 1000; S.al.dy = Math.round((S.al.dy + ny * p) * 1000) / 1000;
  renderAlinhar(); draw();
}
$("alBox").addEventListener("click", e => { const b = e.target.closest("[data-al]"); if (!b) return; const [x, y] = b.dataset.al.split(",").map(Number); alNudge(x, y); });
document.addEventListener("keydown", e => {
  const k = { ArrowUp: [0, 1], ArrowDown: [0, -1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }[e.key];
  if (!k || !S.trial || S.step !== "croqui" || $("alBox").hidden || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName) || e.target.isContentEditable) return;
  e.preventDefault(); alNudge(...k);
});
$("alOp").oninput = () => { $("alOpV").textContent = $("alOp").value + "%"; draw(); };
$("alRef").onchange = () => { S.trial.ajustes = { ...(S.trial.ajustes || {}), voo_ref: +$("alRef").value }; save(); renderAlinhar(); draw(); };
$("alCurSel").onchange = () => { S.cur = +$("alCurSel").value; S.al = null; if (S.pcModo && S.pcModo.tipo === "data") S.pcModo = null; pcBadge(); hideTip(); renderDateRadios(); renderAlinhar(); renderPC(); draw(); };
$("alCancel").onclick = () => { S.al = null; renderAlinhar(); draw(); };
const alErr = m => { const el = $("alStatus"); el.hidden = false; el.classList.add("warn"); el.textContent = m; };
$("alSave").onclick = async () => {
  const a = S.al; if (!a) return;
  try { await API.post(`/api/voos/${a.fid}/deslocar`, { dx_m: a.dx, dy_m: a.dy }); S.al = null; await refreshTrial(); renderAlinhar(); pollIfBusy(); toast("Ajuste salvo. Recalculando esta data…"); }
  catch (e) { alErr(e.message); }
};
$("alUndo").onclick = async () => {
  const f = curFlight(); if (!f) return;
  try { await API.del(`/api/voos/${f.id}/alinhamento`); S.al = null; await refreshTrial(); renderAlinhar(); pollIfBusy(); }
  catch (e) { alErr(e.message); }
};
$("alBtn").onclick = async () => {
  const ref = +$("alRef").value; if (!ref) return;
  S.trial.ajustes = { ...(S.trial.ajustes || {}), voo_ref: ref }; await flushSave(); S.al = null;
  const el = $("alStatus"); el.hidden = false; el.classList.remove("warn"); el.textContent = "Procurando as mesmas feições nas outras datas e alinhando…";
  try {
    const r = await API.post(`/api/ensaios/${S.trial.id}/alinhar`, { ref });
    await refreshTrial(); S.alAguarda = r.voos; pollIfBusy();
  } catch (e) { alErr(e.message); }
};
function alResumo() {
  if (!S.alAguarda || S.flights.some(f => f.status === "preparando")) return;
  const fl = S.flights.filter(f => S.alAguarda.includes(f.id)); S.alAguarda = null;
  const av = fl.filter(f => (f.alinhamento || {}).aviso), ok = fl.length - av.length, el = $("alStatus");
  el.hidden = false; el.classList.toggle("warn", !!av.length);
  el.textContent = `${ok} de ${fl.length} data(s) alinhada(s) com a referência.` + (av.length ? ` Não consegui com segurança: ${av.map(vooLabel).join(", ")}. Confira essas à mão com as setas.` : " Confira trocando a data abaixo e usando a transparência.");
}
/* ---------------------------------------------------------------- pontos de controle */
// S.pcModo: {tipo: "ref"} marca pontos novos na referência; {tipo: "data", fila: [ids], i} marca onde estão nesta data
// S.pcCliques: {voo: {ponto: [lon, lat]}}
const pcs = () => (S.trial.ajustes || {}).pontos_controle || [];
const pcLL = (f, q) => { const [w, s, e, n] = f.limites; return [w + q[0] / f.previa_w * (e - w), n - q[1] / f.previa_h * (n - s)]; };
const pcPix = (f, ll) => { const [w, s, e, n] = f.limites; return [(ll[0] - w) / (e - w) * f.previa_w, (n - ll[1]) / (n - s) * f.previa_h]; };
function pcBadge() {
  const b = $("modeBadge"), m = S.pcModo; if (!m) { if (!S.pick) b.hidden = true; cv.classList.toggle("pick", !!S.pick); return; }
  b.hidden = false; cv.classList.add("pick");
  b.textContent = m.tipo === "ref" ? "Clique num ponto fixo da imagem para criar um ponto de controle (Esc termina)"
    : `Clique onde está o ponto ${(pcs().find(p => p.id === m.fila[m.i]) || {}).nome} nesta data (${m.i + 1}/${m.fila.length}) · Esc termina`;
}
function pcSetModo(m) { S.pcModo = m; if (m) setPick(null); pcBadge(); renderPC(); draw(); }
function renderPC() {
  if (!S.trial) return;
  const geo = alGeo(), f = curFlight(), box = $("pcBox"); box.hidden = !geo.length;
  if (box.hidden || !f) return;
  const ref = alRefId(), cl = (S.pcCliques || {})[f.id] || {}, ehRef = f.id === ref, a = f.alinhamento || {};
  $("pcList").innerHTML = pcs().length ? `<table class="pc-t"><tbody>${pcs().map(p => `<tr><td><b>${esc(p.nome)}</b></td><td>${p.medido ? "medido no campo" : "da referência"}</td><td>${cl[p.id] ? "✔ marcado" : ""}</td><td><button class="btn" data-pcdel="${esc(p.id)}" aria-label="Apagar ${esc(p.nome)}">✕</button></td></tr>`).join("")}</tbody></table>`
    : '<p class="hint">Nenhum ponto ainda.</p>';
  const usaveis = pcs().filter(p => !ehRef || p.medido), n = usaveis.filter(p => cl[p.id]).length;
  let info = ehRef ? "Esta é a data de referência: só os pontos medidos no campo corrigem esta data." : "";
  if (a.pontos) info += `${info ? " " : ""}Última correção por ${a.pontos.n} ponto(s): erro médio de ${fmt(a.pontos.rmse_m * 100, 0)} cm nos pontos.`;
  if (a.giro_graus != null) info += ` Giro total ${fmt(a.giro_graus, 2)}°, escala ${fmt(a.escala, 4)}.`;
  $("pcInfo").textContent = info;
  const busy = S.flights.some(x => x.status === "preparando");
  $("pcMark").disabled = !usaveis.length || busy || !f.limites; $("pcMark").textContent = S.pcModo && S.pcModo.tipo === "data" ? "Parar de marcar" : "Marcar os pontos nesta data";
  $("pcAddRef").textContent = S.pcModo && S.pcModo.tipo === "ref" ? "Parar de marcar" : "+ Marcar ponto na referência";
  $("pcApply").disabled = !n || busy; $("pcApply").textContent = n ? `Corrigir com ${n} ponto(s)` : "Corrigir com os pontos";
  $("pcClear").hidden = !Object.keys(cl).length;
}
function pcClick(f, p) {
  const m = S.pcModo; if (!m || !f.limites) return false;
  const ll = pcLL(f, unscr(p));
  if (m.tipo === "ref") {
    if (f.id !== alRefId()) { toast("Abra a data de referência para criar pontos nela."); return true; }
    const n = pcs().length + 1, id = "p" + Date.now().toString(36);
    S.trial.ajustes = { ...(S.trial.ajustes || {}), pontos_controle: [...pcs(), { id, nome: "P" + n, lon: ll[0], lat: ll[1], medido: false }] };
    save(); renderPC(); draw(); return true;
  }
  S.pcCliques = S.pcCliques || {}; (S.pcCliques[f.id] = S.pcCliques[f.id] || {})[m.fila[m.i]] = ll;
  m.i++; if (m.i >= m.fila.length) S.pcModo = null;
  pcBadge(); renderPC(); draw(); return true;
}
function pcDraw(f) {
  if (S.step !== "croqui" || !f.limites || !pcs().length) return;
  const cl = (S.pcCliques || {})[f.id] || {};
  ctx.font = '600 12px "IBM Plex Sans",Inter,system-ui,sans-serif'; ctx.textAlign = "left"; ctx.textBaseline = "bottom";
  for (const p of pcs()) {
    const t = scr(pcPix(f, [p.lon, p.lat]));
    if (cl[p.id]) { const c = scr(pcPix(f, cl[p.id])); ctx.strokeStyle = "#4fc3f7"; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(c[0], c[1]); ctx.lineTo(t[0], t[1]); ctx.stroke(); ctx.beginPath(); ctx.arc(c[0], c[1], 6, 0, 7); ctx.fillStyle = "#4fc3f7"; ctx.fill(); }
    ctx.strokeStyle = p.medido ? "#ff6d6d" : "#ffd54a"; ctx.lineWidth = 2.5; ctx.beginPath(); ctx.moveTo(t[0] - 9, t[1]); ctx.lineTo(t[0] + 9, t[1]); ctx.moveTo(t[0], t[1] - 9); ctx.lineTo(t[0], t[1] + 9); ctx.stroke();
    ctx.lineWidth = 3; ctx.strokeStyle = "rgba(0,0,0,.6)"; ctx.fillStyle = "#fff"; ctx.strokeText(p.nome, t[0] + 8, t[1] - 6); ctx.fillText(p.nome, t[0] + 8, t[1] - 6);
  }
}
$("pcAddRef").onclick = () => { if (S.pcModo && S.pcModo.tipo === "ref") return pcSetModo(null); const r = S.flights.find(f => f.id === alRefId()); if (r && S.cur !== r.id) { S.cur = r.id; S.al = null; renderDateRadios(); renderAlinhar(); } pcSetModo({ tipo: "ref" }); };
$("pcAddMed").onclick = () => { $("pcMedBox").hidden = !$("pcMedBox").hidden; };
$("pcMedOk").onclick = () => {
  const lat = num($("pcLat").value), lon = num($("pcLon").value);
  if (lat == null || lon == null || Math.abs(lat) > 90 || Math.abs(lon) > 180) { toast("Confira a latitude e a longitude (graus decimais)."); return; }
  const nome = $("pcNome").value.trim() || "M" + (pcs().filter(p => p.medido).length + 1);
  S.trial.ajustes = { ...(S.trial.ajustes || {}), pontos_controle: [...pcs(), { id: "m" + Date.now().toString(36), nome, lon, lat, medido: true }] };
  $("pcNome").value = $("pcLat").value = $("pcLon").value = ""; $("pcMedBox").hidden = true; save(); renderPC(); draw();
};
$("pcList").addEventListener("click", e => {
  const b = e.target.closest("[data-pcdel]"); if (!b) return;
  S.trial.ajustes = { ...(S.trial.ajustes || {}), pontos_controle: pcs().filter(p => p.id !== b.dataset.pcdel) };
  for (const c of Object.values(S.pcCliques || {})) delete c[b.dataset.pcdel];
  save(); renderPC(); draw();
});
$("pcMark").onclick = () => {
  if (S.pcModo && S.pcModo.tipo === "data") return pcSetModo(null);
  const f = curFlight(); if (!f) return; const ehRef = f.id === alRefId();
  const fila = pcs().filter(p => !ehRef || p.medido).map(p => p.id); if (!fila.length) return;
  S.al = null; pcSetModo({ tipo: "data", fila, i: 0 });
};
$("pcClear").onclick = () => { const f = curFlight(); if (f && S.pcCliques) delete S.pcCliques[f.id]; renderPC(); draw(); };
$("pcApply").onclick = async () => {
  const f = curFlight(), cl = f && (S.pcCliques || {})[f.id]; if (!cl) return;
  await flushSave(); pcSetModo(null);
  const el = $("pcStatus"); el.hidden = false; el.classList.remove("warn");
  try {
    const r = await API.post(`/api/voos/${f.id}/pontos`, { pontos: cl, modelo: $("pcModelo").value });
    delete S.pcCliques[f.id];
    el.textContent = `Corrigindo: ${r.modelo === "desloc" ? "deslocamento" : r.modelo === "afim" ? "deslocamento, giro, escala e deformação" : "deslocamento, giro e escala"}, giro ${fmt(r.giro_graus, 2)}°, escala ${fmt(r.escala, 4)}, erro médio de ${fmt(r.rmse_m * 100, 0)} cm nos pontos.` + (r.referencia ? " O croqui vai junto com a referência; depois alinhe as outras datas de novo." : "");
    if (r.referencia) S.pcRecarregar = true;
    await refreshTrial(); renderPC(); pollIfBusy();
  } catch (e) { el.classList.add("warn"); el.textContent = e.message; }
};
async function pcRecarregar() {
  if (!S.pcRecarregar || S.flights.some(f => f.status === "preparando")) return;
  S.pcRecarregar = false; const t = await API.get("/api/ensaios/" + S.trial.id);
  S.trial.croqui = t.croqui; S.trial.ajustes = t.ajustes; fillCroq(); renderPC(); draw();
}
document.addEventListener("keydown", e => { if (e.key === "Escape" && S.pcModo) pcSetModo(null); });
/* ---------------------------------------------------------------- comparador de datas (cortina) */
S.cortina = .5;
function cmpFlight(f) {
  if (S.step !== "mapa" || !$("cmpChk").checked || !f) return null;
  const b = S.flights.find(x => x.id === +$("cmpSel").value);
  return b && b.id !== f.id && b.limites && f.limites && S.bmp[b.id] ? b : null;
}
const cmpX = () => S.cortina * cv.width / DPR;
function sideFlight(p) { const f = curFlight(), b = cmpFlight(f); return b && p[0] > cmpX() ? b : f; }
function cmpDrawImg(f, b) {
  const X = cmpX(), [W, Sx, E, N] = f.limites, px = (lon, lat) => [(lon - W) / (E - W) * f.previa_w, (N - lat) / (N - Sx) * f.previa_h];
  const [w, s, e, n] = b.limites, a = scr(px(w, n)), c = scr(px(e, s));
  ctx.save(); ctx.beginPath(); ctx.rect(X, 0, cv.width / DPR - X, cv.height / DPR); ctx.clip();
  ctx.fillStyle = "#1b1f1c"; ctx.fillRect(X, 0, cv.width / DPR - X, cv.height / DPR);
  ctx.drawImage(S.bmp[b.id], a[0], a[1], c[0] - a[0], c[1] - a[1]); ctx.restore();
}
function cmpDrawLine(f, b, X) {
  const H = cv.height / DPR, W = cv.width / DPR;
  ctx.strokeStyle = "#fff"; ctx.lineWidth = 3; ctx.beginPath(); ctx.moveTo(X, 0); ctx.lineTo(X, H); ctx.stroke();
  ctx.beginPath(); ctx.arc(X, H / 2, 15, 0, 7); ctx.fillStyle = "#fff"; ctx.fill(); ctx.strokeStyle = "rgba(0,0,0,.35)"; ctx.lineWidth = 1; ctx.stroke();
  ctx.fillStyle = "#2d5a27"; ctx.font = '700 14px "IBM Plex Sans",Inter,system-ui,sans-serif'; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText("⟷", X, H / 2 + 1);
  ctx.font = '600 12.5px "IBM Plex Sans",Inter,system-ui,sans-serif'; ctx.textBaseline = "top";
  const tag = (t, x, al) => { const w = ctx.measureText(t).width + 14; const x0 = al === "right" ? x - w : x; ctx.fillStyle = "rgba(0,0,0,.6)"; ctx.fillRect(x0, 54, w, 22); ctx.fillStyle = "#fff"; ctx.textAlign = "left"; ctx.fillText(t, x0 + 7, 59); };
  if (X > 90) tag(vooLabel(f), X - 8, "right");
  if (W - X > 90) tag(vooLabel(b), X + 8, "left");
}
function renderCmp() {
  const r = readyFlights(), el = $("cmpSel"), cur = S.cur, v = +el.value;
  const h = r.filter(f => f.limites).map(f => `<option value="${f.id}">${esc(vooLabel(f))}</option>`).join("");
  if (el.dataset.h !== h) { el.innerHTML = h; el.dataset.h = h; }
  const ok = r.filter(f => f.limites).length >= 2; $("cmpChk").disabled = !ok; $("cmpChk").parentElement.hidden = !ok;
  if (!v || v === cur || !r.some(f => f.id === v)) { const o = r.filter(f => f.limites && f.id !== cur); const nxt = o.find(f => (f.data_voo || "") > ((curFlight() || {}).data_voo || "")) || o[o.length - 1]; if (nxt) el.value = nxt.id; }
  $("cmpBox").hidden = !$("cmpChk").checked || !ok;
}
$("cmpChk").onchange = () => { renderCmp(); hideTip(); draw(); };
$("cmpSel").onchange = () => { hideTip(); draw(); };
function renderDateRadios() {
  const r = readyFlights();
  $("dateRadios").innerHTML = r.map(f => `<label class="chk"><input type="radio" name="dt" value="${f.id}" ${f.id === S.cur ? "checked" : ""}> ${esc(vooLabel(f))}</label>`).join("") || '<p class="hint">Sem voos prontos.</p>';
}
$("dateRadios").addEventListener("change", e => { S.cur = +e.target.value; S.al = null; hideTip(); renderAlinhar(); renderPC(); renderCmp(); draw(); });
const setDesc = () => $("idxDesc").textContent = (IDX[curIdx()] || IDX.CC).desc;
$("idxSel").onchange = () => { setDesc(); hideTip(); draw(); };
["lyTrt", "lyPlotId", "lyPlot", "lyGrid", "lyMask"].forEach(id => $(id).onchange = draw);

/* ---------------------------------------------------------------- avaliações de campo */
const CV = {
  TCH: ["Toneladas de cana por hectare", "t/ha", 1], ATR: ["Açúcar total recuperável", "kg/t", 1], TAH: ["Toneladas de açúcar por hectare", "t/ha", 2], TCH_EST: ["TCH estimado (biometria)", "t/ha", 1],
  POL: ["Pol da cana", "%", 2], BRIX: ["Brix", "%", 2], FIBRA: ["Fibra", "%", 2], AR: ["Açúcares redutores", "%", 2], PUREZA: ["Pureza", "%", 1],
  BAGACO: ["Bagaço", "t/ha", 1], PALHA: ["Palha", "t/ha", 1], ENERGIA: ["Energia (cogeração)", "MWh/ha", 1],
  COMPR: ["Comprimento do colmo", "cm", 1], DIAM: ["Diâmetro do colmo", "cm", 2], PERF: ["Número de perfilhos", "nº", 1], COLMOS: ["Colmos por metro", "colmos/m", 1], ALT_CAMPO: ["Altura medida no campo", "cm", 1],
  SEV: ["Severidade de doença", "%", 1], SEV_F1: ["Severidade na folha +1", "%", 1], SEV_F2: ["Severidade na folha +2", "%", 1], SEV_F3: ["Severidade na folha +3", "%", 1], SEV_G: ["Severidade geral (folha +3)", "%", 1], NOTA: ["Nota de severidade", "nota", 1], INC: ["Incidência de doença", "%", 1],
};
// doenças: menor é melhor; a doença avaliada e a escala ficam guardadas na avaliação
const DOENCA = ["SEV", "SEV_F1", "SEV_F2", "SEV_F3", "SEV_G", "NOTA", "INC"], DOENCAS = ["Estria vermelha", "Ferrugem marrom", "Ferrugem alaranjada", "Mancha parda", "Mancha anelar", "Carvão", "Escaldadura", "Podridão vermelha"];
const ESCALAS = { SEV: "% de área foliar com lesão (0 a 100)", NOTA: "nota 1 a 9 (1 = sem sintoma, 9 = máxima)", INC: "% de plantas ou folhas com sintoma" };
for (const k of ["SEV_F1", "SEV_F2", "SEV_F3", "SEV_G"]) ESCALAS[k] = ESCALAS.SEV;
const CVN = { SEV: "Severidade", SEV_F1: "Severidade folha +1", SEV_F2: "Severidade folha +2", SEV_F3: "Severidade folha +3", SEV_G: "Severidade geral folha +3", NOTA: "Nota de doença", INC: "Incidência", BAGACO: "Bagaço", COMPR: "Comprimento", DIAM: "Diâmetro", ALT_CAMPO: "Altura", COLMOS: "Colmos/m", TCH_EST: "TCH estimado", ENERGIA: "Energia", PERF: "Perfilhos", PUREZA: "Pureza", FIBRA: "Fibra", BRIX: "Brix", POL: "Pol" };
const cvName = k => CVN[k] || k;
// os índices de campo entram no mesmo catálogo usado pelos gráficos e tabelas
for (const [k, [l, u, d]] of Object.entries(CV)) IDX[k] = { l: ["TCH", "ATR", "TAH", "AR"].includes(k) ? `${l} (${k})` : l, u, d, campo: true, inv: DOENCA.includes(k), desc: k === "TAH" ? "TCH × ATR / 1000." : k === "TCH_EST" ? "Diâmetro² × colmos/m × altura × 0,007854 / espaçamento (Landell & Silva, 1995)." : DOENCA.includes(k) ? "Avaliado no campo. Quanto menor, melhor." : "Medido no campo." };
const avVars = a => { const v = [...(a.vars || [])]; if (v.includes("TCH") && v.includes("ATR") && !v.includes("TAH")) v.push("TAH");
  if (["COLMOS", "ALT_CAMPO", "DIAM"].every(k => v.includes(k)) && !v.includes("TCH_EST")) v.push("TCH_EST"); return v; };
// calculadas: TAH = TCH × ATR / 1000; TCH estimado pela biometria (Landell & Silva, 1995) = D² × colmos/m × H × 0,007854 / espaçamento (D e H em cm)
const CALC = ["TAH", "TCH_EST"];
function espacamento() { const n = String((S.trial.ficha || {}).espacamento || "").replace(/,/g, ".").match(/\d+(?:\.\d+)?/g) || []; const v = n.map(Number).filter(x => x >= .3 && x <= 3); return v.length ? v.reduce((a, b) => a + b) / v.length : 1.5; }
const num = v => { if (v == null || String(v).trim() === "") return null; const x = +String(v).replace(",", "."); return isFinite(x) ? x : null; };
function avVal(a, pid, k) {
  const r = (a.valores || {})[pid] || {};
  if (k === "TAH" && num(r.TAH) == null) { const t = num(r.TCH), at = num(r.ATR); return t != null && at != null ? t * at / 1000 : null; }
  if (k === "TCH_EST" && num(r.TCH_EST) == null) { const c = num(r.COLMOS), h = num(r.ALT_CAMPO), d = num(r.DIAM); return c != null && h != null && d != null ? d * d * c * h * 0.007854 / espacamento() : null; }
  return num(r[k]);
}
let curAv = null;
function renderCampo() {
  const T = S.trial; T.campo = T.campo || [];
  if (!T.campo.find(a => a.id === curAv)) curAv = T.campo.length ? T.campo[T.campo.length - 1].id : null;
  $("avTabs").innerHTML = T.campo.map(a => `<button class="btn ${a.id === curAv ? "primary" : ""}" data-av="${a.id}">${esc(a.rotulo || "Avaliação")}</button>`).join("") + `<button class="btn" id="avNew">+ Nova avaliação</button>`;
  $("avTabs").querySelectorAll("[data-av]").forEach(b => b.onclick = () => { curAv = b.dataset.av; renderCampo(); });
  $("avNew").onclick = () => { const n = T.campo.length + 1, prev = T.campo[T.campo.length - 1]; T.campo.push({ id: "a" + Date.now().toString(36), rotulo: `${n}ª avaliação`, data: "", vars: prev ? [...prev.vars] : ["TCH", "ATR"], valores: {} }); curAv = T.campo[T.campo.length - 1].id; save(); renderCampo(); markDone(); };
  const a = T.campo.find(x => x.id === curAv), body = $("avBody");
  if (!a) { body.innerHTML = '<div class="card"><b>Nenhuma avaliação de campo ainda.</b><p class="hint">Arraste a planilha .xls do sistema para esta tela, ou clique em “+ Nova avaliação” para digitar ou colar do Excel os valores de TCH, ATR e outras medidas por parcela.</p></div>'; return; }
  const pp = parsedPlots().plots.slice().sort((x, y) => (+x.trt?.code || 0) - (+y.trt?.code || 0) || String(x.bloco || "").localeCompare(String(y.bloco || "")) || x.id.localeCompare(y.id));
  if (!pp.length) { body.innerHTML = '<div class="card">Preencha a identificação das parcelas no Croqui antes de lançar as avaliações.</div>'; return; }
  const vs = avVars(a);
  body.innerHTML = `<div class="card"><div class="row3" style="align-items:end">
      <div class="field"><label for="avRot">Nome da avaliação</label><input type="text" id="avRot" value="${esc(a.rotulo || "")}"></div>
      <div class="field"><label for="avData">Data</label><input type="date" id="avData" value="${esc(a.data || "")}"></div>
      <div class="btns" style="margin:0"><button class="btn" id="avPaste">Colar do Excel</button><button class="btn" id="avDel" style="color:var(--neg)">Excluir avaliação</button></div></div>
    <div class="field"><label>Variáveis medidas</label><div class="chips">${Object.keys(CV).filter(k => !CALC.includes(k)).map(k => `<label class="chk chip"><input type="checkbox" data-v="${k}" ${a.vars.includes(k) ? "checked" : ""}> ${cvName(k)}</label>`).join("")}</div></div>
    ${a.vars.some(k => DOENCA.includes(k)) ? `<div class="row3" style="align-items:end"><div class="field"><label for="avDoenca">Doença avaliada</label><input type="text" id="avDoenca" list="avDoencaL" placeholder="Ex.: Estria vermelha" value="${esc(a.doenca || "")}"><datalist id="avDoencaL">${DOENCAS.map(d => `<option value="${d}">`).join("")}</datalist></div>
      <div class="field" style="grid-column:span 2"><label for="avEscala">Escala usada</label><input type="text" id="avEscala" placeholder="${esc(a.vars.filter(k => DOENCA.includes(k)).map(k => ESCALAS[k]).join("; "))}" value="${esc(a.escala || "")}"></div></div>
      <p class="hint" style="font-size:12px;margin-top:0">Para calibrar o drone, avalie parcelas inteiras (a mesma área que o drone vê) e inclua das sadias às mais doentes. Use sempre a mesma escala e o mesmo avaliador. A análise em Resultados trata severidade, nota e incidência como “quanto menor, melhor”.</p>` : ""}
    <div id="avPasteBox" hidden><p class="hint">Cole a planilha com a 1ª linha de títulos: a coluna da parcela (ex.: 1A ou como está no croqui) e as colunas das variáveis (TCH, ATR, Pol…).</p><textarea id="avPasteTxt" placeholder="Parcela&#9;TCH&#9;ATR&#10;1A&#9;98,5&#9;132,1"></textarea><div class="btns"><button class="btn primary" id="avPasteOk">Aplicar</button></div><div class="status" id="avPasteMsg" hidden></div></div>
  </div>
  <div class="tw"><table class="res ed-grid"><thead><tr><th>Parcela</th><th>Tratamento</th><th>Bloco</th>${vs.map(k => `<th>${cvName(k)}${CV[k] ? ` (${CV[k][1]})` : ""}</th>`).join("")}</tr></thead><tbody>
  ${pp.map(p => `<tr><td class="pid"><b>${esc(p.id)}</b><span>${p.trt ? esc((p.trt.sigla || p.trt.code) + " · " + (p.trt.nome || "")) : ""}${p.bloco ? " · bloco " + esc(p.bloco) : ""}</span></td><td class="trt" style="text-align:left">${p.trt ? esc((p.trt.sigla || p.trt.code) + " · " + (p.trt.nome || "")) : "–"}</td><td class="blo">${esc(p.bloco || "")}</td>${vs.map(k => CALC.includes(k) && !a.vars.includes(k) ? `<td class="calc" data-l="${esc(cvName(k))}${CV[k] ? ` (${esc(CV[k][1])})` : ""}" data-calc="${esc(p.id)}" data-ck="${k}">${fmt(avVal(a, p.id, k), CV[k][2]) ?? "–"}</td>` : `<td data-l="${esc(cvName(k))}${CV[k] ? ` (${esc(CV[k][1])})` : ""}"><input type="text" inputmode="decimal" enterkeyhint="next" autocomplete="off" data-p="${esc(p.id)}" data-k="${k}" value="${esc((a.valores[p.id] || {})[k] ?? "")}"></td>`).join("")}</tr>`).join("")}
  </tbody></table></div><p class="hint" style="font-size:12px">Use vírgula ou ponto. Tudo é salvo automaticamente.${vs.includes("TCH_EST") ? ` TCH estimado = diâmetro² × colmos/m × altura × 0,007854 / espaçamento (Landell &amp; Silva, 1995), com diâmetro e altura em cm e espaçamento de ${fmt(espacamento(), 2)} m${(S.trial.ficha || {}).espacamento ? " (da ficha do ensaio)" : " (padrão; ajuste em Ensaio › Ficha)"}. Meça a altura até a última folha com colarinho visível (TVD).` : ""}</p>`;
  $("avRot").oninput = e => { a.rotulo = e.target.value; save(); $("avTabs").querySelector(`[data-av="${a.id}"]`).textContent = a.rotulo || "Avaliação"; };
  $("avData").onchange = e => { a.data = e.target.value; save(); };
  if ($("avDoenca")) { $("avDoenca").oninput = e => { a.doenca = e.target.value; save(); }; $("avEscala").oninput = e => { a.escala = e.target.value; save(); }; }
  body.querySelectorAll("[data-v]").forEach(c => c.onchange = () => { a.vars = Object.keys(CV).filter(k => !CALC.includes(k) && body.querySelector(`[data-v="${k}"]`).checked); save(); renderCampo(); });
  body.querySelectorAll("input[data-p]").forEach(inp => {
    inp.oninput = () => { const r = a.valores[inp.dataset.p] = a.valores[inp.dataset.p] || {}; r[inp.dataset.k] = inp.value.trim(); save(); markDone();
      body.querySelectorAll(`[data-calc="${CSS.escape(inp.dataset.p)}"]`).forEach(td => { const v = avVal(a, inp.dataset.p, td.dataset.ck); td.textContent = v == null ? "–" : fmt(v, CV[td.dataset.ck][2]); }); };
    inp.onkeydown = e => { if (e.key === "Enter" || e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); const all = [...body.querySelectorAll(`input[data-k="${inp.dataset.k}"]`)], i = all.indexOf(inp) + (e.key === "ArrowUp" ? -1 : 1); if (all[i]) all[i].focus(); } };
  });
  $("avPaste").onclick = () => { $("avPasteBox").hidden = !$("avPasteBox").hidden; };
  $("avPasteOk").onclick = () => { const m = pasteCampo(a, $("avPasteTxt").value, pp); $("avPasteMsg").hidden = false; $("avPasteMsg").textContent = m; save(); markDone(); setTimeout(renderCampo, 1200); };
  $("avDel").onclick = () => { if ($("avDel").dataset.sure !== "1") { $("avDel").dataset.sure = "1"; $("avDel").textContent = "Confirmar exclusão"; return; } T.campo = T.campo.filter(x => x !== a); curAv = null; save(); renderCampo(); markDone(); };
}
/* resumo da planilha lida: usado na tela Campo e na atualização pelo Caderno */
function sisResumo(lida) {
  const T = S.trial, ja = new Set((T.campo || []).map(a => (a.rotulo || "") + "|" + (a.data || "")));
  const lin = lida.avaliacoes.map(a => `<tr><td>${esc(a.rotulo)}</td><td>${a.data ? esc(a.data.split("-").reverse().join("/")) : "–"}</td><td>${esc(a.vars.map(cvName).join(", "))}</td><td class="n">${Object.keys(a.valores).length}</td><td>${ja.has(a.rotulo + "|" + a.data) ? "substitui a que já existe" : "nova"}</td></tr>`).join("");
  let h = `<b>Planilha do sistema: ${lida.avaliacoes.length} avaliação(ões)</b><p class="hint" style="margin:4px 0 8px">Vai a média de cada parcela (das amostras) em cada data. Repetição 1 = bloco A, 2 = B…</p>
    <div class="tw"><table class="res"><thead><tr><th>Avaliação</th><th>Data</th><th>Variáveis</th><th class="n">Parcelas</th><th></th></tr></thead><tbody>${lin}</tbody></table></div>`;
  if (lida.fora.length) h += `<div class="aviso">Parcelas da planilha que não estão no croqui (ficaram de fora): ${esc(lida.fora.slice(0, 12).join(", "))}${lida.fora.length > 12 ? "…" : ""}.</div>`;
  if (lida.ignoradas.length) h += `<div class="aviso">Variáveis que o app ainda não tem e não foram importadas: ${esc(lida.ignoradas.join("; "))}.</div>`;
  if ((lida.avisos || []).length) h += `<div class="aviso"><b>Confira na ficha de campo antes de importar (${lida.avisos.length})</b><ul style="margin:6px 0 0;padding-left:18px">${lida.avisos.map(x => `<li>${esc(x)}</li>`).join("")}</ul><p style="margin:6px 0 0">O app não muda nenhum valor. Se for erro de digitação, corrija no sistema e exporte de novo.</p></div>`;
  if ((lida.repetidas || []).length) h += `<div class="aviso">O croqui repete o tratamento no mesmo bloco, então estes valores ficaram de fora: ${esc(lida.repetidas.slice(0, 12).join(", "))}${lida.repetidas.length > 12 ? "…" : ""}. Escreva as parcelas com tratamento + bloco (ex.: 1A, 1B).</div>`;
  return h;
}
/* avaliações da planilha entram na lista: mesma avaliação e data recebem os valores novos; o resto fica */
function campoJunta(campo, avaliacoes, soVazias = false) {
  const L = structuredClone(campo || []);
  avaliacoes.forEach((n, i) => {
    const old = L.find(a => a.rotulo === n.rotulo && (a.data || "") === (n.data || ""));
    if (old) { old.vars = [...new Set([...(old.vars || []), ...n.vars])]; old.valores = old.valores || {}; Object.entries(n.valores).forEach(([p, v]) => old.valores[p] = soVazias && old.origem !== "sistema" ? { ...v, ...Object.fromEntries(Object.entries(old.valores[p] || {}).filter(([, y]) => y != null && y !== "")) } : { ...(old.valores[p] || {}), ...v }); }
    else L.push({ id: "a" + Date.now().toString(36) + i, rotulo: n.rotulo, data: n.data, vars: n.vars, valores: n.valores, origem: "sistema" });
  });
  L.sort((x, y) => (x.data || "9").localeCompare(y.data || "9"));
  return L;
}
/* importar avaliações da planilha do sistema de ensaios (.xls com os valores por parcela) */
let avSis = null, avSisSeq = 0;
const avSisErro = m => { avSisSeq++; avSis = null; $("avSis").hidden = false; $("avSis").innerHTML = `<p class="err" style="margin:0">${esc(m)}</p>`; };
$("avDrop").onclick = () => { $("avSisFile").value = ""; $("avSisFile").click(); };
$("avDrop").onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("avDrop").click(); } };
// com a tela Campo aberta, o arquivo pode ser solto em qualquer ponto da janela
const avSolta = e => $("campoView").getClientRects().length && e.dataTransfer?.types.includes("Files") && !document.querySelector("dialog[open]");
document.addEventListener("dragover", e => { if (avSolta(e)) { e.preventDefault(); $("avDrop").classList.add("over"); } });
document.addEventListener("dragleave", e => { if (!e.relatedTarget) $("avDrop").classList.remove("over"); });
document.addEventListener("drop", e => {
  $("avDrop").classList.remove("over");
  if (!avSolta(e)) return;
  e.preventDefault();
  const fs = e.dataTransfer.files;
  if (fs.length !== 1) return avSisErro("Solte uma planilha por vez.");
  if (!/\.(xls|html?)$/i.test(fs[0].name)) return avSisErro(`“${fs[0].name}” não é a planilha .xls exportada do sistema.`);
  $("avSisFile").files = fs; $("avSisFile").onchange();
});
$("avSisFile").onchange = async () => {
  const f = $("avSisFile").files[0]; if (!f) return;
  const seq = ++avSisSeq, tid = S.trial.id;
  const box = $("avSis"); box.hidden = false; box.innerHTML = '<p class="hint" style="margin:0">Lendo a planilha…</p>'; avSis = null;
  try {
    await flushSave();
    const fd = new FormData(); fd.append("planilha", f);
    const lida = await API.upload(`/api/ensaios/${tid}/campo/sistema`, fd);
    if (seq !== avSisSeq) return; // outra planilha foi solta enquanto esta era lida
    if (S.trial?.id !== tid) { box.hidden = true; return; }
    avSis = lida;
    let h = sisResumo(avSis);
    h += `<div class="btns"><button class="btn primary" id="avSisOk">Importar</button><button class="btn" id="avSisNo">Cancelar</button></div>`;
    box.innerHTML = h;
    $("avSisNo").onclick = () => { box.hidden = true; avSis = null; };
    $("avSisOk").onclick = () => {
      const T = S.trial; T.campo = T.campo || [];
      T.campo = campoJunta(T.campo, avSis.avaliacoes);
      curAv = T.campo.length ? T.campo[T.campo.length - 1].id : null;
      { const fd = new FormData(); fd.append("planilha", f); API.upload(`/api/ensaios/${tid}/planilha`, fd).catch(() => { }); }
      box.hidden = true; toast(`${avSis.avaliacoes.length} avaliação(ões) importadas`); avSis = null; save(); renderCampo(); markDone();
    };
  } catch (e) { if (seq === avSisSeq) box.innerHTML = `<p class="err" style="margin:0">${esc(e.message)}</p>`; }
};
function pasteCampo(a, txt, pp) {
  const lines = txt.split(/\r?\n/).filter(l => l.trim()); if (lines.length < 2) return "Cole a linha de títulos e pelo menos uma linha de valores.";
  const sep = lines[0].includes("\t") ? "\t" : lines[0].includes(";") ? ";" : ",";
  const head = lines[0].split(sep).map(h => h.trim().toUpperCase().normalize("NFD").replace(/[\u0300-\u036f]/g, ""));
  const alias = { SEVERIDADE: "SEV", "SEVERIDADE%": "SEV", INCIDENCIA: "INC", "INCIDENCIA%": "INC", NOTADEDOENCA: "NOTA", NOTADESEVERIDADE: "NOTA", BAGACO: "BAGACO", COMPRIMENTO: "COMPR", DIAMETRO: "DIAM", ALTURA: "ALT_CAMPO", PERFILHOS: "PERF", ENERGIA: "ENERGIA", "POL%": "POL", "FIBRA%": "FIBRA" };
  const keys = head.map(h => { const x = h.replace(/\s*\(.*\)$/, "").replace(/\s+/g, ""); return CV[x] ? x : alias[x] || null; });
  const pc = head.findIndex(h => /PARCELA|PLOT|^ID$/.test(h)); const idc = pc >= 0 ? pc : 0;
  const byId = {}; pp.forEach(p => { byId[p.id.toUpperCase()] = p.id; });
  let ok = 0, miss = []; const novos = new Set();
  for (const l of lines.slice(1)) {
    const c = l.split(sep), pid = byId[(c[idc] || "").trim().toUpperCase()]; if (!pid) { miss.push((c[idc] || "").trim()); continue; }
    const r = a.valores[pid] = a.valores[pid] || {};
    keys.forEach((k, i) => { if (k && i !== idc && c[i] != null && c[i].trim() !== "") { r[k] = c[i].trim(); novos.add(k); } }); ok++;
  }
  novos.forEach(k => { if (k !== "TAH" && !a.vars.includes(k)) a.vars.push(k); });
  return `${ok} parcela(s) preenchidas` + (novos.size ? ` (${[...novos].join(", ")})` : "") + (miss.length ? `. Não encontrei no croqui: ${miss.slice(0, 6).join(", ")}${miss.length > 6 ? "…" : ""}.` : ".");
}

/* ---------------------------------------------------------------- resultados */
const statCache = {};
const TESTE = { tukey: ["Tukey", "HSD"], dms: ["DMS (t)", "DMS"], bonferroni: ["Bonferroni", "dif. mínima"], duncan: ["Duncan", ""], snk: ["SNK", ""], scottknott: ["Scott-Knott", ""], dunnett: ["Dunnett", "dif. mínima vs. controle"] };
const pFmt = p => p == null ? "–" : p < 1e-4 ? "<0,0001" : fmt(p, 4);
function assumptions(A) {
  const P = A.pressupostos || {};
  const it = (nome, p, ruim) => p == null ? "" : `<span class="pill ${p >= 0.05 ? "" : "warn"}">${nome}: ${p >= 0.05 ? "ok" : ruim} (P = ${pFmt(p)})</span>`;
  const h = it("Normalidade dos resíduos (Shapiro-Wilk)", P.shapiro_P, "não normal") + it("Homogeneidade (Bartlett)", P.bartlett_P, "variâncias diferentes") + it("Homogeneidade (Levene)", P.levene_P, "variâncias diferentes");
  return h ? `<div class="assume"><b>Pressupostos da análise</b>${h}<span class="hint">CV do ensaio: ${fmt(A.CV, 2)}% ${A.CV < 10 ? "(baixo, ótima precisão)" : A.CV < 20 ? "(médio, boa precisão)" : A.CV < 30 ? "(alto)" : "(muito alto)"}. Pressupostos testados a 5%.</span></div>` : "";
}
function testeNota(A, te, alpha, inv) {
  const a = alpha * 100;
  if (A.teste === "dunnett") return `Teste de Dunnett a ${a}%: * = difere do controle; ns = não difere.`;
  const base = A.P != null && A.P >= alpha ? `F não significativo a ${a}%, então o teste de médias não separa os tratamentos. ` : "";
  return base + `Médias seguidas da mesma letra não diferem pelo teste de ${te[0]} a ${a}%.` + (A.teste === "scottknott" ? " Scott-Knott forma grupos sem sobreposição de letras." : "") + (inv ? " Para falhas, quanto menor o valor, melhor." : "");
}
const curTest = () => $("rTest").value || "tukey";
let campoRev = 0;
// fonte da análise: id do voo (número) ou "c:<id>" para uma avaliação de campo
async function getStats(fid, k, alpha) {
  const te = curTest(), cmp = typeof fid === "string" && fid.startsWith("c:");
  const key = `${S.trial.id}:${fid}:${k}:${alpha}:${te}:${cmp ? campoRev : (S.flights.find(f => f.id === fid) || {}).processado_em}`;
  if (!statCache[key]) statCache[key] = API.get(`/api/ensaios/${S.trial.id}/estatistica?${cmp ? "aval=" + encodeURIComponent(fid.slice(2)) : "voo=" + fid}&indice=${k}&alpha=${alpha}&teste=${te}`);
  return statCache[key];
}
async function renderResults() {
  const sel = $("rDate"), prev = sel.value, done = S.flights.filter(f => f.tem_resultados);
  const avs = (S.trial.campo || []).filter(a => Object.keys(a.valores || {}).length && avVars(a).length);
  sel.innerHTML = (done.length ? `<optgroup label="Voos de drone">${done.map(f => `<option value="${f.id}">${esc(f.rotulo)}</option>`).join("")}</optgroup>` : "") +
    (avs.length ? `<optgroup label="Avaliações de campo">${avs.map(a => `<option value="c:${esc(a.id)}">${esc(a.rotulo || "Avaliação")}</option>`).join("")}</optgroup>` : "");
  if (prev && [...sel.options].some(o => o.value === prev)) sel.value = prev;
  const body = $("resBody");
  if (!done.length && !avs.length) { body.innerHTML = '<div class="card"><b>Ainda não há resultados.</b><p class="hint">Vá em Mapa e clique em Processar índices, ou lance as avaliações em Campo.</p></div>'; return; }
  const cmp = sel.value.startsWith("c:"), av = cmp ? avs.find(a => "c:" + a.id === sel.value) : null;
  if (cmp) { const el = $("rIdx"), v = el.value, ks = avVars(av), hh = ks.map(x => `<option value="${x}">${IDX[x].l}</option>`).join(""); if (el.dataset.h !== hh) { el.innerHTML = hh; el.dataset.h = hh; el.value = ks.includes(v) ? v : ks[0]; } }
  else fillIdxSel("rIdx");
  const k = $("rIdx").value || "CC", te = TESTE[curTest()], alpha = +$("rAlpha").value, fid = cmp ? sel.value : +sel.value, ix = IDX[k], d = ix.d;
  body.innerHTML = '<p class="hint">Calculando…</p>';
  let A; try { A = await getStats(fid, k, alpha); } catch (e) { body.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (A.grupos.length < 2) { body.innerHTML = '<div class="card">São necessários ao menos 2 tratamentos com parcelas processadas.</div>'; return; }
  const sig = A.P != null && A.P < alpha;
  let h = `<div class="card"><div style="display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;margin-bottom:8px"><b style="font-family:var(--f-display);font-size:15px">${ix.l}${ix.u ? " (" + ix.u + ")" : ""}</b>` +
    (A.F != null ? `<span class="pill ${sig ? "sig" : ""}">${sig ? "Diferença significativa" : "Não significativo"} a ${alpha * 100}%</span><span style="color:var(--muted);font-size:12.5px">${A.delineamento} · F = ${fmt(A.F, 2)} · P = ${A.P < 1e-4 ? "<0,0001" : fmt(A.P, 4)} · CV = ${fmt(A.CV, 2)}% ${te[1] && A.dif_minima != null ? ` · ${te[1]} = ${fmt(A.dif_minima, d + 1)}` : ""}</span>` : `<span style="color:var(--muted)">Repetições insuficientes para a análise de variância.</span>`) + `</div>`;
  h += barChart(A, ix, sig || A.teste === "dunnett") + assumptions(A) + `</div>`;
  if (!cmp && ["FALHA", "FALHA_MHA", "FALHA_N", "ESTANDE"].includes(k)) {
    const fv = S.flights.find(f => f.id === fid), g = fv && fv.gsd_m ? fv.gsd_m * 100 : null;
    if (g && g > 2) h += `<div class="assume" style="margin:-4px 0 12px"><span class="pill warn">Voo com ${fmt(g, 1)} cm/px</span><span class="hint">Nesta resolução (comum a 60 m ou mais com câmera RGB), falhas curtas, abaixo de cerca de 1,5 m, podem não ser detectadas e a % de falhas tende a sair menor que a real. Para falhas, voe a 2 cm/px ou menos.</span></div>`;
  }
  const dif = diffChart(A, ix);
  if (dif) h += `<h3>Diferença em relação à testemunha</h3><div class="card"><p class="hint" style="margin-top:0">Quanto cada tratamento ficou acima ou abaixo da testemunha (${esc(A.grupos.find(g => g.ctrl).sigla || "controle")}), em ${ix.u === "%" ? "pontos percentuais (p.p.)" : ix.u || "valor do índice"} e em % da testemunha.${ix.inv ? " Neste índice, menos é melhor." : ""}</p>${dif}</div>`;
  const gcl = g => !g.ganho ? "" : (g.ganho > 0) !== !!ix.inv ? "pos" : "neg";  // em falhas e doença, menos é ganho
  h += `<h3>Médias por tratamento</h3><div class="tw"><table class="res" id="trtTable"><thead><tr><th>Tratamento</th><th>n</th><th>Média</th><th>Grupo</th><th>Desvio</th><th>Ganho s/ controle</th><th>Ganho %</th></tr></thead><tbody>` +
    A.grupos.map(g => `<tr><td>${esc((g.sigla || g.code) + " · " + (g.nome || ""))}${g.ctrl ? " <span class='pill'>controle</span>" : ""}</td><td>${g.n}</td><td>${fmt(g.media, d)}</td><td class="l">${g.letras || ""}</td><td>${fmt(g.desvio, d)}</td>
      <td class="${gcl(g)}">${g.ctrl || g.ganho == null ? "–" : (g.ganho > 0 ? "+" : "") + fmt(g.ganho, d)}</td><td class="${gcl(g)}">${g.ctrl || g.ganho_pct == null ? "–" : (g.ganho_pct > 0 ? "+" : "") + fmt(g.ganho_pct, 1) + "%"}</td></tr>`).join("") +
    `</tbody></table></div><p class="hint" style="font-size:12px">${testeNota(A, te, alpha, ix.inv)}</p>`;
  const serie = cmp ? avs.filter(a => avVars(a).includes(k)).map(a => ({ id: "c:" + a.id, rotulo: a.rotulo || "Avaliação" })) : done;
  const evo = serie.length > 1 ? await lineChart(serie, k, alpha) : "";
  if (evo) h += `<h3>Evolução entre ${cmp ? "as avaliações" : "os voos"}</h3><div class="card">${evo}</div>`;
  const evoD = serie.length > 1 && A.grupos.some(g => g.ctrl) ? await lineChart(serie, k, alpha, 0, true) : "";
  if (evoD) h += `<h3>Diferença em relação à testemunha ao longo ${cmp ? "das avaliações" : "dos voos"}</h3><div class="card"><p class="hint" style="margin-top:0">Média de cada tratamento menos a média da testemunha em cada data. Acima da linha tracejada, o tratamento superou a testemunha.</p>${evoD}</div>`;
  if (!cmp && done.length > 1) h += await closureSection(done, alpha);
  const ks0 = cmp ? avVars(av) : idxAvail(), all0 = await Promise.all(ks0.map(x => getStats(fid, x, alpha).catch(() => null)));
  const KS = ks0.filter((x, i) => all0[i] && all0[i].grupos.length), all = all0.filter(a => a && a.grupos.length);
  h += `<h3>${cmp ? "Todas as variáveis nesta avaliação" : "Todos os índices neste voo"}</h3><div class="tw"><table class="res"><thead><tr><th>Tratamento</th>${KS.map(x => `<th>${x}${IDX[x].u ? " (" + IDX[x].u + ")" : ""}</th>`).join("")}</tr></thead><tbody>` +
    S.trial.tratamentos.map(t => `<tr><td>${esc((t.sigla || t.code) + " · " + (t.nome || ""))}</td>${all.map((a, i) => { const g = a && a.grupos.find(g => g.code === t.code); return `<td>${g ? fmt(g.media, IDX[KS[i]].d) + ((a.P < alpha || a.teste === "dunnett") && g.letras ? " " + g.letras : "") : "–"}</td>`; }).join("")}</tr>`).join("") +
    `<tr class="stat"><td>P (F)</td>${all.map(a => `<td>${a && a.P != null ? (a.P < 1e-4 ? "<0,0001" : fmt(a.P, 4)) : "–"}</td>`).join("")}</tr><tr class="stat"><td>CV %</td>${all.map(a => `<td>${a && a.CV != null ? fmt(a.CV, 2) : "–"}</td>`).join("")}</tr></tbody></table></div>`;
  if (KS.length >= 2) h += `<h3>Todos os índices juntos</h3><div class="card" id="mvBox"></div>`;
  if (KS.length >= 2 && S.trial.tratamentos.length >= 3) h += `<h3>Biplot tratamento × variável</h3><div class="card" id="bpBox"></div>`;
  h += `<h3>Correção espacial <span class="pill warn" style="font-size:11px;vertical-align:middle">experimental</span></h3><div class="card" id="espBox"><p class="hint" style="margin-top:0">Separa do erro as manchas de solo e os gradientes do campo (linha × coluna do croqui) e recalcula as médias de ${esc(ix.l)}, no estilo do SpATS. Use junto com a análise normal.</p><div class="btns"><button class="btn" type="button" id="espBtn">Calcular a correção espacial</button></div></div>`;
  if (done.length && avs.length) h += `<h3>Correlação drone × campo</h3><div class="card" id="corrBox"></div>`;
  if (done.length && avs.length) h += `<h3>Calibração: estimar a nota de campo pelo drone</h3><div class="card" id="calBox"></div>`;
  if (done.length && avs.some(a => COLMOS_ALVOS.some(k => avVars(a).includes(k)))) h += `<h3>Número de colmos pelo drone</h3><div class="card" id="colBox"></div>`;
  if (done.length && avs.length) h += `<h3>Previsão de TCH pelo drone</h3><div class="card" id="prevBox"></div>`;
  if (done.length) h += `<h3>Previsão de TCH com todos os ensaios</h3><div class="card" id="pgBox"></div>`;
  if (KS.length && S.trial.tratamentos.length >= 3) h += `<h3>Herdabilidade e índice de seleção</h3><div class="card" id="selBox"></div>`;
  body.innerHTML = h;
  if (KS.length >= 2) renderMV(fid, cmp, KS, alpha);
  if (KS.length >= 2 && S.trial.tratamentos.length >= 3) renderBiplot(fid, cmp, KS, avs);
  $("espBtn").onclick = () => renderEsp(cmp ? "c" + fid.slice(2) : "v" + fid, k, alpha);
  if (done.length && avs.length) { renderCorr(done, avs); renderCal(done, avs); renderColmos(done, avs, alpha); renderPrev(done, avs, alpha); }
  if (done.length) renderPG(done, alpha);
  if (KS.length && S.trial.tratamentos.length >= 3) renderSel(fid, cmp, KS, avs);
}
/* correção espacial experimental: P-splines na linha × coluna do croqui (tipo SpATS) */
async function renderEsp(fonte, k, alpha) {
  const box = $("espBox"); if (!box) return; const ix = IDX[k] || { l: k, d: 2, u: "" }, d = ix.d;
  box.innerHTML = '<p class="hint">Calculando…</p>';
  let r; try { r = await API.get(`/api/ensaios/${S.trial.id}/espacial?fonte=${encodeURIComponent(fonte)}&indice=${encodeURIComponent(k)}&alpha=${alpha}&teste=${curTest()}`); } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (r.erro) { box.innerHTML = `<p class="hint">${esc(r.erro)}</p>`; return; }
  const T = r.tendencia, nr = Math.max(...T.map(t => t.r)) + 1, nc = Math.max(...T.map(t => t.c)) + 1, mx = Math.max(1e-9, ...T.map(t => Math.abs(t.valor)));
  const cw = Math.min(64, 560 / nc), ch = Math.min(44, cw * .75), W = nc * cw + 2, H = nr * ch + 2;
  const cor = v => { const f = Math.min(1, Math.abs(v) / mx); return v >= 0 ? `rgba(29,138,58,${.12 + .7 * f})` : `rgba(212,86,58,${.12 + .7 * f})`; };
  let sv = `<svg viewBox="0 0 ${W} ${H}" style="max-width:${W}px" role="img" aria-label="Tendência espacial">`;
  T.forEach(t => sv += `<rect x="${1 + t.c * cw}" y="${1 + t.r * ch}" width="${cw - 2}" height="${ch - 2}" rx="3" fill="${cor(t.valor)}"><title>${esc(t.id)}: ${fmt(t.valor, d)}</title></rect><text x="${1 + t.c * cw + cw / 2}" y="${1 + t.r * ch + ch / 2 + 4}" text-anchor="middle" font-size="11">${(t.valor > 0 ? "+" : "") + fmt(t.valor, d)}</text>`);
  sv += "</svg>";
  const rows = r.tratamentos.slice().sort((a, b) => FAMILIA_INV(k) ? a.media_aj - b.media_aj : b.media_aj - a.media_aj).map(t => `<tr><td>${esc((t.sigla || t.code) + " · " + (t.nome || ""))}${t.ctrl ? " <span class='pill'>controle</span>" : ""}</td><td>${fmt(t.media, d)} <b>${t.letras || ""}</b></td><td>${fmt(t.media_aj, d)} <b>${r.significativo_aj ? t.letras_aj || "" : ""}</b></td><td>${(t.media_aj - t.media > 0 ? "+" : "") + fmt(t.media_aj - t.media, d)}</td></tr>`).join("");
  box.innerHTML = `<p style="margin-top:0"><b>${esc(r.conclusao)}</b></p>
    <p class="hint">Variância do erro: ${fmt(r.var_residual_anova, d + 1)} na análise normal e ${fmt(r.var_residual, d + 1)} com a correção (eficiência ${fmt(r.eficiencia, 2)}). CV ${fmt(r.CV, 1)}% → ${fmt(r.CV_aj, 1)}%. P (F) ${r.P != null ? (r.P < 1e-4 ? "<0,0001" : fmt(r.P, 4)) : "–"} → ${r.P_aj != null ? (r.P_aj < 1e-4 ? "<0,0001" : fmt(r.P_aj, 4)) : "–"}.</p>
    <div class="tw"><table class="res"><thead><tr><th>Tratamento</th><th>Média normal</th><th>Média corrigida</th><th>Diferença</th></tr></thead><tbody>${rows}</tbody></table></div>
    <h4 style="margin:14px 0 6px">Tendência do campo em cada parcela (${esc(ix.u || "")}), como no croqui</h4><p class="hint" style="margin-top:0">Verde: o local favoreceu a parcela; vermelho: prejudicou. A correção tira esse efeito antes de comparar os tratamentos.</p>${sv}
    <p class="hint" style="font-size:12px">${esc(r.aviso)} ${r.referencias.map(esc).join("; ")}.</p>`;
}
/* biplot tratamento × variável: componentes principais das médias (Gabriel, 1971) */
const BP_PADRAO = ["CC", "ALT", "ALT_CV", "VOL", "ExGveg", "NDVI", "NDRE", "FALHA", "MATO", "SINT"];
async function renderBiplot(fid, cmp, KS, avs) {
  const box = $("bpBox"); if (!box) return;
  const avT = cmp ? null : avs.find(a => avVars(a).includes("TCH"));
  let vs = cmp ? KS : BP_PADRAO.filter(k => KS.includes(k)); if (vs.length < 2) vs = KS.slice(0, 8);
  if (avT) vs = vs.concat(["TCH", "ATR", "TAH"].filter(k => avVars(avT).includes(k)));
  const q = (cmp ? "aval=" + encodeURIComponent(fid.slice(2)) : "voo=" + fid + (avT ? "&aval=" + encodeURIComponent(avT.id) : "")) + vs.map(k => "&vars=" + encodeURIComponent(k)).join("");
  let r; try { r = await API.get(`/api/ensaios/${S.trial.id}/biplot?${q}`); } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (r.erro) { box.innerHTML = `<p class="hint">${esc(r.erro)}</p>`; return; }
  const W = 720, H = 470, L = 50, R = W - 20, T = 16, B = H - 44, cx = (L + R) / 2, cy = (T + B) / 2;
  const m = Math.max(1e-9, ...r.trts.flatMap(t => [Math.abs(t.x), Math.abs(t.y)]), ...r.vars.flatMap(v => [Math.abs(v.x), Math.abs(v.y)])) * 1.2;
  const sc = Math.min((R - L) / 2, (B - T) / 2) / m, X = v => cx + v * sc, Y = v => cy - v * sc;
  const tc = {}; S.trial.tratamentos.forEach((t, i) => tc[t.code] = PAL[i % PAL.length]);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Biplot"><defs><marker id="bpS" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="var(--muted)"/></marker></defs>`;
  s += `<rect x="${cx - m * sc}" y="${cy - m * sc}" width="${2 * m * sc}" height="${2 * m * sc}" fill="none" stroke="var(--line)"/><line class="gl" x1="${cx - m * sc}" x2="${cx + m * sc}" y1="${cy}" y2="${cy}"/><line class="gl" x1="${cx}" x2="${cx}" y1="${cy - m * sc}" y2="${cy + m * sc}"/>`;
  const labs = r.vars.map(v => { s += `<line x1="${cx}" y1="${cy}" x2="${X(v.x)}" y2="${Y(v.y)}" stroke="var(--muted)" stroke-width="1.4" marker-end="url(#bpS)"><title>${esc(IDX[v.k] ? IDX[v.k].l : v.k)}</title></line>`; return { x: X(v.x) + (v.x >= 0 ? 5 : -5), y: Y(v.y) + 4, d: v.x >= 0, t: v.k }; });
  [true, false].forEach(d => { const g = labs.filter(l => l.d === d).sort((a, b) => a.y - b.y); for (let i = 1; i < g.length; i++) if (Math.abs(g[i].x - g[i - 1].x) < 120 && g[i].y - g[i - 1].y < 14) g[i].y = g[i - 1].y + 14; });
  labs.forEach(l => s += `<text class="ax" x="${l.x}" y="${l.y}" text-anchor="${l.d ? "start" : "end"}">${esc(l.t)}</text>`);
  r.trts.forEach(t => { s += `<circle cx="${X(t.x)}" cy="${Y(t.y)}" r="6" fill="${tc[t.code] || "var(--green)"}" stroke="#fff" stroke-width="1.2"><title>${esc((t.sigla || t.code) + " · " + (t.nome || ""))}</title></circle><text x="${X(t.x) + 9}" y="${Y(t.y) + 4}" font-weight="600">${esc(t.sigla || t.code)}</text>`; });
  s += `<text class="ax" x="${cx}" y="${H - 12}" text-anchor="middle">Componente 1 (${fmt(r.explicada[0], 1)}% da variação)</text><text class="ax" x="14" y="${cy}" text-anchor="middle" transform="rotate(-90 14 ${cy})">Componente 2 (${fmt(r.explicada[1] || 0, 1)}% da variação)</text></svg>`;
  box.innerHTML = `<p class="hint" style="margin-top:0">Todos os tratamentos e as medidas num só gráfico${avT ? ` (voo + ${esc(avT.rotulo || "avaliação de campo")})` : ""}. Tratamento perto da ponta de uma seta tem média alta naquela medida; setas na mesma direção andam juntas; setas opostas se opõem. Os dois eixos explicam ${fmt(r.explicada[0] + (r.explicada[1] || 0), 1)}% da variação entre os tratamentos.</p>${s}${r.aviso ? `<p class="hint">${esc(r.aviso)}</p>` : ""}<p class="hint" style="font-size:12px">${r.vars.map(v => esc(v.k + ": " + (IDX[v.k] ? IDX[v.k].l : v.k))).join("; ")}. Gabriel (1971), Biometrika.</p>`;
}
/* previsão de TCH: linear × Random Forest, validação deixando um bloco de fora (Khuimphukhieo et al., 2025; Sumesh et al., 2021) */
const PREV = { fx: null, fy: null, alvo: "TCH", vars: null, ap: "" }, prevCache = {};
const optsH = (arr, v) => arr.map(([val, lab]) => `<option value="${esc(val)}" ${String(val) === String(v) ? "selected" : ""}>${esc(lab)}</option>`).join("");
const trtNome = c => { const t = S.trial.tratamentos.find(t => t.code === c) || {}; return esc((t.sigla || c) + (t.nome ? " · " + t.nome : "")); };
async function renderPrev(done, avs, alpha) {
  const box = $("prevBox"); if (!box) return;
  if (!done.some(f => String(f.id) === String(PREV.fx))) PREV.fx = done[done.length - 1].id;
  if (!avs.some(a => String(a.id) === String(PREV.fy))) PREV.fy = (avs.find(a => avVars(a).includes("TCH")) || avs[avs.length - 1]).id;
  const av = avs.find(a => String(a.id) === String(PREV.fy)), yv = avVars(av); if (!yv.includes(PREV.alvo)) PREV.alvo = yv.includes("TCH") ? "TCH" : yv[0];
  const xv = idxAvail(); PREV.vars = (PREV.vars || ["CC", "ALT", "VOL", "ExGveg", "NDVI", "NDRE", "TEX_CON", "TEX_HOM", "TEX_ENT"]).filter(k => xv.includes(k)); if (!PREV.vars.length) PREV.vars = [xv[0]];
  if (PREV.ap && !done.some(f => String(f.id) === String(PREV.ap))) PREV.ap = "";
  box.innerHTML = `<p class="hint" style="margin-top:0">Ajusta um modelo que prevê o ${esc(PREV.alvo)} da parcela pelas medidas do drone e mostra o quanto ele acerta <b>em parcelas que não viu</b>: cada bloco é previsto por um modelo ajustado só com os outros blocos. Compara regressão linear e Random Forest e fica com o que errar menos (no empate, o mais simples). Depois aplica o modelo a qualquer voo do ensaio. A textura da imagem (TEX) é testada em modelos à parte e só entra se diminuir o erro. Método de Khuimphukhieo et al. (2025), Sumesh et al. (2021, só RGB) e Rodrigues Junior et al. (2026, textura).</p>
    <div class="ctrls">
      <div class="field"><label for="pfx">Voo do ajuste</label><select id="pfx">${optsH(done.map(f => [f.id, f.rotulo]), PREV.fx)}</select></div>
      <div class="field"><label for="pfy">Avaliação de campo</label><select id="pfy">${optsH(avs.map(a => [a.id, a.rotulo || "Avaliação"]), PREV.fy)}</select></div>
      <div class="field"><label for="palvo">Prever</label><select id="palvo">${optsH(yv.map(k => [k, IDX[k] ? IDX[k].l : k]), PREV.alvo)}</select></div>
      <div class="field"><label for="pap">Aplicar ao voo</label><select id="pap">${optsH([["", "o mesmo do ajuste"], ...done.map(f => [f.id, f.rotulo])], PREV.ap)}</select></div>
    </div>
    <div style="display:flex;flex-wrap:wrap;gap:2px 14px;margin:6px 0 10px">${xv.map(k => `<label class="chk"><input type="checkbox" value="${k}" ${PREV.vars.includes(k) ? "checked" : ""}> ${esc(k)}</label>`).join("")}</div><div id="prevOut"><p class="hint">Ajustando os modelos…</p></div>`;
  [["pfx", "fx"], ["pfy", "fy"], ["palvo", "alvo"], ["pap", "ap"]].forEach(([id, k]) => $(id).onchange = e => { PREV[k] = e.target.value; renderPrev(done, avs, alpha); });
  box.querySelectorAll("input[type=checkbox]").forEach(c => c.onchange = () => { PREV.vars = [...box.querySelectorAll("input:checked")].map(x => x.value); renderPrev(done, avs, alpha); });
  if (!PREV.vars.length) { $("prevOut").innerHTML = '<p class="hint">Marque ao menos 1 medida do drone.</p>'; return; }
  const fl = done.find(f => String(f.id) === String(PREV.fx)), fa = done.find(f => String(f.id) === String(PREV.ap));
  const url = `/api/ensaios/${S.trial.id}/previsao?voo=${PREV.fx}&aval=${encodeURIComponent(PREV.fy)}&alvo=${PREV.alvo}&alpha=${alpha}${PREV.ap ? "&aplicar=" + PREV.ap : ""}${PREV.vars.map(k => "&vars=" + k).join("")}`;
  const key = url + ":" + (fl || {}).processado_em + ":" + (fa || {}).processado_em + ":" + campoRev;
  let R; try { R = await (prevCache[key] = prevCache[key] || API.get(url)); } catch (e) { delete prevCache[key]; $("prevOut").innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (!$("prevOut")) return;
  if (R.erro) { $("prevOut").innerHTML = `<p class="hint">${esc(R.erro)}</p>`; return; }
  const u = IDX[R.alvo] ? IDX[R.alvo].u : "", best = R.modelos.find(m => m.modelo === R.escolhido);
  const val = R.validacao === "bloco" ? `deixando um bloco de fora por vez (${R.n_blocos} blocos)` : "em 5 partes, repetida 10 vezes";
  let h = `<div style="display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;margin-bottom:8px"><span class="pill ${best.R2 >= .5 ? "sig" : ""}">${esc(best.nome)}: R² = ${fmt(best.R2, 2)} · erro médio ${fmt(best.RMSE, 1)} ${esc(u)} (${fmt(best.RMSE_pct, 1)}%)</span><span style="color:var(--muted);font-size:12.5px">${R.n} parcelas · validação ${val}</span></div>`;
  if (R.avisos.length) h += R.avisos.map(a => `<p class="hint" style="font-size:12.5px;margin:4px 0">⚠ ${esc(a)}</p>`).join("");
  if (R.textura) h += `<p class="hint" style="font-size:12.5px;margin:4px 0">Textura da imagem: ${R.textura.usada ? "ajudou e entrou no modelo" : "testada, mas não entrou no modelo"} (erro de ${fmt(R.textura.RMSE_com, 1)} com ela e de ${fmt(R.textura.RMSE_sem, 1)} ${esc(u)} sem ela).</p>`;
  h += `<div class="tw"><table class="res"><thead><tr><th>Modelo</th><th>R² (validação)</th><th>Erro (RMSE)</th><th>Erro %</th><th>Erro absoluto médio</th><th style="text-align:left">O que mais pesou</th></tr></thead><tbody>` +
    R.modelos.map(m => `<tr style="${m.modelo === R.escolhido ? "font-weight:700;background:var(--surface-2)" : ""}"><td>${esc(m.nome)}${m.modelo === R.escolhido ? " ✓" : ""}</td><td>${fmt(m.R2, 3)}</td><td>${fmt(m.RMSE, 2)} ${esc(u)}</td><td>${fmt(m.RMSE_pct, 1)}%</td><td>${fmt(m.MAE, 2)}</td><td style="text-align:left">${Object.entries(m.importancia).sort((a, b) => b[1] - a[1]).map(([k, x]) => `${esc(k)} ${fmt(x, 0)}%`).join(" · ")}</td></tr>`).join("") +
    `</tbody></table></div><p class="hint" style="font-size:12px">Todas as métricas usam só parcelas fora do ajuste. RMSE = erro típico da previsão de uma parcela. "O que mais pesou" = quanto o erro sobe quando a medida é embaralhada (importância por permutação).${best.coef ? ` Equação ajustada com todas as parcelas: ${esc(R.alvo)} = ${fmt(best.intercepto, 2)} ${Object.entries(best.coef).map(([k, c]) => `${c < 0 ? "−" : "+"} ${fmt(Math.abs(c), 3)}·${esc(k)}`).join(" ")}.` : ""}</p>`;
  const pts = (R.pontos || []).map(q => ({ id: q.id, trt: q.trt, x: q.obs, y: q.prev }));
  if (pts.length) h += scatter({ pontos: pts }, `${R.alvo} medido no campo${u ? " (" + u + ")" : ""}`, `${R.alvo} previsto pelo drone, fora do ajuste`);
  const A = R.analise;
  if (A && A.grupos && A.grupos.length) {
    const sigP = A.P != null && A.P < alpha;
    h += `<h4 style="margin:14px 0 6px">${esc(R.alvo)} previsto em ${esc((fa || fl).rotulo)}, por tratamento</h4><div class="tw"><table class="res"><thead><tr><th>Tratamento</th><th>${esc(R.alvo)} previsto${u ? " (" + esc(u) + ")" : ""}</th><th>Grupo</th><th>Ganho s/ testemunha</th></tr></thead><tbody>` +
      A.grupos.map(g => `<tr><td>${trtNome(g.code)}${g.ctrl ? " <span class='pill'>controle</span>" : ""}</td><td>${fmt(g.media, 1)}</td><td class="l">${sigP ? g.letras || "" : ""}</td><td class="${g.ganho > 0 ? "pos" : g.ganho < 0 ? "neg" : ""}">${g.ctrl || g.ganho_pct == null ? "–" : (g.ganho_pct > 0 ? "+" : "") + fmt(g.ganho_pct, 1) + "%"}</td></tr>`).join("") +
      `</tbody></table></div><p class="hint" style="font-size:12px">Scott-Knott a ${fmt(alpha * 100, 0)}% sobre os valores previstos (F ${sigP ? "significativo" : "não significativo"}, P = ${pFmt(A.P)}). É uma estimativa: o erro típico por parcela é ±${fmt(best.RMSE, 1)} ${esc(u)}.</p>`;
  }
  $("prevOut").innerHTML = h;
}
/* tabela por tratamento de um valor estimado pelo drone */
function tabEstimada(A, alpha, tit, col, casas = 1, mult = 1) {
  if (!A || !A.grupos || !A.grupos.length) return "";
  const sig = A.P != null && A.P < alpha;
  return `<h4 style="margin:14px 0 6px">${tit}</h4><div class="tw"><table class="res"><thead><tr><th>Tratamento</th><th>${col}</th><th>Grupo</th><th>Diferença p/ testemunha</th></tr></thead><tbody>` +
    A.grupos.map(g => `<tr><td>${trtNome(g.code)}${g.ctrl ? " <span class='pill'>controle</span>" : ""}</td><td>${fmt(g.media * mult, casas)}</td><td class="l">${sig ? g.letras || "" : ""}</td><td>${g.ctrl || g.ganho_pct == null ? "–" : (g.ganho_pct > 0 ? "+" : "") + fmt(g.ganho_pct, 1) + "%"}</td></tr>`).join("") +
    `</tbody></table></div><p class="hint" style="font-size:12px">Scott-Knott a ${fmt(alpha * 100, 0)}% sobre os valores estimados (F ${sig ? "significativo" : "não significativo"}, P = ${pFmt(A.P)}).</p>`;
}
const avisosH = R => (R.avisos || []).map(a => `<p class="hint" style="font-size:12.5px;margin:4px 0">⚠ ${esc(a)}</p>`).join("");
/* número de colmos (ou perfilhos) pelo drone, calibrado com a contagem do ensaio */
const COLMOS_ALVOS = ["COLMOS", "PERF"], COL = { fy: null, alvo: null, voo: "" };
async function renderColmos(done, avs, alpha) {
  const box = $("colBox"); if (!box) return;
  const ops = avs.flatMap(a => COLMOS_ALVOS.filter(k => avVars(a).includes(k)).map(k => [a.id + "|" + k, `${a.rotulo || "Avaliação"}: ${IDX[k].l.toLowerCase()}`]));
  if (!ops.length) return;
  if (!ops.some(o => o[0] === COL.fy + "|" + COL.alvo)) { const c = ops.filter(o => o[0].endsWith("|COLMOS")), [a, k] = (c.length ? c : ops).slice(-1)[0][0].split("|"); COL.fy = a; COL.alvo = k; }
  if (COL.voo && !done.some(f => String(f.id) === String(COL.voo))) COL.voo = "";
  box.innerHTML = `<p class="hint" style="margin-top:0">Usa a contagem feita no campo para ensinar o drone a estimar o número de colmos (ou perfilhos) por parcela. Basta contar parte das parcelas, no mínimo 8: as outras são estimadas. O melhor é voar na mesma semana da contagem. Referência: Khuimphukhieo et al. (2025).</p>
    <div class="ctrls"><div class="field"><label for="colfy">Contagem de campo</label><select id="colfy">${optsH(ops, COL.fy + "|" + COL.alvo)}</select></div>
    <div class="field"><label for="colvoo">Voo</label><select id="colvoo">${optsH([["", "o mais próximo da contagem"], ...done.map(f => [f.id, f.rotulo])], COL.voo)}</select></div></div><div id="colOut"><p class="hint">Calculando…</p></div>`;
  $("colfy").onchange = e => { [COL.fy, COL.alvo] = e.target.value.split("|"); renderColmos(done, avs, alpha); };
  $("colvoo").onchange = e => { COL.voo = e.target.value; renderColmos(done, avs, alpha); };
  const out = $("colOut");
  let R; try { R = await API.get(`/api/ensaios/${S.trial.id}/colmos?aval=${encodeURIComponent(COL.fy)}&alvo=${COL.alvo}&alpha=${alpha}${COL.voo ? "&voo=" + COL.voo : ""}`); } catch (e) { out.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (R.erro) { out.innerHTML = `<p class="hint">${esc(R.erro)}</p>`; return; }
  const m = R.modelos.find(x => x.modelo === R.escolhido), u = IDX[R.alvo].u;
  let h = `<div style="display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;margin-bottom:8px"><span class="pill ${R.confiavel ? "sig" : ""}">${R.confiavel ? "Estimativa utilizável" : "Ainda não dá para estimar"}: R² = ${fmt(m.R2, 2)} · erro médio ${fmt(m.RMSE, 1)} ${esc(u)} (${fmt(m.RMSE_pct, 1)}%)</span><span style="color:var(--muted);font-size:12.5px">voo ${esc(R.voo.rotulo)} · ${R.contadas} parcelas contadas · ${esc(m.nome)}</span></div>` + avisosH(R);
  if (!R.confiavel) h += `<p class="hint">Em parcelas que o modelo não viu, o drone não acertou a contagem, então os valores não são mostrados. Costuma melhorar com voo na mesma semana da contagem e antes de o dossel fechar.</p>`;
  else {
    h += scatter({ pontos: R.pontos.map(q => ({ id: q.id, trt: q.trt, x: q.obs, y: q.prev })) }, `Contagem no campo (${u})`, "Estimado pelo drone, fora do ajuste");
    h += R.por_ha ? tabEstimada(R.analise, alpha, "Colmos por hectare estimados, por tratamento", "Colmos/ha", 0, R.por_ha) : tabEstimada(R.analise, alpha, `${esc(IDX[R.alvo].l)} estimado, por tratamento`, esc(IDX[R.alvo].l));
  }
  out.innerHTML = h;
}
/* previsão de TCH com o modelo ajustado nos outros ensaios já colhidos */
const PG = { voo: null, fora: new Set() };
async function renderPG(done, alpha) {
  const box = $("pgBox"); if (!box) return;
  if (!done.some(f => String(f.id) === String(PG.voo))) PG.voo = done[done.length - 1].id;
  box.innerHTML = `<p class="hint" style="margin-top:0">Estima o TCH deste ensaio <b>antes da colheita</b>, com o que os ensaios já colhidos ensinaram. O acerto é medido deixando um ensaio inteiro de fora por vez. Quanto mais ensaios com voo e TCH por parcela, melhor.</p>
    <div class="ctrls"><div class="field"><label for="pgvoo">Voo deste ensaio</label><select id="pgvoo">${optsH(done.map(f => [f.id, f.rotulo]), PG.voo)}</select></div></div><div id="pgOut"><p class="hint">Calculando…</p></div>`;
  $("pgvoo").onchange = e => { PG.voo = e.target.value; renderPG(done, alpha); };
  const out = $("pgOut");
  let R; try { R = await API.get(`/api/ensaios/${S.trial.id}/previsao-geral?voo=${PG.voo}&alpha=${alpha}${[...PG.fora].map(i => "&fora=" + i).join("")}`); } catch (e) { out.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  let h = "";
  if (R.erro) h += `<p class="hint">${esc(R.erro)}</p>`;
  else {
    const m = R.modelos.find(x => x.modelo === R.escolhido);
    h += `<div style="display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;margin-bottom:8px"><span class="pill ${R.util ? "sig" : ""}">${R.util ? `TCH previsto: ${fmt(R.media_prevista, 1)} t/ha` : "Ainda não dá para prever"} · erro médio por parcela ${fmt(m.RMSE, 1)} t/ha (${fmt(m.RMSE_pct, 1)}%)</span><span style="color:var(--muted);font-size:12.5px">${R.n_ensaios} ensaios, ${R.n} parcelas · ${esc(m.nome)}</span></div>` + avisosH(R);
    h += `<p class="hint" style="font-size:12.5px">Para comparar: repetir a média dos outros ensaios daria erro de ${fmt(R.referencia.RMSE, 1)} t/ha.</p>`;
    if (R.conferencia) h += `<p class="hint">Conferência com a colheita deste ensaio: ${fmt(R.conferencia.obs, 1)} t/ha medidos; erro médio de ${fmt(R.conferencia.RMSE, 1)} t/ha por parcela.</p>`;
    h += tabEstimada(R.analise, alpha, "TCH previsto por tratamento", "TCH previsto (t/ha)");
    h += `<h4 style="margin:14px 0 6px">Acerto em cada ensaio deixado de fora</h4><div class="tw"><table class="res"><thead><tr><th>Ensaio</th><th>Parcelas</th><th>TCH medido</th><th>TCH previsto</th></tr></thead><tbody>${R.ensaios.map(x => `<tr><td>${esc(x.nome)}</td><td>${x.n}</td><td>${fmt(x.obs, 1)}</td><td>${fmt(x.prev, 1)}</td></tr>`).join("")}</tbody></table></div>`;
  }
  h += `<details class="ficha" style="margin-top:12px" ${R.erro ? "open" : ""}><summary>Ensaios usados (${R.n_ensaios})</summary>${R.lista.length ? R.lista.map(x => `<label class="chk" style="display:flex;margin:4px 0"><input type="checkbox" value="${x.id}" ${x.usado ? "checked" : ""} ${x.usado || x.motivo === "desmarcado" ? "" : "disabled"}> <span>${esc(x.nome)} <span style="color:var(--muted)">${x.usado ? `voo ${esc(x.voo)}, ${x.n} parcelas` : esc(x.motivo)}</span></span></label>`).join("") : `<p class="hint">Não há outros ensaios.</p>`}</details>`;
  out.innerHTML = h;
  out.querySelectorAll("input[type=checkbox]").forEach(c => c.onchange = () => { c.checked ? PG.fora.delete(c.value) : PG.fora.add(c.value); renderPG(done, alpha); });
}
/* herdabilidade (repetibilidade) e índice de seleção (Natarajan et al., 2019, Remote Sensing) */
const SEL = { aval: "", vars: {}, pesos: {}, metodo: "smith", n: 3, alvo: "" }, selCache = {};
async function renderSel(fid, cmp, KS, avs) {
  const box = $("selBox"); if (!box) return;
  const tipo = cmp ? "c" : "v";
  if (SEL.aval && !avs.some(a => String(a.id) === String(SEL.aval))) SEL.aval = "";
  const av = cmp ? null : avs.find(a => String(a.id) === String(SEL.aval)), fv = av ? avVars(av) : [];
  const todas = KS.concat(fv.filter(k => !KS.includes(k)));
  let vs = (SEL.vars[tipo + (av ? "c" : "")] || (cmp ? KS : ["CC", "ALT", "FALHA", "NDVI"].filter(k => KS.includes(k)).concat(fv.includes("TCH") ? ["TCH"] : []))).filter(k => todas.includes(k));
  if (!vs.length) vs = KS.slice(0, 2);
  SEL.vars[tipo + (av ? "c" : "")] = vs;
  const alvos = cmp ? KS : fv; if (!alvos.includes(SEL.alvo)) SEL.alvo = alvos.includes("TCH") ? "TCH" : "";
  const nT = S.trial.tratamentos.length; SEL.n = Math.min(Math.max(1, SEL.n), nT - 1);
  const peso = k => SEL.pesos[k] ?? (k === "FALHA" || k === "MATO" ? -1 : 1);
  box.innerHTML = `<p class="hint" style="margin-top:0">Mostra quais medidas separam bem os tratamentos (herdabilidade alta = a diferença entre as médias é do tratamento, não do acaso) e junta as escolhidas num índice para ranquear. Em clones, H² é a herdabilidade; em produtos, é a repetibilidade das diferenças. Método de Natarajan et al. (2019).</p>
    <div class="ctrls">
      ${cmp ? "" : `<div class="field"><label for="saval">Incluir avaliação de campo</label><select id="saval">${optsH([["", "não"], ...avs.map(a => [a.id, a.rotulo || "Avaliação"])], SEL.aval)}</select></div>`}
      <div class="field"><label for="smet">Índice</label><select id="smet">${optsH([["smith", "Smith-Hazel (pesos genéticos)"], ["mulamba", "Mulamba & Mock (soma de posições)"]], SEL.metodo)}</select></div>
      <div class="field"><label for="sn">Selecionar os</label><select id="sn">${optsH(Array.from({ length: nT - 1 }, (_, i) => [i + 1, `${i + 1} melhores`]), SEL.n)}</select></div>
      ${alvos.length ? `<div class="field"><label for="salvo">Seleção indireta para</label><select id="salvo">${optsH([["", "—"], ...alvos.map(k => [k, k])], SEL.alvo)}</select></div>` : ""}
    </div>
    <div style="display:flex;flex-wrap:wrap;gap:6px 16px;margin:6px 0 10px">${todas.map(k => `<label class="chk"><input type="checkbox" value="${k}" ${vs.includes(k) ? "checked" : ""}> ${esc(k)}${vs.includes(k) ? ` <input type="number" step="0.5" data-p="${k}" value="${peso(k)}" title="Peso no índice (negativo = menos é melhor)" aria-label="Peso de ${esc(k)}" style="width:56px;padding:2px 4px">` : ""}</label>`).join("")}</div>
    <p class="hint" style="font-size:12px;margin-top:-4px">O número ao lado de cada medida é o peso no índice: 1 = importância normal, 2 = o dobro, negativo = menos é melhor (como falhas).</p>
    <div id="selOut"><p class="hint">Calculando…</p></div>`;
  const re = () => renderSel(fid, cmp, KS, avs);
  [["saval", "aval"], ["smet", "metodo"], ["sn", "n"], ["salvo", "alvo"]].forEach(([id, k]) => { if ($(id)) $(id).onchange = e => { SEL[k] = k === "n" ? +e.target.value : e.target.value; re(); }; });
  box.querySelectorAll("input[type=checkbox]").forEach(c => c.onchange = () => { SEL.vars[tipo + (av ? "c" : "")] = [...box.querySelectorAll("input[type=checkbox]:checked")].map(x => x.value); re(); });
  box.querySelectorAll("input[data-p]").forEach(i => i.onchange = () => { SEL.pesos[i.dataset.p] = +i.value || 0; re(); });
  const fl = cmp ? null : S.flights.find(f => f.id === fid);
  const url = `/api/ensaios/${S.trial.id}/selecao?${cmp ? "aval=" + encodeURIComponent(fid.slice(2)) : "voo=" + fid + (av ? "&aval=" + encodeURIComponent(av.id) : "")}&metodo=${SEL.metodo}&n_sel=${SEL.n}${SEL.alvo ? "&alvo=" + SEL.alvo : ""}&pesos=${encodeURIComponent(vs.map(k => k + ":" + peso(k)).join(","))}${vs.map(k => "&vars=" + k).join("")}`;
  const key = url + ":" + (fl || {}).processado_em + ":" + campoRev;
  let R; try { R = await (selCache[key] = selCache[key] || API.get(url)); } catch (e) { delete selCache[key]; $("selOut").innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (!$("selOut")) return;
  if (R.erro) { $("selOut").innerHTML = `<p class="hint">${esc(R.erro)}</p>`; return; }
  const dd = k => IDX[k] ? IDX[k].d : 2, cls = x => x >= .7 ? "pos" : x < .3 ? "neg" : "";
  const temAlvo = R.alvo && R.parametros.some(p => p.rg_alvo != null);
  let h = `<h4 style="margin:4px 0 6px">Quanto cada medida separa os tratamentos</h4><div class="tw"><table class="res"><thead><tr><th>Medida</th><th>Média</th><th>H²</th><th>CVg %</th><th>CVe %</th><th>CVg/CVe</th><th>P (F)</th>${temAlvo ? `<th>rg com ${esc(R.alvo)}</th><th>Eficiência indireta</th>` : ""}</tr></thead><tbody>` +
    R.parametros.map(p => `<tr><td>${esc(IDX[p.var] ? IDX[p.var].l : p.var)}</td><td>${fmt(p.media, dd(p.var))}</td><td class="${cls(p.H2)}">${fmt(p.H2, 2)}</td><td>${fmt(p.CVg, 1)}</td><td>${fmt(p.CVe, 1)}</td><td>${fmt(p.razao, 2)}</td><td>${pFmt(p.P)}</td>${temAlvo ? `<td>${p.rg_alvo == null ? "–" : fmt(p.rg_alvo, 2)}</td><td>${p.ef_indireta == null ? "–" : fmt(Math.abs(p.ef_indireta) * 100, 0) + "%" + (p.ef_indireta < 0 ? " (pelo menor)" : "")}</td>` : ""}</tr>`).join("") +
    `</tbody></table></div><p class="hint" style="font-size:12px">H² = 1 − QMres/QMtrat (${R.delineamento}, ${fmt(R.repeticoes, 0)} repetições): perto de 1 a medida separa bem os tratamentos; perto de 0, a diferença é do acaso. CVg e CVe = variação entre tratamentos e entre repetições; CVg/CVe acima de 1 favorece a seleção.${temAlvo ? ` rg = correlação genética (entre tratamentos, sem o erro) com ${esc(R.alvo)}. Eficiência indireta = quanto de ganho em ${esc(R.alvo)} se teria selecionando só por aquela medida, em relação a selecionar pelo próprio ${esc(R.alvo)} (rg·hx/hy).` : ""}</p>`;
  if (R.avisos.length) h += R.avisos.map(a => `<p class="hint" style="font-size:12.5px;margin:4px 0">⚠ ${esc(a)}</p>`).join("");
  const vv = R.variaveis;
  h += `<h4 style="margin:14px 0 6px">Ranking pelo índice ${R.metodo === "mulamba" ? "de Mulamba & Mock" : "de Smith-Hazel"}</h4><div class="tw"><table class="res"><thead><tr><th>#</th><th style="text-align:left">Tratamento</th><th>Índice</th>${vv.map(k => `<th>${esc(k)}</th>`).join("")}</tr></thead><tbody>` +
    R.ranking.map(r => `<tr style="${r.selecionado ? "background:rgba(29,138,58,.10);font-weight:600" : ""}"><td>${r.pos}</td><td style="text-align:left">${trtNome(r.code)}${r.ctrl ? " <span class='pill'>controle</span>" : ""}${r.selecionado ? " ✓" : ""}</td><td>${fmt(r.indice, R.metodo === "mulamba" ? 1 : 2)}</td>${vv.map(k => `<td>${fmt(r.medias[k], dd(k))}</td>`).join("")}</tr>`).join("") +
    `</tbody></table></div><p class="hint" style="font-size:12px">${R.metodo === "mulamba" ? "Soma das posições de cada tratamento em cada medida (vezes o peso): quanto menor, melhor." : `Índice = soma dos desvios de cada média em relação à média geral, com os pesos b = P⁻¹·G·a (Smith-Hazel), que já descontam o acaso e a correlação entre as medidas. Quanto maior, melhor.${R.acuracia != null ? ` Acurácia do índice: ${fmt(R.acuracia, 2)}.` : ""}`} Os ${R.n_sel} primeiros (✓) são os selecionados.</p>`;
  h += `<h4 style="margin:14px 0 6px">Ganho esperado selecionando os ${R.n_sel} melhores</h4><div class="tw"><table class="res"><thead><tr><th>Medida</th><th>Média geral</th><th>Média dos selecionados</th><th>Ganho esperado</th><th>Ganho %</th></tr></thead><tbody>` +
    R.ganho.map(g => { const bom = g.gs * ((R.pesos || {})[g.var] ?? 1); return `<tr><td>${esc(g.var)}</td><td>${fmt(g.media, dd(g.var))}</td><td>${fmt(g.media_sel, dd(g.var))}</td><td class="${bom > 0 ? "pos" : bom < 0 ? "neg" : ""}">${(g.gs > 0 ? "+" : "") + fmt(g.gs, dd(g.var))}</td><td>${g.gs_pct == null ? "–" : (g.gs_pct > 0 ? "+" : "") + fmt(g.gs_pct, 1) + "%"}</td></tr>`; }).join("") +
    `</tbody></table></div><p class="hint" style="font-size:12px">Ganho esperado = (média dos selecionados − média geral) × H²: a parte da vantagem que se repete, descontado o acaso.</p>`;
  $("selOut").innerHTML = h;
}
/* comparação multivariada: D² de Mahalanobis + Hotelling (Peternelli & Andrade, 2023, PLOS ONE) */
const MV = { drone: null, campo: null }, MV_PADRAO = ["CC", "ExG", "ExGveg", "ALT", "FALHA", "NDVI", "NDRE"];
const mvCache = {};
async function renderMV(fid, cmp, KS, alpha) {
  const box = $("mvBox"); if (!box) return;
  const tipo = cmp ? "campo" : "drone";
  let sel = (MV[tipo] || (cmp ? KS : MV_PADRAO)).filter(k => KS.includes(k));
  if (sel.length < 2) sel = KS.slice(0, Math.min(3, KS.length));
  MV[tipo] = sel;
  box.innerHTML = `<p class="hint" style="margin-top:0">Compara os tratamentos olhando várias variáveis ao mesmo tempo, em vez de uma por vez. A distância D² (Mahalanobis) mede o quanto dois tratamentos diferem no conjunto, já descontando a variação entre repetições e o fato de alguns índices andarem juntos. O P diz se essa diferença é maior do que o acaso explicaria. Método de Peternelli &amp; Andrade (2023, PLOS ONE), aplicado às parcelas.</p>
    <div style="display:flex;flex-wrap:wrap;gap:2px 14px;margin:6px 0 10px">${KS.map(k => `<label class="chk"><input type="checkbox" value="${k}" ${sel.includes(k) ? "checked" : ""}> ${esc(k)}</label>`).join("")}</div><div id="mvOut"><p class="hint">Calculando…</p></div>`;
  box.querySelectorAll("input[type=checkbox]").forEach(c => c.onchange = () => { MV[tipo] = [...box.querySelectorAll("input:checked")].map(x => x.value); renderMV(fid, cmp, KS, alpha); });
  if (sel.length < 2) { $("mvOut").innerHTML = '<p class="hint">Marque ao menos 2 variáveis.</p>'; return; }
  const ver = cmp ? campoRev : (S.flights.find(f => f.id === fid) || {}).processado_em;
  const url = `/api/ensaios/${S.trial.id}/multivariada?${cmp ? "aval=" + encodeURIComponent(fid.slice(2)) : "voo=" + fid}&alpha=${alpha}${sel.map(k => "&vars=" + encodeURIComponent(k)).join("")}`;
  const key = url + ":" + ver;
  let M; try { M = await (mvCache[key] = mvCache[key] || API.get(url)); } catch (e) { delete mvCache[key]; $("mvOut").innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (!$("mvOut")) return;
  if (M.erro) { $("mvOut").innerHTML = `<p class="hint">${esc(M.erro)}</p>`; return; }
  const G = {}; M.grupos.forEach(g => G[g.code] = g);
  const nome = c => esc((G[c].sigla || c) + (G[c].nome ? " · " + G[c].nome : ""));
  const par = (a, b) => M.pares.find(p => (p.a === a && p.b === b) || (p.a === b && p.b === a));
  const star = P => P == null ? "" : P < .001 ? "***" : P < .01 ? "**" : P < .05 ? "*" : P < .1 ? "°" : "";
  const g0 = M.geral || {}, gs = g0.P != null && g0.P < alpha;
  let h = `<div style="display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;margin-bottom:8px"><span class="pill ${gs ? "sig" : ""}">${gs ? "Os tratamentos diferem no conjunto" : "Sem diferença no conjunto"} a ${fmt(alpha * 100, 0)}%</span><span style="color:var(--muted);font-size:12.5px">${M.delineamento} · ${M.variaveis.join(", ")} · Λ de Wilks = ${fmt(g0.wilks, 4)} · F = ${fmt(g0.F, 2)} · P = ${pFmt(g0.P)}</span></div>`;
  if (M.removidas.length) h += `<p class="hint" style="font-size:12px">Não entraram: ${M.removidas.map(r => `${esc(r.var)} (${esc(r.motivo)})`).join("; ")}.</p>`;
  const ctrl = M.grupos.find(g => g.ctrl);
  if (ctrl) {
    h += `<h4 style="margin:14px 0 6px">Cada tratamento contra a testemunha (${esc(ctrl.sigla || ctrl.code)})</h4><div class="tw"><table class="res"><thead><tr><th>Tratamento</th><th>D²</th><th>F</th><th>P</th><th>Resultado</th><th style="text-align:left">O que mais pesou</th></tr></thead><tbody>` +
      M.grupos.filter(g => !g.ctrl).map(g => { const p = par(g.code, ctrl.code); if (!p) return ""; const sg = p.a === g.code ? 1 : -1;
        const top = Object.entries(p.dif_dp || {}).map(([v, x]) => [v, x * sg]).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 2);
        const dif = p.P < alpha;
        return `<tr><td>${nome(g.code)}</td><td>${fmt(p.D2, 2)}</td><td>${fmt(p.F, 2)}</td><td>${pFmt(p.P)} ${star(p.P)}</td><td class="${dif ? "pos" : ""}">${dif ? "diferente" : "parecido"}</td><td style="text-align:left">${top.map(([v, x]) => `${esc(v)} ${x > 0 ? "acima" : "abaixo"} (${fmt(Math.abs(x), 1)} dp)`).join(", ")}</td></tr>`; }).join("") +
      `</tbody></table></div><p class="hint" style="font-size:12px">D² = 0 quer dizer igual à testemunha; quanto maior, mais diferente no conjunto. "dp" = quantos desvios-padrão entre repetições a média do tratamento ficou da testemunha naquela variável. *** P &lt; 0,001 · ** P &lt; 0,01 · * P &lt; 0,05 · ° P &lt; 0,10.</p>`;
  } else h += `<p class="hint">Marque um tratamento como testemunha (em Ensaio) para ver cada um contra ela.</p>`;
  const ord = M.ordem || M.codes, mx = Math.max(...M.pares.map(p => p.D2), 1e-9);
  const bg = d2 => `background:rgba(29,138,58,${(.08 + .62 * Math.sqrt(d2 / mx)).toFixed(3)})`;
  h += `<h4 style="margin:16px 0 6px">Mapa de semelhança entre os tratamentos</h4><div class="tw"><table class="res"><thead><tr><th></th>${ord.map(c => `<th>${esc(G[c].sigla || c)}</th>`).join("")}</tr></thead><tbody>` +
    ord.map(a => `<tr><td>${nome(a)}</td>${ord.map(b => { if (a === b) return `<td style="color:var(--muted)">·</td>`; const p = par(a, b); return `<td style="${bg(p.D2)}" title="P = ${pFmt(p.P)}">${fmt(p.D2, 1)}${star(p.P)}</td>`; }).join("")}</tr>`).join("") +
    `</tbody></table></div><p class="hint" style="font-size:12px">Cada célula é a distância D² entre dois tratamentos (verde mais forte = mais diferentes). A ordem agrupa os tratamentos parecidos lado a lado (agrupamento UPGMA). Asteriscos como acima.</p>`;
  $("mvOut").innerHTML = h;
}
["rIdx", "rDate", "rAlpha", "rTest"].forEach(i => $(i).onchange = renderResults);
/* correlação entre os índices do drone e as avaliações de campo (Pearson) */
const CORR = { fx: null, fy: null, vx: "CC", vy: "TCH", nivel: "parcela", metodo: "pearson", modelo: "auto", escolhido: false, todos: false };
const MODELOS = [["auto", "Automático (menor AIC)"], ["linear", "Linear"], ["quadratico", "Quadrático"], ["exponencial", "Exponencial"], ["logaritmico", "Logarítmico"], ["potencia", "Potência"]];
const forca = r => { const a = Math.abs(r); return a >= .7 ? "forte" : a >= .5 ? "moderada" : a >= .3 ? "fraca" : "muito fraca"; };
async function renderCorr(done, avs) {
  const box = $("corrBox"); if (!box) return;
  if (!done.some(f => "v" + f.id === CORR.fx)) CORR.fx = "v" + done[done.length - 1].id;
  if (!avs.some(a => "c" + a.id === CORR.fy)) CORR.fy = "c" + avs[avs.length - 1].id;
  const av = avs.find(a => "c" + a.id === CORR.fy), yv = avVars(av); if (!yv.includes(CORR.vy)) CORR.vy = yv.includes("TCH") ? "TCH" : yv[0];
  const xv = idxAvail(); if (!xv.includes(CORR.vx)) CORR.vx = "CC";
  const opt = (arr, v) => arr.map(([val, lab]) => `<option value="${esc(val)}" ${val === v ? "selected" : ""}>${esc(lab)}</option>`).join("");
  const nome = k => IDX[k] ? IDX[k].l : k;
  box.innerHTML = `<p class="hint" style="margin-top:0">Mostra quais índices do drone acompanham o que foi medido no campo. Escolha o voo e a avaliação de campo da mesma época.</p>
    <div class="ctrls">
      <div class="field"><label for="cfx">Voo</label><select id="cfx">${opt(done.map(f => ["v" + f.id, f.rotulo]), CORR.fx)}</select></div>
      <div class="field"><label for="cfy">Avaliação de campo</label><select id="cfy">${opt(avs.map(a => ["c" + a.id, a.rotulo || "Avaliação"]), CORR.fy)}</select></div>
    </div><div id="corrOut"><p class="hint">Calculando…</p></div>`;
  [["cfx", "fx"], ["cfy", "fy"]].forEach(([id, k]) => $(id).onchange = e => { CORR[k] = e.target.value; CORR.escolhido = false; renderCorr(done, avs); });
  try {
    const q = (extra) => API.get(`/api/ensaios/${S.trial.id}/correlacao?fx=${CORR.fx}&fy=${encodeURIComponent(CORR.fy)}&nivel=${CORR.nivel}&metodo=${CORR.metodo}&modelo=${CORR.modelo}${extra}`);
    const M = await q(xv.map(k => "&vx=" + k).join("") + yv.map(k => "&vy=" + k).join(""));
    const ok = M.matriz.filter(m => m.r != null), rs = CORR.metodo === "spearman" ? "ρ" : "r", star = P => P == null ? "" : P < .001 ? "***" : P < .01 ? "**" : P < .05 ? "*" : P < .1 ? "°" : "";
    // as relações que valem a pena: significativas a 5%, da mais forte para a mais fraca
    const top = ok.filter(m => m.P < .05 && Math.abs(m.r) >= .3).sort((a, b) => Math.abs(b.r) - Math.abs(a.r));
    if (!CORR.escolhido) {
      const melhor = top.find(m => m.y === CORR.vy) || top[0];
      if (melhor) { CORR.vx = melhor.x; CORR.vy = melhor.y; }
    }
    const D = await q(`&vx=${CORR.vx}&vy=${CORR.vy}`);
    if (!$("corrOut")) return;
    const d = D.detalhe || {}, aj = d.ajuste;
    let h = `<h4 style="margin:12px 0 6px">O que o drone acompanhou</h4>`;
    h += top.length ? `<div class="tw"><table class="res corr-top"><thead><tr><th style="text-align:left">Índice do drone</th><th style="text-align:left">Medida de campo</th><th>${rs}</th><th style="text-align:left">Relação</th><th>P</th></tr></thead><tbody>` +
        top.slice(0, 8).map(m => `<tr data-x="${esc(m.x)}" data-y="${esc(m.y)}" tabindex="0" class="${m.x === CORR.vx && m.y === CORR.vy ? "sel" : ""}"><td style="text-align:left">${esc(nome(m.x))}</td><td style="text-align:left">${esc(nome(m.y))}</td><td>${fmt(m.r, 2)}</td><td style="text-align:left">${forca(m.r)}, ${m.r > 0 ? "quando um sobe o outro sobe" : "quando um sobe o outro cai"}</td><td>${pFmt(m.P)}</td></tr>`).join("") +
        `</tbody></table></div><p class="hint" style="font-size:12px">Só as relações significativas (P &lt; 0,05)${top.length > 8 ? `, as 8 mais fortes de ${top.length}` : ""}. Clique numa linha para ver o gráfico.</p>`
      : `<p class="hint">Nenhum índice deste voo acompanhou as medidas desta avaliação (nenhuma relação com P &lt; 0,05). Tente um voo mais perto da data da avaliação.</p>`;
    h += `<h4 style="margin:16px 0 6px">Gráfico</h4><div class="ctrls">
      <div class="field"><label for="cvx">Índice do drone</label><select id="cvx">${opt(xv.map(k => [k, nome(k)]), CORR.vx)}</select></div>
      <div class="field"><label for="cvy">Medida de campo</label><select id="cvy">${opt(yv.map(k => [k, nome(k)]), CORR.vy)}</select></div></div>`;
    h += d.r == null ? `<p class="hint">Dados insuficientes (n = ${d.n || 0}) ou sem variação.</p>` :
      `<div style="display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;margin:8px 0"><span class="pill ${d.P < .05 ? "sig" : ""}">${rs} = ${fmt(d.r, 2)} ${star(d.P)} · ${forca(d.r)}</span><span style="color:var(--muted);font-size:12.5px">P = ${pFmt(d.P)} · n = ${d.n}${aj ? ` · modelo ${esc(aj.nome.toLowerCase())}: R² = ${fmt(aj.R2, 3)}` : ""}</span></div>` + scatter(d, CORR.vx, CORR.vy);
    // detalhes para quem quer: opções da análise, comparação de modelos e a matriz completa
    const ys = M.vy, sig = x => ys.some(y => { const c = M.matriz.find(m => m.x === x && m.y === y); return c && c.P != null && c.P < .1; });
    const xsAll = M.vx.filter(x => M.matriz.some(m => m.x === x && m.r != null)), xs = CORR.todos ? xsAll : xsAll.filter(sig), cell = (x, y) => M.matriz.find(m => m.x === x && m.y === y) || {};
    const bg = r => r == null ? "" : `background:${r > 0 ? `rgba(29,138,58,${Math.abs(r) * .45})` : `rgba(215,48,31,${Math.abs(r) * .45})`}`;
    h += `<details class="ficha" style="margin-top:14px"><summary>Opções da análise</summary><div class="ctrls" style="margin-top:8px">
      <div class="field"><label for="cniv">Nível</label><select id="cniv">${opt([["parcela", "Por parcela"], ["tratamento", "Por média de tratamento"]], CORR.nivel)}</select></div>
      <div class="field"><label for="cmet">Coeficiente</label><select id="cmet">${opt([["pearson", "Pearson (r, linear)"], ["spearman", "Spearman (ρ, por postos)"]], CORR.metodo)}</select></div>
      <div class="field"><label for="cmod">Modelo de regressão</label><select id="cmod">${opt(MODELOS, CORR.modelo)}</select></div></div>
      <p class="hint" style="font-size:12px;margin:6px 0 0">Por parcela usa todas as repetições; por tratamento usa as médias (poucos pontos, cuidado com o P).</p>${modTable(d)}</details>`;
    h += `<details class="ficha" style="margin-top:8px"><summary>Tabela completa (${xs.length} de ${xsAll.length} índices)</summary>
      <label class="chk" style="display:inline-flex;gap:6px;margin:8px 0;font-size:13px"><input type="checkbox" id="ctodos" ${CORR.todos ? "checked" : ""}> Mostrar também os índices sem relação (P ≥ 0,10)</label>
      <div class="tw"><table class="res"><thead><tr><th>Índice</th>${ys.map(y => `<th>${esc(y)}</th>`).join("")}</tr></thead><tbody>` +
      xs.map(x => `<tr><td>${esc(x)}</td>${ys.map(y => { const c = cell(x, y); return `<td style="${bg(c.r)}" title="P = ${pFmt(c.P)} · n = ${c.n ?? 0}">${c.r == null ? "–" : fmt(c.r, 2) + star(c.P)}</td>`; }).join("")}</tr>`).join("") +
      `</tbody></table></div><p class="hint" style="font-size:12px">*** P &lt; 0,001 · ** P &lt; 0,01 · * P &lt; 0,05 · ° P &lt; 0,10. Verde: quando um sobe o outro sobe; vermelho: quando um sobe o outro cai.</p></details>`;
    $("corrOut").innerHTML = h;
    const escolhe = (x, y) => { CORR.vx = x; CORR.vy = y; CORR.escolhido = true; renderCorr(done, avs); };
    $("corrOut").querySelectorAll("tr[data-x]").forEach(tr => { tr.onclick = () => escolhe(tr.dataset.x, tr.dataset.y); tr.onkeydown = e => { if (e.key === "Enter") escolhe(tr.dataset.x, tr.dataset.y); }; });
    $("cvx").onchange = e => escolhe(e.target.value, CORR.vy); $("cvy").onchange = e => escolhe(CORR.vx, e.target.value);
    [["cniv", "nivel"], ["cmet", "metodo"], ["cmod", "modelo"]].forEach(([id, k]) => $(id).onchange = e => { CORR[k] = e.target.value; renderCorr(done, avs); });
    $("ctodos").onchange = e => { CORR.todos = e.target.checked; renderCorr(done, avs); };
  } catch (e) { $("corrOut").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
/* calibração: estima a nota de campo (ex.: severidade de estria vermelha) pelos índices do drone */
const CAL = { fx: null, fy: null, alvo: null };
async function renderCal(done, avs) {
  const box = $("calBox"); if (!box) return;
  if (!done.some(f => "v" + f.id === CAL.fx)) CAL.fx = "v" + done[done.length - 1].id;
  const doentes = avs.filter(a => avVars(a).some(k => DOENCA.includes(k)));
  if (!avs.some(a => "c" + a.id === CAL.fy)) CAL.fy = "c" + (doentes.length ? doentes[doentes.length - 1] : avs[avs.length - 1]).id;
  const av = avs.find(a => "c" + a.id === CAL.fy), yv = avVars(av).filter(k => k !== "TAH");
  if (!yv.includes(CAL.alvo)) CAL.alvo = yv.find(k => DOENCA.includes(k)) || yv[0];
  const fl = done.find(f => "v" + f.id === CAL.fx), ix = IDX[CAL.alvo] || { l: CAL.alvo, u: "", d: 1 };
  const opt = (arr, v) => arr.map(([val, lab]) => `<option value="${esc(val)}" ${val === v ? "selected" : ""}>${esc(lab)}</option>`).join("");
  box.innerHTML = `<p class="hint" style="margin-top:0">Avalie no campo uma parte das parcelas (de preferência das sadias às mais doentes) e o sistema monta uma equação que estima a nota pelo drone. A qualidade é medida por validação cruzada: cada parcela é estimada por um modelo feito sem ela, como se fosse uma parcela nova.</p>
    <div class="ctrls">
      <div class="field"><label for="kfx">Voo</label><select id="kfx">${opt(done.map(f => ["v" + f.id, f.rotulo]), CAL.fx)}</select></div>
      <div class="field"><label for="kfy">Avaliação de campo</label><select id="kfy">${opt(avs.map(a => ["c" + a.id, (a.rotulo || "Avaliação") + (a.doenca ? " · " + a.doenca : "")]), CAL.fy)}</select></div>
      <div class="field"><label for="kal">Nota a estimar</label><select id="kal">${opt(yv.map(k => [k, IDX[k] ? IDX[k].l : k]), CAL.alvo)}</select></div>
    </div><div id="calOut"><p class="hint">Calculando…</p></div>`;
  [["kfx", "fx"], ["kfy", "fy"], ["kal", "alvo"]].forEach(([id, k]) => $(id).onchange = e => { CAL[k] = e.target.value; renderCal(done, avs); });
  let D; try { D = await API.get(`/api/ensaios/${S.trial.id}/calibracao?fx=${CAL.fx}&fy=${encodeURIComponent(CAL.fy)}&alvo=${encodeURIComponent(CAL.alvo)}`); }
  catch (e) { $("calOut").innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (!$("calOut")) return;
  const gsd = D.gsd_m ? D.gsd_m * 100 : null;
  let h = gsd == null ? "" : gsd > 2.05
    ? `<div class="assume" style="margin-top:4px"><span class="pill warn">Voo com ${fmt(gsd, 1)} cm/px</span><span class="hint">As estrias da estria vermelha têm poucos milímetros de largura. Com mais de 2 cm/px elas somem no pixel e o drone só vê o avermelhado geral da folha. Para avaliar doença, voe mais baixo, a 1–2 cm/px (cerca de 35 a 70 m com câmera de 20 MP, como Phantom 4 Pro ou Mavic 3), com sol alto e céu uniforme.</span></div>`
    : `<div class="assume" style="margin-top:4px"><span class="pill">Voo com ${fmt(gsd, 1)} cm/px: resolução boa para doença</span></div>`;
  if (D.erro || !D.modelo) { $("calOut").innerHTML = h + `<p class="hint">${esc(D.erro || "Não foi possível montar o modelo com estes dados.")}</p>`; return; }
  const M = D.modelo, q = M.R2cv >= .7 ? ["sig", "boa: dá para usar a estimativa no lugar da nota"] : M.R2cv >= .5 ? ["", "razoável: serve para comparar tratamentos, confira no campo"] : ["warn", "fraca: use só para ordenar as parcelas e avalie mais parcelas no campo"];
  const sg = v => v < 0 ? " − " : " + ", eq = `${esc(CAL.alvo)} = ${fmt(M.coef[0], 3)}` + M.vars.map((k, i) => `${sg(M.coef[i + 1])}${fmt(Math.abs(M.coef[i + 1]), 4)} × ${esc(k)}`).join("");
  h += `<div style="display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;margin:10px 0"><span class="pill ${q[0]}">Estimativa ${q[1]}</span><span style="color:var(--muted);font-size:12.5px">R² = ${fmt(M.R2, 3)} · R² na validação cruzada = ${fmt(M.R2cv, 3)} · erro médio = ${fmt(M.RMSEcv, ix.d + 1)}${ix.u ? " " + ix.u : ""} · n = ${M.n} parcelas</span></div>
    <p style="font-family:var(--f-mono,monospace);font-size:13px;margin:4px 0 8px">${eq}</p>`;
  const pts = D.estimativas.filter(e => e.obs != null).map(e => ({ id: e.id, trt: e.trt, x: e.est, y: e.obs }));
  h += scatter({ pontos: pts, um: true }, `${CAL.alvo} estimada pelo drone`, `${CAL.alvo} avaliada no campo`);
  h += `<h4 style="margin:14px 0 6px">Índices do drone que mais acompanham ${esc(ix.l.toLowerCase())}</h4><div class="tw"><table class="res"><thead><tr><th style="text-align:left">Índice</th><th>r</th><th>R²</th><th>R² validação cruzada</th><th>Erro (val. cruzada)</th><th>n</th></tr></thead><tbody>` +
    D.ranking.slice(0, 10).map(r => `<tr style="${M.vars.includes(r.var) ? "font-weight:700;background:var(--surface-2)" : ""}"><td style="text-align:left">${esc(IDX[r.var] ? IDX[r.var].l : r.var)}</td><td>${fmt(r.r, 3)}</td><td>${fmt(r.R2, 3)}</td><td>${fmt(r.R2cv, 3)}</td><td>${fmt(r.RMSEcv, ix.d + 1)}</td><td>${r.n}</td></tr>`).join("") +
    `</tbody></table></div><p class="hint" style="font-size:12px">Em negrito, os índices que entraram na equação (até 3; um índice só entra se reduzir o erro da validação cruzada em pelo menos 3%, e índices quase iguais entre si não entram juntos).</p>`;
  const nAv = pts.length, nTot = D.estimativas.length;
  h += `<div class="btns"><button class="btn primary" id="calSave">Salvar estimativa das ${nTot} parcelas como avaliação</button></div><p class="hint" style="font-size:12px">${nTot > nAv ? `${nTot - nAv} parcela(s) não foram avaliadas no campo e recebem só a estimativa. ` : ""}A avaliação salva aparece em Campo e em Resultados, com análise de variância e teste de médias como qualquer outra.</p>`;
  $("calOut").innerHTML = h;
  $("calSave").onclick = () => {
    const T = S.trial, valores = {}; D.estimativas.forEach(e => valores[e.id] = { [CAL.alvo]: String(+Math.max(0, e.est).toFixed(ix.d + 1)) });
    T.campo.push({ id: "a" + Date.now().toString(36), rotulo: `${cvName(CAL.alvo)} pelo drone (${fl.rotulo})`.slice(0, 60), data: fl.data_voo || "", vars: [CAL.alvo], valores, doenca: av.doenca || "", escala: av.escala || "", origem: { voo: fl.id, modelo: M.vars, R2cv: M.R2cv } });
    campoRev++; save(); markDone(); toast("Estimativa salva como avaliação de campo"); renderResults();
  };
}
function modTable(d) {
  if (!d.modelos || !d.modelos.length) return "";
  const best = d.ajuste && d.ajuste.modelo;
  return `<details style="margin-top:6px"><summary style="cursor:pointer;font-weight:600">Comparar os modelos de regressão</summary><div class="tw"><table class="res"><thead><tr><th>Modelo</th><th>Equação</th><th>R²</th><th>R² ajustado</th><th>AIC</th><th>P (F)</th><th>Coeficientes significativos</th></tr></thead><tbody>` +
    d.modelos.map(m => `<tr style="${m.modelo === best ? "font-weight:700;background:var(--surface-2)" : ""}"><td>${esc(m.nome)}</td><td style="text-align:left">${esc(m.equacao)}</td><td>${fmt(m.R2, 3)}</td><td>${fmt(m.R2a, 3)}</td><td>${fmt(m.AIC, 1)}</td><td>${pFmt(m.P)}</td><td>${m.sig ? "sim" : "não"}</td></tr>`).join("") +
    `</tbody></table></div><p class="hint" style="font-size:12px">Automático: menor AIC entre os modelos com todos os coeficientes significativos a 5%; se dois ficam a menos de 2 pontos de AIC, fica o mais simples (e, entre iguais, o linear). R² ajustado desconta o número de parâmetros.</p></details>`;
}
function scatter(d, kx, ky) {
  const P = d.pontos || [], W = 900, H = 320, L = 64, R = W - 150, T = 16, B = H - 44;
  const xs = P.map(p => p.x), ys = P.map(p => p.y), yb = ys.concat((d.banda || []).flatMap(q => [q[1], q[2]])), tx = niceTicks(Math.min(...xs), Math.max(...xs)), ty = niceTicks(Math.min(...yb), Math.max(...yb));
  const x = v => L + (v - tx[0]) / (tx[tx.length - 1] - tx[0]) * (R - L), y = v => B - (v - ty[0]) / (ty[ty.length - 1] - ty[0]) * (B - T);
  const tc = {}; S.trial.tratamentos.forEach((t, i) => tc[t.code] = [PAL[i % PAL.length], t.sigla || t.code]);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Dispersão ${esc(kx)} × ${esc(ky)}">`;
  ty.forEach(t => s += `<line class="gl" x1="${L}" x2="${R}" y1="${y(t)}" y2="${y(t)}"/><text class="ax" x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${fmt(t, Math.abs(t) < 10 ? 2 : 0)}</text>`);
  tx.forEach(t => s += `<text class="ax" x="${x(t)}" y="${B + 18}" text-anchor="middle">${fmt(t, Math.abs(t) < 10 ? 2 : 0)}</text>`);
  s += `<text class="ax" x="${(L + R) / 2}" y="${H - 4}" text-anchor="middle">${esc(IDX[kx] ? IDX[kx].l : kx)}</text><text class="ax" transform="translate(14 ${(T + B) / 2}) rotate(-90)" text-anchor="middle">${esc(IDX[ky] ? IDX[ky].l : ky)}</text>`;
  if (d.banda) s += `<polygon points="${d.banda.map(q => `${x(q[0])},${y(q[2])}`).join(" ")} ${d.banda.slice().reverse().map(q => `${x(q[0])},${y(q[1])}`).join(" ")}" fill="var(--green)" opacity=".13"/>`;
  if (d.ajuste && d.banda) { const a = d.ajuste;
    s += `<polyline fill="none" stroke="var(--green)" stroke-width="2.2" points="${d.banda.map(q => `${x(q[0])},${y((q[1] + q[2]) / 2)}`).join(" ")}"/>`;
    s += `<text x="${L + 10}" y="${T + 16}" font-style="italic">${esc(a.equacao)} (${esc(a.nome.toLowerCase())})</text><text x="${L + 10}" y="${T + 34}" font-style="italic">R² = ${fmt(a.R2, 3)} · R²aj = ${fmt(a.R2a, 3)} · ${a.P < .001 ? "P < 0,001" : "P = " + fmt(a.P, 3)} · n = ${a.n}</text>`; }
  if (d.um) { const a = Math.max(tx[0], ty[0]), b = Math.min(tx[tx.length - 1], ty[ty.length - 1]); if (b > a) s += `<line x1="${x(a)}" y1="${y(a)}" x2="${x(b)}" y2="${y(b)}" stroke="var(--muted)" stroke-dasharray="5 4"/><text class="ax" x="${x(b) - 4}" y="${y(b) + 14}" text-anchor="end">1:1</text>`; }
  P.forEach(p => { const c = (tc[p.trt] || ["#777"])[0]; s += `<circle cx="${x(p.x)}" cy="${y(p.y)}" r="5" fill="${c}" opacity=".85"><title>${esc(p.id)}: ${fmt(p.x, 3)} × ${fmt(p.y, 2)}</title></circle>`; });
  Object.values(tc).forEach(([c, n], j) => s += `<rect x="${R + 16}" y="${T + j * 20}" width="10" height="10" rx="5" fill="${c}"/><text x="${R + 32}" y="${T + j * 20 + 9}">${esc(n)}</text>`);
  return s + "</svg>";
}
/* fechamento do dossel: cobertura (CC) de cada tratamento ao longo dos voos e quando chega a 80% */
const META_CC = 80;
async function closureSection(fl, alpha) {
  const st = await Promise.all(fl.map(f => getStats(f.id, "CC", alpha).catch(() => null)));
  const dias = fl.map(f => f.data_voo ? Date.parse(f.data_voo + "T12:00:00") / 864e5 : null), temData = dias.every(v => v != null);
  const rows = S.trial.tratamentos.map(t => {
    const v = st.map(a => { const g = a && a.grupos.find(g => g.code === t.code); return g ? g.media : null; });
    let quando = null, antes = false;
    for (let i = 0; i < v.length; i++) { if (v[i] == null) continue; if (v[i] >= META_CC) { if (i === 0) { antes = true; quando = 0; break; } const j = i - 1; if (v[j] == null) { quando = i; break; } quando = j + (META_CC - v[j]) / (v[i] - v[j]); break; } }
    let txt;
    if (quando == null) {
      const mx = Math.max(...v.filter(x => x != null)); txt = `ainda não (${fmt(mx, 1)}%)`;
      const n = v.length - 1, ok = temData && n >= 1 && v[n] != null && v[n - 1] != null && v[n] > v[n - 1] && dias[n] > dias[n - 1];
      if (ok) { const taxa = (v[n] - v[n - 1]) / (dias[n] - dias[n - 1]), dd = dias[n] + (META_CC - v[n]) / taxa; txt += `; no ritmo atual, por volta de ${new Date(dd * 864e5).toLocaleDateString("pt-BR")}`; }
    }
    else if (antes) txt = `já no 1º voo (${esc(fl[0].rotulo)})`;
    else if (temData) { const i0 = Math.floor(quando), fr = quando - i0, dd = dias[i0] + fr * ((dias[i0 + 1] ?? dias[i0]) - dias[i0]); const dt = new Date(dd * 864e5); txt = dt.toLocaleDateString("pt-BR") + ` (${Math.round(dd - dias[0])} dias após o 1º voo)`;
      const ga = gdVoo(fl[i0]), gb = gdVoo(fl[Math.min(fl.length - 1, i0 + 1)]); if (ga != null && gb != null) txt += `, com ${fmt(ga + fr * (gb - ga), 0)} graus-dia`; }
    else { const i0 = Math.floor(quando); txt = fr2(quando) ? `entre ${esc(fl[i0].rotulo)} e ${esc(fl[Math.min(fl.length - 1, i0 + 1)].rotulo)}` : esc(fl[i0].rotulo); }
    const ganho = v.filter(x => x != null); return { t, v, txt, dif: ganho.length > 1 ? ganho[ganho.length - 1] - ganho[0] : null };
  });
  const ch = await lineChart(fl, "CC", alpha, META_CC);
  return `<h3>Fechamento do dossel</h3><div class="card"><p class="hint" style="margin-top:0">Cobertura vegetal (CC) de cada tratamento em cada voo. A linha tracejada marca ${META_CC}% de cobertura, quando o dossel é considerado fechado.${temData ? "" : " Preencha a data dos voos para ver a data estimada."}</p>${ch}
    <div class="tw"><table class="res"><thead><tr><th>Tratamento</th>${fl.map(f => `<th>${esc(f.rotulo)}${gdVoo(f) != null ? `<small style="display:block;font-weight:400">${fmt(gdVoo(f), 0)} GD</small>` : ""}</th>`).join("")}<th>Ganho no período</th><th style="text-align:left">Chega a ${META_CC}%</th></tr></thead><tbody>` +
    rows.map(r => `<tr><td>${esc((r.t.sigla || r.t.code) + " · " + (r.t.nome || ""))}</td>${r.v.map(x => `<td>${x == null ? "–" : fmt(x, 1)}</td>`).join("")}<td>${r.dif == null ? "–" : (r.dif > 0 ? "+" : "") + fmt(r.dif, 1) + " p.p."}</td><td style="text-align:left">${r.txt}</td></tr>`).join("") + `</tbody></table></div></div>`;
}
const fr2 = q => q - Math.floor(q) > 0.001;
function niceTicks(lo, hi, n = 5) { if (lo === hi) { lo -= 1; hi += 1; } const st0 = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(st0)), st = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= st0); const a = Math.floor(lo / st) * st, b = Math.ceil(hi / st) * st, o = []; for (let v = a; v <= b + st / 2; v += st) o.push(+v.toFixed(10)); return o; }
function barChart(A, ix, sig) {
  const G = A.grupos, W = 900, H = 300, L = 60, R = W - 14, T = 22, B = H - 44, vals = G.flatMap(g => [g.media + (g.desvio || 0)]);
  let lo = Math.min(0, ...G.map(g => g.media)), hi = Math.max(...vals); const tk = niceTicks(lo, hi); lo = tk[0]; hi = tk[tk.length - 1];
  const y = v => B - (v - lo) / (hi - lo) * (B - T), gw = (R - L) / G.length, bw = Math.min(70, gw * .6);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Média por tratamento">`;
  tk.forEach(t => s += `<line class="gl" x1="${L}" x2="${R}" y1="${y(t)}" y2="${y(t)}"/><text class="ax" x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${fmt(t, Math.abs(t) < 1 && t !== 0 ? 2 : Math.abs(t) < 10 ? 1 : 0)}</text>`);
  G.forEach((g, i) => {
    const cx = L + gw * i + gw / 2, y0 = y(Math.max(lo, 0)), ym = y(g.media);
    s += `<rect x="${cx - bw / 2}" y="${Math.min(y0, ym)}" width="${bw}" height="${Math.abs(y0 - ym)}" rx="3" fill="${g.ctrl ? "var(--muted)" : "var(--green)"}" opacity="${g.ctrl ? .55 : .9}"><title>${esc(g.nome)}: ${fmt(g.media, ix.d)}</title></rect>`;
    if (g.desvio) { const yt = y(g.media + g.desvio), yl = y(Math.max(lo, g.media - g.desvio)); s += `<line x1="${cx}" x2="${cx}" y1="${yt}" y2="${yl}" stroke="var(--fg)" stroke-width="1.2"/><line x1="${cx - 6}" x2="${cx + 6}" y1="${yt}" y2="${yt}" stroke="var(--fg)"/><line x1="${cx - 6}" x2="${cx + 6}" y1="${yl}" y2="${yl}" stroke="var(--fg)"/>`; }
    s += `<text x="${cx}" y="${y(g.media + (g.desvio || 0)) - 7}" text-anchor="middle" font-weight="600">${fmt(g.media, ix.d)} ${sig && g.letras ? g.letras : ""}</text><text x="${cx}" y="${B + 18}" text-anchor="middle" font-weight="600">${esc(g.sigla || g.code)}</text>`;
  });
  return s + "</svg>";
}
const PAL = ["#1d8a3a", "#155fa6", "#d4563a", "#8a5cc2", "#e0a11b", "#1e9fa8", "#7a7f78", "#c2417e", "#5a8f1d", "#3d4fb8"];
function diffChart(A, ix) {
  const G = A.grupos.filter(g => !g.ctrl && g.ganho != null);
  if (!A.grupos.some(g => g.ctrl) || !G.length) return "";
  const lo = Math.min(0, ...G.map(g => g.ganho)), hi = Math.max(0, ...G.map(g => g.ganho)), sp = (hi - lo) || 1, u = ix.u === "%" ? "p.p." : ix.u;
  // espaço para o rótulo do lado em que a barra cresce, sem cobrir o nome do tratamento
  const W = 900, rowH = 34, T = 10, H = T * 2 + rowH * G.length + 20, L = 80 + (lo < 0 ? 220 : 0), R = W - (hi > 0 ? 220 : 30), x = v => L + (v - lo) / sp * (R - L);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Diferença em relação à testemunha">`;
  s += `<line x1="${x(0)}" x2="${x(0)}" y1="${T - 4}" y2="${H - 22}" stroke="var(--fg)" stroke-width="1.2"/><text class="ax" x="${x(0)}" y="${H - 6}" text-anchor="middle">testemunha</text>`;
  G.forEach((g, i) => {
    const y = T + i * rowH, good = ix.inv ? g.ganho < 0 : g.ganho > 0, c = g.ganho === 0 ? "var(--muted)" : good ? "var(--green)" : "#c0392b";
    s += `<text x="70" y="${y + rowH / 2 + 4}" text-anchor="end" font-weight="600">${esc(g.sigla || g.code)}</text>`;
    s += `<rect x="${Math.min(x(0), x(g.ganho))}" y="${y + 6}" width="${Math.max(1, Math.abs(x(g.ganho) - x(0)))}" height="${rowH - 12}" rx="3" fill="${c}" opacity=".9"><title>${esc(g.nome)}</title></rect>`;
    const lab = `${g.ganho > 0 ? "+" : ""}${fmt(g.ganho, ix.d)}${u ? " " + u : ""}${g.ganho_pct != null ? ` (${g.ganho_pct > 0 ? "+" : ""}${fmt(g.ganho_pct, 1)}%)` : ""}${g.letras && A.P < A.alpha ? " " + g.letras : ""}`;
    s += `<text x="${g.ganho >= 0 ? x(g.ganho) + 8 : x(g.ganho) - 8}" y="${y + rowH / 2 + 4}" text-anchor="${g.ganho >= 0 ? "start" : "end"}">${lab}</text>`;
  });
  return s + "</svg>";
}
async function lineChart(fl, k, alpha, ref, dif) {
  const stats = await Promise.all(fl.map(f => getStats(f.id, k, alpha).catch(() => null)));
  const W = 900, H = 300, L = 60, R = W - 150, T = 16, B = H - 40;
  const series = S.trial.tratamentos.filter(t => !(dif && t.ctrl)).map((t, ti) => ({ t, c: PAL[S.trial.tratamentos.indexOf(t) % PAL.length], pts: stats.map(a => { const g = a && a.grupos.find(g => g.code === t.code); return g ? (dif ? g.ganho : g.media) : null; }) })).filter(s => s.pts.some(v => v != null));
  const all = series.flatMap(s => s.pts.filter(v => v != null)); if (!all.length) return "";
  if (ref != null) all.push(ref);
  const tk = niceTicks(Math.min(...all), Math.max(...all)), lo = tk[0], hi = tk[tk.length - 1];
  const gds = fl.map(gdVoo), porGd = gds.every(g => g != null) && Math.max(...gds) > Math.min(...gds), g0 = Math.min(...gds), g1 = Math.max(...gds);
  const y = v => B - (v - lo) / (hi - lo) * (B - T), x = i => L + 20 + (R - L - 40) * (porGd ? (gds[i] - g0) / (g1 - g0) : i / (fl.length - 1));
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Evolução do índice entre os voos">`;
  tk.forEach(t => s += `<line class="gl" x1="${L}" x2="${R}" y1="${y(t)}" y2="${y(t)}"/><text class="ax" x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${fmt(t, Math.abs(t) < 10 ? 2 : 0)}</text>`);
  fl.forEach((f, i) => s += `<text class="ax" x="${x(i)}" y="${B + 20}" text-anchor="middle">${esc(f.rotulo)}${porGd ? " · " + fmt(gds[i], 0) + " GD" : ""}</text>`);
  if (porGd) s += `<text class="ax" x="${(L + R) / 2}" y="${H - 2}" text-anchor="middle">eixo em graus-dia acumulados (Tb ${fmt(S.trial.graus_dia.tb, 0)} °C)</text>`;
  if (ref != null) s += `<line x1="${L}" x2="${R}" y1="${y(ref)}" y2="${y(ref)}" stroke="var(--fg)" stroke-dasharray="5 4" opacity=".6"/><text class="ax" x="${R - 4}" y="${y(ref) - 6}" text-anchor="end">${dif ? "testemunha" : ref + "%"}</text>`;
  series.forEach((se, j) => {
    const pts = se.pts.map((v, i) => v == null ? null : [x(i), y(v)]).filter(Boolean);
    s += `<polyline points="${pts.map(p => p.join(",")).join(" ")}" fill="none" stroke="${se.c}" stroke-width="2.2"/>` + pts.map(p => `<circle cx="${p[0]}" cy="${p[1]}" r="3.5" fill="${se.c}"/>`).join("");
    s += `<rect x="${R + 16}" y="${T + j * 20}" width="10" height="10" rx="2" fill="${se.c}"/><text x="${R + 32}" y="${T + j * 20 + 9}">${esc(se.t.sigla || se.t.code)}</text>`;
  });
  return s + "</svg>";
}
$("expXlsx").onclick = () => download(`/api/ensaios/${S.trial.id}/exportar.xlsx?alpha=${$("rAlpha").value}&teste=${curTest()}`, `ensaio-${S.trial.id}.xlsx`);
$("expCsv").onclick = () => download(`/api/ensaios/${S.trial.id}/parcelas.csv`, `ensaio-${S.trial.id}-parcelas.csv`);
$("copyTsv").onclick = () => {
  const t = $("trtTable"); if (!t) return; const txt = [...t.rows].map(r => [...r.cells].map(c => c.innerText.trim()).join("\t")).join("\n");
  navigator.clipboard.writeText(txt).then(() => toast("Tabela copiada. Cole no Excel."), () => toast("Não consegui copiar. Selecione a tabela e use Ctrl+C."));
};

/* ---------------------------------------------------------------- início */
(async () => {
  if (PUB) { abrirPublico(); return; }
  if (!API.token) { showLogin(); return; }
  try { ME = await API.get("/api/auth/eu"); loadSatFontes(); openList(); } catch (_) { showLogin(); }
})();

/* ---------------------------------------------------------------- relatório do cliente */
let relSeq = 0;
async function relCarregar() {
  const seq = ++relSeq;
  $("relErr").textContent = ""; $("relVars").innerHTML = '<span class="hint">Carregando as variáveis…</span>'; $("pubView").innerHTML = "";
  const lento = setTimeout(() => { if (seq === relSeq && !$("relVars").querySelector("input")) $("relVars").innerHTML = '<span class="hint">Carregando as variáveis… o servidor está demorando um pouco.</span>'; }, 6000);
  try {
    const o = await API.get(`/api/ensaios/${S.trial.id}/relatorio/opcoes`);
    if (seq !== relSeq) return;
    if (!o.disponiveis.length) { $("relVars").innerHTML = '<span class="hint">Ainda não há voos processados nem avaliações de campo.</span>'; return; }
    $("relVars").innerHTML = o.disponiveis.map(v => `<label class="chip"><input type="checkbox" value="${esc(v.k)}"${o.padrao.includes(v.k) ? " checked" : ""}> ${esc(v.nome)}<small>${v.origem === "drone" ? "drone" : "campo"}</small></label>`).join("");
    const dr = o.disponiveis.filter(v => v.origem === "drone");
    $("relMapa").innerHTML = '<option value="">Automático</option>' + dr.map(v => `<option value="${esc(v.k)}">${esc(v.nome)}</option>`).join("");
    const pl = (await API.get(`/api/ensaios/${S.trial.id}/publico`)).link;
    if (seq !== relSeq) return;
    renderPub(pl);
    if (pl) { if (pl.vars) $("relVars").querySelectorAll("input").forEach(x => x.checked = pl.vars.includes(x.value)); if (pl.teste) $("relTest").value = pl.teste; if (pl.alpha) $("relAlpha").value = String(pl.alpha); if (pl.mapa) $("relMapa").value = pl.mapa; if (pl.correl) $("relCorrel").value = pl.correl; if (pl.modelo) $("relModelo").value = pl.modelo; if (pl.imagens) $("relImgs").value = pl.imagens; }
  } catch (e) {
    if (seq !== relSeq) return;
    if (!$("relVars").querySelector("input")) {
      $("relVars").innerHTML = `<span class="hint">Não foi possível carregar as variáveis (${esc(e.message || "sem conexão")}).</span> <button class="btn" type="button" id="relRetry">Tentar de novo</button>`;
      $("relRetry").onclick = relCarregar;
    } else $("relErr").textContent = e.message;
  } finally { clearTimeout(lento); }
}
$("expRel").onclick = () => {
  $("relAlpha").value = "0.05";
  $("relDlg").showModal(); $("relDlg").scrollTop = 0;
  relCarregar();
};
$("relCancel").onclick = () => $("relDlg").close();
$("relX").onclick = () => $("relDlg").close();
// toque fora da janela fecha (o Esc o próprio navegador já fecha)
$("relDlg").addEventListener("click", e => {
  if (e.target !== $("relDlg")) return;
  const r = $("relDlg").getBoundingClientRect();
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) $("relDlg").close();
});
$("relDlg").addEventListener("close", () => { relSeq++; });
$("relPdf").onclick = async () => {
  const ks = [...$("relVars").querySelectorAll("input:checked")].map(x => x.value);
  if (!ks.length) { $("relErr").textContent = "Escolha pelo menos uma variável."; return; }
  const q = new URLSearchParams({ teste: $("relTest").value, alpha: $("relAlpha").value, formato: $("relFmt").value, correl: $("relCorrel").value, modelo: $("relModelo").value, imagens: $("relImgs").value });
  if ($("relMapa").value) q.set("mapa", $("relMapa").value);
  ks.forEach(k => q.append("vars", k));
  const b = $("relPdf"); b.disabled = true; b.textContent = "Gerando PDF…"; $("relErr").textContent = "";
  await flushSave();
  const nome = "Laudo - " + (S.trial.nome || "ensaio").normalize("NFKD").replace(/[^A-Za-z0-9 ._-]+/g, "").trim().slice(0, 60) + ".pdf";
  await download(`/api/ensaios/${S.trial.id}/relatorio.pdf?${q}`, nome);
  b.disabled = false; b.textContent = "Baixar PDF";
};
function relOpts() {
  return { vars: [...$("relVars").querySelectorAll("input:checked")].map(x => x.value), teste: $("relTest").value, alpha: +$("relAlpha").value, mapa: $("relMapa").value || null, correl: $("relCorrel").value, modelo: $("relModelo").value, imagens: $("relImgs").value };
}
function pubUrl(l) { return l.url || (location.origin + l.caminho); }
function renderPub(l) {
  const v = $("pubView");
  if (!l) { v.innerHTML = `<button class="btn" type="button" id="pubNew">Criar link</button>`; $("pubNew").onclick = pubSave; return; }
  const local = !l.url && /^(localhost|127\.|\[::1\])/.test(location.hostname);
  v.innerHTML = `<div class="lnkrow"><input readonly id="pubUrl" value="${esc(pubUrl(l))}"><button class="btn" type="button" id="pubCopy">Copiar</button><a class="btn" href="${esc(pubUrl(l))}" target="_blank" rel="noopener">Abrir</a></div>
    <div class="btns" style="margin:8px 0 0"><button class="btn" type="button" id="pubUpd">Usar as opções de agora</button><button class="btn" type="button" id="pubOff" style="color:var(--neg)">Desligar link</button></div>
    ${local ? '<p class="hint">Este endereço só abre neste computador. Configure LINK_BASE com o endereço da nuvem.</p>' : ""}`;
  $("pubCopy").onclick = () => navigator.clipboard.writeText(pubUrl(l)).then(() => toast("Link copiado"), () => { $("pubUrl").select(); toast("Selecione e copie com Ctrl+C"); });
  $("pubUpd").onclick = pubSave;
  $("pubOff").onclick = async () => { try { const r = await API.del(`/api/ensaios/${S.trial.id}/publico`); S.trial.ficha = r.ficha; renderPub(null); toast("Link desligado"); } catch (e) { toast(e.message); } };
}
async function pubSave() {
  const o = relOpts(); if (!o.vars.length) { $("relErr").textContent = "Escolha pelo menos uma variável."; return; }
  try { await flushSave(); const r = await API.post(`/api/ensaios/${S.trial.id}/publico`, o); S.trial.ficha = r.ficha; renderPub(r.link); toast("Link pronto"); } catch (e) { toast(e.message); }
}
$("relForm").onsubmit = async ev => {
  ev.preventDefault();
  const ks = [...$("relVars").querySelectorAll("input:checked")].map(x => x.value);
  if (!ks.length) { $("relErr").textContent = "Escolha pelo menos uma variável."; return; }
  const q = new URLSearchParams({ teste: $("relTest").value, alpha: $("relAlpha").value, formato: $("relFmt").value, correl: $("relCorrel").value, modelo: $("relModelo").value });
  if ($("relMapa").value) q.set("mapa", $("relMapa").value);
  q.set("imagens", $("relImgs").value);
  ks.forEach(k => q.append("vars", k));
  const w = window.open("", "_blank");
  if (w) w.document.write("<p style='font:16px sans-serif;padding:24px'>Gerando o relatório…</p>");
  try {
    const r = await API.req("GET", `/api/ensaios/${S.trial.id}/relatorio.html?${q}`, undefined, true);
    const url = URL.createObjectURL(new Blob([await r.text()], { type: "text/html" }));
    if (w) w.location = url; else location.assign(url);
    $("relDlg").close();
  } catch (e) { if (w) w.close(); $("relErr").textContent = e.message; }
};

/* ---------------------------------------------------------------- laudo do Caderno (Word) */
const LW = { info: null, seq: 0 };
const LW_PADRAO = ["CC", "VARI", "GLI", "NGRDI", "ExG", "ALT", "FALHA"];
function lwModoCom() { return $("lwCom").checked; }
function lwFecha() { $("lwDlg").close(); }
$("expLaudo").onclick = () => {
  $("lwErr").textContent = ""; $("lwPend").innerHTML = "";
  if (!$("lwData").value) $("lwData").value = new Date().toISOString().slice(0, 10);
  $("lwDlg").showModal(); $("lwDlg").scrollTop = 0;
  if (LW.info && LW.tid !== S.trial.id) { LW.info = null; $("lwCad").value = ""; lwRender(); }
  if (!LW.info && !$("lwCad").files.length) lwLer(null, true);
};
function lwGuardadoTxt(g) {
  if (!g) return "";
  const d = g.em ? new Date(g.em).toLocaleDateString("pt-BR") : "";
  return `Usando o Caderno já guardado neste ensaio: <b>${esc(g.nome)}</b>${d ? " (" + d + ")" : ""}. Para usar outro, escolha o arquivo acima.`;
}
$("lwCancel").onclick = lwFecha; $("lwX").onclick = lwFecha;
$("lwDlg").addEventListener("click", e => {
  if (e.target !== $("lwDlg")) return;
  const r = $("lwDlg").getBoundingClientRect();
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) lwFecha();
});
$("lwCad").onchange = () => { const f = $("lwCad").files[0]; LW.info = null; lwRender(); if (f) lwLer(f, false); };
/* lê o Caderno enviado agora ou, sem arquivo, o que já está guardado no ensaio (importado antes) */
async function lwLer(f, guardado) {
  const seq = ++LW.seq;
  $("lwErr").textContent = ""; $("lwPend").innerHTML = "";
  if (guardado) {
    $("lwGuard").innerHTML = "";
    let g = null;
    try { g = (await API.get(`/api/ensaios/${S.trial.id}/caderno`)).caderno; } catch (_) { }
    if (seq !== LW.seq || !g) return;
  }
  $("lwResumo").innerHTML = '<p class="hint">Lendo o Caderno…</p>';
  try {
    await flushSave();
    const fd = new FormData(); if (f) fd.append("caderno", f);
    const info = await API.upload(`/api/ensaios/${S.trial.id}/laudo-caderno/ler`, fd);
    if (seq !== LW.seq) return;
    $("lwGuard").innerHTML = lwGuardadoTxt(guardado ? info.guardado : null);
    LW.info = info; LW.tid = S.trial.id;
    if (info.teste && info.teste.k) { $("lwTest").value = info.teste.k; const a = String(info.teste.nivel / 100); if ([...$("lwAlpha").options].some(o => o.value === a)) $("lwAlpha").value = a; }
    const e = info.empresa || [];
    ["lwEmp0", "lwEmp1", "lwEmp2", "lwEmp3"].forEach((id, i) => $(id).value = e[i] || "");
    $("lwEmpNota").textContent = info.empresa ? (info.logo ? "Identificada no cadastro do gerador, com logo. Só mude se quiser outra." : "Identificada no cadastro do gerador, mas sem logo: envie o logo abaixo.")
      : "O Caderno não identifica a empresa. Preencha para sair na capa (senão fica XX em amarelo).";
    $("lwEmp").open = !info.empresa || !info.logo;
    $("lwVars").innerHTML = info.indices.map(v => `<label class="chip"><input type="checkbox" value="${esc(v.k)}"${LW_PADRAO.includes(v.k) ? " checked" : ""}> ${esc(v.nome)}</label>`).join("")
      || '<span class="hint">Nenhum voo processado neste ensaio.</span>';
    $("lwVoos").innerHTML = info.voos.map(v => `<label class="chip"><input type="checkbox" value="${v.id}" checked> ${esc(v.rotulo)}<small>${v.vars.length} índices</small></label>`).join("");
    $("lwMapa").innerHTML = '<option value="">Primeiro índice marcado</option><option value="-">Sem mapa</option>' + info.indices.map(v => `<option value="${esc(v.k)}">${esc(v.nome)}</option>`).join("");
    if (info.indices.some(v => v.k === "CC")) $("lwMapa").value = "CC";
  } catch (err) { if (seq === LW.seq) { $("lwResumo").innerHTML = ""; $("lwErr").textContent = err.message; } }
  lwRender();
}
document.querySelectorAll('input[name="lwModo"]').forEach(r => r.onchange = lwRender);
function lwRender() {
  const I = LW.info, com = lwModoCom();
  $("lwOpts").hidden = !I; $("lwOk").disabled = !I; $("lwFen").hidden = !com;
  if (!I) { if (!$("lwCad").files.length) { $("lwResumo").innerHTML = ""; $("lwGuard").innerHTML = ""; } return; }
  if ($("lwCad").files.length) $("lwGuard").innerHTML = "";
  const linhas = [["Ensaio", I.mapa], ["Empresa", I.empresa ? I.empresa[0] : "não identificada no Caderno"], ["Cultura", [I.cultura, I.cultivar].filter(Boolean).join(" · ")],
    ["Delineamento", `${I.delineamento || "–"} · ${I.n_rep || "?"} repetições · parcela ${I.parcela || "–"}`],
    ["Tratamentos", I.trats.map(t => `T${t.t} ${t.nome}${t.dose && t.dose !== "-" ? " (" + t.dose + ")" : ""}`).join("; ")],
    ["Avaliações", I.aval.join("; ") || "–"], ["Teste no Caderno", I.teste ? `${I.teste.nome} a ${I.teste.nivel}%` : "não informado (escolha abaixo)"],
    ["Clima", I.clima ? I.clima + " dias" : "sem dados"],
    ["Textos do ensaio", I.textos ? "introdução, discussão e conclusões já escritos para este ensaio" + (I.ia ? " (ou pela IA, se marcar abaixo)" : "")
      : I.ia ? "escritos pela IA a partir dos resultados (ou automáticos, se desmarcar abaixo)" : "automáticos (revisar no Word)"]];
  $("lwIaBox").hidden = !I.ia;
  if (LW.iaPara !== I) { $("lwIa").checked = !I.textos; LW.iaPara = I; }
  $("lwIaCfg").hidden = !(ME.admin && !I.ia);
  let h = `<table><tbody>${linhas.map(r => `<tr><th>${esc(r[0])}</th><td>${esc(r[1])}</td></tr>`).join("")}</tbody></table>`;
  if (com && I.aviso_trats) h += `<div class="aviso">${esc(I.aviso_trats)}</div>`;
  else if (com && !I.voos.length) h += '<div class="aviso">Este ensaio ainda não tem voo processado. Processe um voo ou gere sem fenotipagem.</div>';
  $("lwResumo").innerHTML = h;
}
$("lwIaSalvar").onclick = async () => {
  const k = $("lwIaChave").value.trim(); if (!k) { $("lwErr").textContent = "Cole a chave da API."; return; }
  const b = $("lwIaSalvar"); b.disabled = true; $("lwErr").textContent = "";
  try {
    const r = await API.req("PUT", "/api/laudo-ia", { chave: k });
    $("lwIaChave").value = "";
    if (LW.info) LW.info.ia = r.ativa;
    lwRender(); toast("Chave salva. Os próximos laudos saem com textos escritos pela IA.");
  } catch (e) { $("lwErr").textContent = e.message; }
  b.disabled = false;
};
$("lwForm").onsubmit = async ev => {
  ev.preventDefault();
  const I = LW.info, f = $("lwCad").files[0]; if (!I) return;
  const com = lwModoCom(), fd = new FormData();
  if (f) fd.append("caderno", f);
  fd.append("teste", $("lwTest").value); fd.append("alpha", $("lwAlpha").value);
  fd.append("fenotipagem", com ? "true" : "false"); fd.append("emissao", $("lwData").value || "");
  if (com) {
    const ks = [...$("lwVars").querySelectorAll("input:checked")].map(x => x.value), vs = [...$("lwVoos").querySelectorAll("input:checked")].map(x => x.value);
    if (!ks.length) { $("lwErr").textContent = "Escolha pelo menos um índice."; return; }
    if (!vs.length) { $("lwErr").textContent = "Escolha pelo menos um voo."; return; }
    ks.forEach(k => fd.append("vars", k)); vs.forEach(v => fd.append("voos", v));
    const m = $("lwMapa").value; fd.append("mapa", m === "-" ? "" : m);
    if (m === "-") fd.append("sem_mapa", "true");
  }
  const emp = ["lwEmp0", "lwEmp1", "lwEmp2", "lwEmp3"].map(id => $(id).value.trim());
  if (emp[0] && JSON.stringify(emp) !== JSON.stringify((I.empresa || []).concat(["", "", "", ""]).slice(0, 4))) emp.forEach(x => fd.append("empresa", x));
  if ($("lwLogo").files[0]) fd.append("logo", $("lwLogo").files[0]);
  const ia = I.ia && $("lwIa").checked; if (ia) fd.append("ia", "true");
  const b = $("lwOk"); b.disabled = true; b.textContent = ia ? "A IA está escrevendo os textos…" : "Gerando o Word…"; $("lwErr").textContent = ""; $("lwPend").innerHTML = "";
  try {
    await flushSave();
    const r = await API.req("POST", `/api/ensaios/${S.trial.id}/laudo-caderno.docx`, fd, true);
    let nome = "Relatorio (RASCUNHO).docx", pend = [], conf = [];
    try { nome = decodeURIComponent(r.headers.get("X-Nome") || "") || nome; pend = JSON.parse(decodeURIComponent(r.headers.get("X-Pendencias") || "[]")); conf = JSON.parse(decodeURIComponent(r.headers.get("X-Conferir") || "[]")); } catch (_) { }
    const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = nome;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    $("lwPend").innerHTML = pend.length ? `<div class="aviso"><b>Laudo baixado.</b> Ficou XX em amarelo no Word para completar:<ul>${pend.map(p => `<li>${esc(p)}</li>`).join("")}</ul></div>`
      : '<div class="aviso" style="background:var(--surface-2);color:var(--fg)">Laudo baixado, sem pendências.</div>';
    if (conf.length) $("lwPend").innerHTML += `<div class="aviso" id="lwConf"><b>Pontos a conferir no texto.</b> O laudo não foi alterado; veja se os dados sustentam estas partes:<ul>${conf.map(p => `<li>${esc(p)}</li>`).join("")}</ul></div>`;
    toast("Laudo em Word baixado");
  } catch (e) { $("lwErr").textContent = e.message; }
  b.disabled = false; b.textContent = "Gerar Word";
};

// instalação como aplicativo (precisa de HTTPS ou localhost)
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => { });

/* ---------------------------------------------------------------- link do cliente */
async function abrirPublico() {
  document.body.classList.add("publico");
  await openTrial(0, "mapa");
  if (!S.trial) return;
  $("nav").hidden = $("topbar").hidden = true; document.body.classList.remove("shell");
  const t = S.trial;
  $("pubTitle").textContent = t.nome || "Ensaio";
  $("pubSub").textContent = [t.cultura, t.variedade, t.local, t.cliente].filter(Boolean).join(" · ");
  $("pubRel").href = `/p/${encodeURIComponent(PUB)}/relatorio`; $("pubPdf").href = `/p/${encodeURIComponent(PUB)}/relatorio.pdf`;
  $("pubCor").href = `/p/${encodeURIComponent(PUB)}/correlacoes`; $("pubCor").hidden = !(t.campo || []).length;
  const av = (t.publico && t.publico.analises) || [];
  $("pubAv").href = `/p/${encodeURIComponent(PUB)}/analises`; $("pubAv").hidden = !av.length;
  if (av.length) {
    const curto = { falhas: "falhas", biplot: "biplot", previsao: "TCH previsto", selecao: "ranking", multivariada: "índices juntos", calibracao: "doença estimada" };
    $("pubAv").textContent = "Análises: " + av.map(a => curto[a.k] || a.nome).join(", ");
  }
  if (t.publico && t.publico.teste) $("rTest").value = t.publico.teste;
  document.title = (t.nome || "Ensaio") + " · INOVAAGRO";
  loadSatFontes();
  $("pubToggle").onclick = () => document.body.classList.toggle("pub-fechado");
  if (innerWidth < 700) document.body.classList.add("pub-fechado");
  fitView(); pubFit();
}
// no computador o painel fica à esquerda: centraliza o ensaio no espaço livre ao lado dele
function pubFit() {
  const f = curFlight(); if (!f || innerWidth < 700 || document.body.classList.contains("pub-fechado")) return;
  const W = cv.width / DPR, H = cv.height / DPR, L = 330, s = Math.min((W - L - 20) / f.previa_w, (H - 20) / f.previa_h) * .96;
  S.view = { s, tx: L + (W - L - f.previa_w * s) / 2, ty: (H - f.previa_h * s) / 2 }; draw();
}
