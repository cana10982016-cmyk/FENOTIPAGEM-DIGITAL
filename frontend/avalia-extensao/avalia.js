/* Na página do Avalia, com a pessoa já logada: confere a lista de estudos e envia ao app os que ele pedir. Só lê e exporta. */
const CADA = 15 * 60e3;
const espera = ms => new Promise(r => setTimeout(r, ms));
const app = async m => { const r = await chrome.runtime.sendMessage(m); if (!r || r.erro) throw new Error(r ? r.erro : "sem resposta"); return r.ok; };
// a própria página do Avalia põe esta chave nas chamadas dela; aqui ela só volta para o Avalia
const chaveAvalia = () => performance.getEntriesByType("resource").map(r => { const u = new URL(r.name); return u.origin === location.origin && u.searchParams.get("api_front_key"); }).find(Boolean);
const json = async (url, k) => { const r = await fetch(`${url}${url.includes("?") ? "&" : "?"}api_front_key=${encodeURIComponent(k)}`, { credentials: "same-origin" }); if (!r.ok) throw new Error("o Avalia respondeu " + r.status); return r.json(); };
const arquivo = async (url, opt) => {
  const r = await fetch(url, { credentials: "same-origin", ...opt });
  if (!r.ok || !/attachment/i.test(r.headers.get("content-disposition") || "")) throw new Error("o Avalia não entregou o arquivo");
  const b = await r.blob();
  return new Promise((ok, no) => { const f = new FileReader(); f.onload = () => ok(f.result.split(",")[1]); f.onerror = () => no(f.error); f.readAsDataURL(b); });
};

async function envia(e, k) {
  const planej = await json("/avaliacao/getAvaliacaoPlanejamento?id=" + e.id, k);
  // descrição de cada avaliação (ex.: "15 DAA +2"): diz a folha avaliada, que a planilha não traz
  const plano = planej.map(a => ({ tipo: a.Avaliacao_Tipo || "", alvo: a.Alvo || "", av: (a.planejamento || []).map(p => ({ dias: String(p.Dias ?? ""), descricao: p.Descricao || "" })) }));
  const avs = [...new Set(planej.filter(a => a.idAlvo && a.idAvaliacao_tipo).map(a => a.idAlvo + "_" + a.idAvaliacao_tipo))];
  // mesmas opções que a tela do Avalia já traz marcadas em Caderno de Campo e em Exportar Avaliações > Dados Brutos
  const q = new URLSearchParams({ estatistica: "on", tipoEstat: "1", probabilidade: "5", transf_xls: "0", eff: "abbot", casas_decimais_caderno: "1", subtipoamostras: "padrao", exibe_foto_google: "0", gerarestatistica: avs.length ? "sim" : "nao" });
  const f = new FormData();
  for (const [n, v] of Object.entries({ radioExportarAvaliacoes: "2", radioExportMedias: "1", eficiencia: "abbot", casas_decimais_xls: "2", tipo_data: "data_planejada", formato_dados: "texto" })) f.append(n, v);
  for (const a of avs) {
    q.append(`estatisticas[${a}]`, a); q.append(`estatisticas_tipo_estat[${a}]`, "1"); q.append(`estatisticas_prob[${a}]`, "5"); q.append(`estatisticas_transf[${a}]`, "0");
    f.append(`aval[${a}]`, a);
  }
  const caderno = await arquivo(`/caderno/exportar/${e.id}?${q}`);
  const planilha = avs.length ? await arquivo(`/estudo/exportarXls/${e.id}?api_front_key=${encodeURIComponent(k)}`, { method: "POST", body: f }) : null;
  await app({ acao: "estudo", id: e.id, etapa: e.etapa, caderno, planilha, plano: JSON.stringify(plano) });
}

async function confere() {
  const { chave, ultima = 0 } = await chrome.storage.local.get(["chave", "ultima"]);
  if (!chave || Date.now() - ultima < CADA - 5e3) return; // desligada, ou outra aba acabou de conferir
  const k = chaveAvalia();
  if (!k || /^\/login/.test(location.pathname)) return;
  await chrome.storage.local.set({ ultima: Date.now() });
  const l = (await json("/estudo/getEstudos", k)).data.map(e => ({ id: String(e.idEstudo), nome: (e.protocolo || e.Codigo || "").trim(), etapa: e.Etapa || "", ativo: String(e.Situacao) === "1" }));
  const { enviar } = await app({ acao: "lista", estudos: l });
  for (const id of enviar) {
    const e = l.find(x => x.id === id);
    try { await envia(e, k); } catch (x) { await app({ acao: "falha", id, erro: x.message }).catch(() => { }); }
    await espera(2000);
  }
  if (enviar.length) await chrome.storage.local.set({ ultima: Date.now() - CADA + 60e3 }); // pode haver mais na fila: volta em 1 minuto
}
(async () => {
  for (; ;) {
    await espera(8000);
    try { await confere(); } catch (e) { console.info("Sincronização com a Fenotipagem:", e.message); }
    await espera(22000);
  }
})();
