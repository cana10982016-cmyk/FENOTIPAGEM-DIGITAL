/* Conversa com o app (a página do Avalia não pode chamar o app direto). Só usa as rotas da sincronização. */
const APP = "__APP__";
const blob = async (b64, tipo) => (await fetch(`data:${tipo};base64,${b64}`)).blob();
async function chama(rota, opt) {
  const { chave } = await chrome.storage.local.get("chave");
  if (!chave) throw new Error("desligada");
  const r = await fetch(APP + rota, { ...opt, method: "POST", credentials: "omit", headers: { ...(opt.headers || {}), Authorization: "Bearer " + chave } });
  if (r.status === 401) await chrome.storage.local.remove("chave"); // desligada no app
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "O app respondeu " + r.status);
  return j;
}
const json = (rota, corpo) => chama(rota, { headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo) });
const ACOES = {
  lista: m => json("/api/avalia/lista", { estudos: m.estudos }),
  falha: m => json(`/api/avalia/estudo/${m.id}/falha`, { erro: m.erro }),
  async estudo(m) {
    const f = new FormData();
    f.append("caderno", await blob(m.caderno, "application/octet-stream"), "Caderno.docx");
    if (m.planilha) f.append("planilha", await blob(m.planilha, "application/octet-stream"), "planilha.xls");
    if (m.plano) f.append("plano", m.plano);
    return chama(`/api/avalia/estudo/${m.id}`, { body: f, headers: { "X-Etapa": m.etapa } });
  },
};
chrome.runtime.onMessage.addListener((m, quem, volta) => {
  if (quem.id !== chrome.runtime.id || !ACOES[m.acao]) return;
  ACOES[m.acao](m).then(r => volta({ ok: r }), e => volta({ erro: e.message }));
  return true;
});
