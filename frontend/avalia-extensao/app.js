/* Na página do app: recebe a chave da sincronização quando a pessoa clica em Ligar, e avisa que a extensão está instalada. */
const responde = async () => {
  const { chave } = await chrome.storage.local.get("chave");
  postMessage({ tipo: "avalia-extensao", versao: chrome.runtime.getManifest().version, ligada: !!chave }, location.origin);
};
addEventListener("message", async e => {
  if (e.source !== window || e.origin !== location.origin || !e.data) return;
  if (e.data.tipo === "avalia-ola") responde();
  if (e.data.tipo === "avalia-chave") {
    if (typeof e.data.chave === "string" && e.data.chave) await chrome.storage.local.set({ chave: e.data.chave, ultima: 0 });
    else await chrome.storage.local.remove(["chave", "ultima"]);
    responde();
  }
});
