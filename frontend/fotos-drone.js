"use strict";
/* INOVAAGRO Fenotipagem — conferência das fotos do drone antes de montar o ortomosaico.
   Lê a posição (GPS), a altura, o rumo da câmera e a data gravados em cada foto (EXIF e XMP da DJI),
   descobre de qual ensaio e de que dia é o voo e procura buracos na cobertura da área. Tudo no navegador:
   só os primeiros 128 KB de cada foto são lidos, então a conferência leva poucos segundos. */

const FD_CAM = { sw: 13.2, sh: 8.8, f: 8.38 }; // DJI Air 2S (lente de 22 mm equivalente)
const FD_BOM = 5;
const FD_PITCH_MAX = -60; // fotos com a câmera mais levantada que isso ficam de fora
const fdGsdCm = alt => alt * FD_CAM.sw / (FD_CAM.f * 5472) * 100; // cm por pixel do Air 2S a essa altura // fotos que enxergam cada ponto para o OpenDroneMap montar sem falhas

/* ---------------------------------------------------------------- leitura dos metadados */
function fdExif(buf) {
  const dv = new DataView(buf), out = {};
  if (dv.byteLength < 4 || dv.getUint16(0) !== 0xFFD8) return out;
  let p = 2;
  while (p + 4 <= dv.byteLength) {
    if (dv.getUint8(p) !== 0xFF) break;
    const mk = dv.getUint8(p + 1), len = dv.getUint16(p + 2);
    if (mk === 0xDA || mk === 0xD9) break;
    if (mk === 0xE1 && p + 10 <= dv.byteLength && dv.getUint32(p + 4) === 0x45786966) { lerTiff(dv, p + 10, Math.min(dv.byteLength, p + 2 + len), out); break; }
    p += 2 + len;
  }
  return out;
}

function lerTiff(dv, t0, fim, out) {
  const le = dv.getUint16(t0) === 0x4949;
  const u16 = o => dv.getUint16(o, le), u32 = o => dv.getUint32(o, le);
  const ok = o => o >= t0 && o < fim;
  const ifd = off => {
    const o = t0 + off, tags = {};
    if (!ok(o + 2)) return tags;
    const n = u16(o);
    for (let i = 0; i < n; i++) {
      const e = o + 2 + i * 12; if (!ok(e + 12)) break;
      const tag = u16(e), tipo = u16(e + 2), cnt = u32(e + 4), tam = [0, 1, 1, 2, 4, 8, 1, 1, 2, 4, 8, 4, 8][tipo] || 1;
      const vo = cnt * tam > 4 ? t0 + u32(e + 8) : e + 8;
      if (!ok(vo) || !ok(vo + cnt * tam - 1)) continue;
      if (tipo === 2) { let s = ""; for (let k = 0; k < cnt - 1; k++) s += String.fromCharCode(dv.getUint8(vo + k)); tags[tag] = s; }
      else if (tipo === 5) { const v = []; for (let k = 0; k < cnt; k++) { const d = u32(vo + 8 * k + 4); v.push(d ? u32(vo + 8 * k) / d : 0); } tags[tag] = v; }
      else if (tipo === 3) tags[tag] = cnt === 1 ? u16(vo) : null;
      else if (tipo === 4) tags[tag] = cnt === 1 ? u32(vo) : null;
      else if (tipo === 1 || tipo === 7) tags[tag] = dv.getUint8(vo);
    }
    return tags;
  };
  const i0 = ifd(u32(t0 + 4));
  if (i0[0x0110]) out.modelo = i0[0x0110];
  const ex = i0[0x8769] ? ifd(i0[0x8769]) : {};
  const dt = ex[0x9003] || i0[0x0132];
  if (dt) out.quando = dt;
  if (i0[0x8825]) {
    const g = ifd(i0[0x8825]), dms = v => v && v.length === 3 ? v[0] + v[1] / 60 + v[2] / 3600 : null;
    const la = dms(g[2]), lo = dms(g[4]);
    if (la != null && lo != null && (la || lo)) { out.lat = g[1] === "S" ? -la : la; out.lon = g[3] === "W" ? -lo : lo; }
    if (g[6] && g[6].length) out.alt_abs = (g[5] === 1 ? -1 : 1) * g[6][0];
  }
}

function fdXmp(txt) {
  const v = k => { const m = txt.match(new RegExp(`drone-dji:${k}(?:="|>)\\s*([-+]?\\d+(?:\\.\\d+)?)`)); return m ? +m[1] : null; };
  return { lat: v("GpsLatitude"), lon: v("GpsLong(?:t)?itude"), alt_rel: v("RelativeAltitude"), yaw: v("GimbalYawDegree") ?? v("FlightYawDegree"), pitch: v("GimbalPitchDegree") };
}

// metadados de uma foto a partir dos primeiros bytes do arquivo
function fdMeta(buf) {
  const ex = fdExif(buf);
  let txt = ""; const b = new Uint8Array(buf);
  for (let i = 0; i < b.length; i += 8192) txt += String.fromCharCode.apply(null, b.subarray(i, i + 8192));
  const x = txt.includes("drone-dji:") ? fdXmp(txt) : {};
  const m = { lat: x.lat ?? ex.lat ?? null, lon: x.lon ?? ex.lon ?? null, alt_rel: x.alt_rel, yaw: x.yaw, pitch: x.pitch, modelo: ex.modelo || "" };
  if (m.lat === 0 && m.lon === 0) m.lat = m.lon = null;
  const q = (ex.quando || "").match(/^(\d{4}):(\d\d):(\d\d) (\d\d):(\d\d):(\d\d)/);
  if (q) { m.data = `${q[1]}-${q[2]}-${q[3]}`; m.t = Date.UTC(+q[1], q[2] - 1, +q[3], +q[4], +q[5], +q[6]); }
  return m;
}

/* ---------------------------------------------------------------- geometria */
function fdProj(lat0, lon0) {
  const r = lat0 * Math.PI / 180, ky = 111132.92 - 559.82 * Math.cos(2 * r), kx = 111412.84 * Math.cos(r);
  return { to: ([lat, lon]) => [(lon - lon0) * kx, (lat - lat0) * ky], from: ([x, y]) => [lat0 + y / ky, lon0 + x / kx] };
}
function fdDentro([x, y], P) {
  let d = false;
  for (let i = 0, j = P.length - 1; i < P.length; j = i++) { const [xi, yi] = P[i], [xj, yj] = P[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) d = !d; }
  return d;
}
function fdHull(pts) {
  const p = pts.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (p.length < 3) return p;
  const cr = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lo = [], up = [];
  for (const q of p) { while (lo.length >= 2 && cr(lo[lo.length - 2], lo[lo.length - 1], q) <= 0) lo.pop(); lo.push(q); }
  for (const q of p.slice().reverse()) { while (up.length >= 2 && cr(up[up.length - 2], up[up.length - 1], q) <= 0) up.pop(); up.push(q); }
  return lo.slice(0, -1).concat(up.slice(0, -1));
}
// área do ensaio como [w, s, e, n] a partir do plano de voo, do croqui ou dos voos já enviados
function fdRegiao(t) {
  const pts = [];
  const pv = t.ajustes && t.ajustes.plano_voo && t.ajustes.plano_voo.area;
  if (pv && pv.length >= 3) pv.forEach(([la, lo]) => pts.push([lo, la]));
  const c = t.croqui;
  if (c && c.kind === "lonlat" && c.corners) c.corners.forEach(p => pts.push(p));
  (t.voos || []).forEach(f => { if (f.limites) { const [w, s, e, n] = f.limites; pts.push([w, s], [e, n]); } });
  if (!pts.length) return null;
  return [Math.min(...pts.map(p => p[0])), Math.min(...pts.map(p => p[1])), Math.max(...pts.map(p => p[0])), Math.max(...pts.map(p => p[1]))];
}

/* ---------------------------------------------------------------- análise */
// fotos: [{nome, meta}], o: {area: [[lat,lon]...] | null, alt: altura do plano, baterias: nº do plano}
function fdAnalisar(fotos, o) {
  o = o || {};
  const r = { total: fotos.length, avisos: [], enviar: [], fora: [] };
  const geo = fotos.filter(f => f.meta && f.meta.lat != null);
  r.sem_gps = fotos.length - geo.length;
  // data do voo: a mais comum; fotos de outro dia ficam de fora
  const dias = {};
  fotos.forEach(f => { const d = f.meta && f.meta.data; if (d) dias[d] = (dias[d] || 0) + 1; });
  const ordem = Object.entries(dias).sort((a, b) => b[1] - a[1]);
  r.data = ordem.length ? ordem[0][0] : "";
  r.outros_dias = ordem.slice(1).map(([d, n]) => ({ data: d, n }));
  // fotos no chão ou na subida/descida (bem abaixo da altura do voo) não ajudam e atrapalham o OpenDroneMap
  const alts = geo.filter(f => f.meta.alt_rel != null && (!r.data || f.meta.data === r.data)).map(f => f.meta.alt_rel).sort((a, b) => a - b);
  r.alt = alts.length ? alts[Math.floor(alts.length / 2)] : null;
  fotos.forEach(f => {
    const m = f.meta || {};
    let motivo = "";
    if (r.data && m.data && m.data !== r.data) motivo = "dia";
    else if (r.alt != null && m.alt_rel != null && m.alt_rel < r.alt * 0.6) motivo = "baixa";
    // câmera olhando para o horizonte: a foto pega céu e casas de longe e o OpenDroneMap "derrete" o mosaico
    else if (m.pitch != null && m.pitch > FD_PITCH_MAX) motivo = "inclinada";
    if (motivo) r.fora.push({ nome: f.nome, motivo }); else r.enviar.push(f);
  });
  r.baixas = r.fora.filter(f => f.motivo === "baixa").length;
  r.tortas = r.fora.filter(f => f.motivo === "inclinada").length;
  // resolução que o ortomosaico vai ter: a das fotos (GSD) na altura do voo
  r.gsd_cm = r.alt != null && r.alt > 2 ? fdGsdCm(r.alt) : null;
  const usar = r.enviar.filter(f => f.meta && f.meta.lat != null);
  r.inclinadas = usar.filter(f => f.meta.pitch != null && f.meta.pitch > -75).length;
  // baterias: um intervalo de mais de 2 minutos entre fotos seguidas é uma troca de bateria
  const ts = r.enviar.map(f => f.meta && f.meta.t).filter(t => t != null).sort((a, b) => a - b);
  r.baterias = ts.length ? 1 + ts.slice(1).filter((t, i) => t - ts[i] > 120000).length : 0;
  if (ts.length) r.duracao_min = (ts[ts.length - 1] - ts[0]) / 60000;
  r.pontos = usar.map(f => [f.meta.lat, f.meta.lon]);
  if (usar.length) r.centro = [usar.reduce((s, f) => s + f.meta.lat, 0) / usar.length, usar.reduce((s, f) => s + f.meta.lon, 0) / usar.length];
  // cobertura: cada ponto da área precisa aparecer em várias fotos para o mosaico fechar
  if (usar.length >= 3) {
    const pj = fdProj(r.centro[0], r.centro[1]);
    const fotosM = usar.map(f => {
      const h = f.meta.alt_rel != null && f.meta.alt_rel > 2 ? f.meta.alt_rel : (o.alt || 40), th = (f.meta.yaw || 0) * Math.PI / 180;
      const [x, y] = pj.to([f.meta.lat, f.meta.lon]);
      return { x, y, s: Math.sin(th), c: Math.cos(th), hw: h * FD_CAM.sw / FD_CAM.f / 2, hh: h * FD_CAM.sh / FD_CAM.f / 2 };
    });
    const usaPlano = o.area && o.area.length >= 3;
    const P = usaPlano ? o.area.map(pj.to) : fdHull(fotosM.map(f => [f.x, f.y]));
    r.area_ref = usaPlano ? "plano" : "fotos";
    const xs = P.map(p => p[0]), ys = P.map(p => p[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const passo = Math.max(1, Math.sqrt((x1 - x0) * (y1 - y0) / 15000));
    let n = 0, sem = 0, fraco = 0;
    const cel = [];
    const nx = Math.ceil((x1 - x0) / passo), ny = Math.ceil((y1 - y0) / passo);
    for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
      const x = x0 + (i + 0.5) * passo, y = y0 + (j + 0.5) * passo;
      if (!fdDentro([x, y], P)) continue;
      n++;
      let k = 0;
      for (const f of fotosM) {
        const dx = x - f.x, dy = y - f.y;
        if (Math.abs(dx * f.c - dy * f.s) <= f.hw && Math.abs(dx * f.s + dy * f.c) <= f.hh && ++k >= FD_BOM) break;
      }
      if (k === 0) { sem++; cel.push([x, y, 0, i, j]); } else if (k < FD_BOM) { fraco++; cel.push([x, y, k, i, j]); }
    }
    r.passo = passo;
    r.cobertura = { n, sem: n ? sem / n : 0, fraco: n ? fraco / n : 0 };
    // grade para desenhar no mapa: célula (i, j) a partir do canto sudoeste; k = nº de fotos (0 = buraco)
    const sw = pj.from([x0, y0]), ne = pj.from([x0 + nx * passo, y0 + ny * passo]);
    r.grade = { limites: [sw, ne], nx, ny, cel: cel.map(c => [c[3], c[4], c[2]]) };
    // ponto médio dos buracos, para dizer onde fica
    const buracos = cel.filter(c => c[2] === 0);
    if (buracos.length) {
      const cx = buracos.reduce((s, c) => s + c[0], 0) / buracos.length, cy = buracos.reduce((s, c) => s + c[1], 0) / buracos.length;
      const mx = (x0 + x1) / 2, my = (y0 + y1) / 2, dx = cx - mx, dy = cy - my;
      const lado = Math.hypot(dx, dy) < 0.15 * Math.max(x1 - x0, y1 - y0) ? "veja em vermelho no mapa" : "mais no lado " + ["norte", "nordeste", "leste", "sudeste", "sul", "sudoeste", "oeste", "noroeste"][Math.round(((Math.atan2(dx, dy) * 180 / Math.PI + 360) % 360) / 45) % 8];
      r.buraco_onde = lado;
    }
  }
  // avisos em linguagem simples
  const pct = x => `${Math.round(x * 1000) / 10}`.replace(".", ",") + "%";
  if (r.sem_gps === fotos.length) r.avisos.push(["warn", "As fotos não têm GPS. Não deu para conferir a cobertura nem reconhecer o ensaio, e o mosaico sai sem georreferência."]);
  else if (r.sem_gps) r.avisos.push(["warn", `${r.sem_gps} foto(s) estão sem GPS.`]);
  if (r.outros_dias.length) r.avisos.push(["warn", `Havia fotos de outro dia (${r.outros_dias.map(d => `${d.n} de ${d.data.split("-").reverse().join("/")}`).join(", ")}). Elas ficam de fora: cada voo deve ter fotos de um dia só.`]);
  if (r.baixas) r.avisos.push(["", `${r.baixas} foto(s) tiradas bem abaixo da altura do voo (decolagem ou pouso) ficam de fora.`]);
  if (r.tortas) r.avisos.push(["warn", `${r.tortas} foto(s) com a câmera levantada, olhando para o horizonte, ficam de fora. Elas pegam céu e construções de longe e deformam o mosaico.`]);
  if (r.inclinadas) r.avisos.push(["warn", `${r.inclinadas} foto(s) com a câmera inclinada (não apontada para baixo). Confira a câmera a −90° na missão do Litchi.`]);
  if (o.alt && r.alt != null && Math.abs(r.alt - o.alt) > Math.max(3, o.alt * 0.15)) r.avisos.push(["warn", `As fotos foram tiradas a ${Math.round(r.alt)} m, mas o plano de voo é de ${o.alt} m. Se o terreno for plano, a missão importada no Litchi pode estar desatualizada.`]);
  if (o.baterias > 1 && r.baterias && r.baterias < o.baterias) r.avisos.push(["warn", `O plano de voo tem ${o.baterias} baterias, mas as fotos parecem de ${r.baterias}. Veja se faltou a pasta de alguma bateria.`]);
  if (r.cobertura) {
    const c = r.cobertura, ref = r.area_ref === "plano" ? "da área do plano de voo" : "da área voada";
    if (c.sem > 0.005) r.avisos.push(["err", `Faltam fotos em ${pct(c.sem)} ${ref} (${r.buraco_onde}). Nessa parte o mosaico vai ficar com buraco. Se der, voe de novo só esse trecho e envie todas as fotos juntas.`]);
    if (c.fraco > 0.05) r.avisos.push(["warn", `Em ${pct(c.fraco)} ${ref} cada ponto aparece em menos de 5 fotos (em amarelo no mapa). O OpenDroneMap pode deixar esses trechos falhados.`]);
    if (c.sem <= 0.005 && c.fraco <= 0.05) r.avisos.push(["ok", `Cobertura boa: ${pct(1 - c.sem - c.fraco)} ${ref} aparece em 5 fotos ou mais.`]);
  }
  r.grave = r.avisos.some(a => a[0] === "err");
  return r;
}

// qual ensaio contém o centro das fotos (com folga de 100 m)
function fdQualEnsaio(centro, ensaios) {
  if (!centro) return null;
  const [lat, lon] = centro, fl = 100 / 111000, fx = fl / Math.cos(lat * Math.PI / 180);
  const hits = ensaios.filter(t => t.regiao).map(t => {
    const [w, s, e, n] = t.regiao;
    const dentro = lon >= w - fx && lon <= e + fx && lat >= s - fl && lat <= n + fl;
    return dentro ? { t, d: Math.hypot((lon - (w + e) / 2) / fx, (lat - (s + n) / 2) / fl) } : null;
  }).filter(Boolean).sort((a, b) => a.d - b.d);
  return hits.length ? hits[0].t : null;
}

if (typeof module !== "undefined") module.exports = { fdExif, fdXmp, fdMeta, fdAnalisar, fdQualEnsaio, fdRegiao, fdHull, fdDentro };

/* ---------------------------------------------------------------- tela (Voos de drone › Montar a partir das fotos) */
if (typeof document !== "undefined" && document.getElementById("fdBox")) (function () {
  let map = null, camada = null, atual = null;

  function leaflet() {
    if (window.L) return Promise.resolve(window.L);
    return new Promise((ok, erro) => {
      const css = document.createElement("link"); css.rel = "stylesheet"; css.href = "vendor/leaflet/leaflet.css"; document.head.appendChild(css);
      const s = document.createElement("script"); s.src = "vendor/leaflet/leaflet.js"; s.onload = () => ok(window.L); s.onerror = () => erro(new Error("sem mapa"));
      document.head.appendChild(s);
    });
  }

  async function lerTodas(fotos, aoAvancar) {
    const out = new Array(fotos.length); let i = 0, feitos = 0;
    const um = async () => {
      while (i < fotos.length) {
        const k = i++, f = fotos[k];
        let meta = null;
        if (/\.jpe?g$/i.test(f.name)) { try { meta = fdMeta(await f.slice(0, 131072).arrayBuffer()); } catch { meta = null; } }
        out[k] = { nome: f.name, file: f, meta: meta || {} };
        if (++feitos % 10 === 0) aoAvancar(feitos);
      }
    };
    await Promise.all([um(), um(), um(), um(), um(), um()]);
    return out;
  }

  const fecha = () => { $("fdBox").hidden = true; atual = null; };
  const dataBR = d => d ? d.split("-").reverse().join("/") : "";

  async function conferir(arquivos) {
    const fotos = arquivos.filter(f => /\.(jpe?g|tiff?|png|dng)$/i.test(f.name));
    if (fotos.length < 5) { toast(fotos.length ? "São necessárias pelo menos 5 fotos." : "Nenhuma foto encontrada nessa pasta."); return; }
    const box = $("fdBox"); box.hidden = false; $("odmProg").hidden = true;
    $("fdRes").innerHTML = `<div class="status run">Conferindo as fotos: lendo GPS, altura e data de ${fotos.length} fotos…</div>`;
    $("fdBtns").innerHTML = ""; $("fdMapW").hidden = true;
    const lidas = await lerTodas(fotos, n => { const s = $("fdRes").querySelector(".status"); if (s) s.textContent = `Conferindo as fotos: ${n} de ${fotos.length}…`; });
    let ensaios = [];
    try { ensaios = await API.get("/api/ensaios"); } catch { ensaios = []; }
    atual = { lidas, ensaios };
    analisar();
  }

  function analisar() {
    const { lidas, ensaios } = atual;
    const pv = (S.trial.ajustes || {}).plano_voo || {};
    let baterias = 0;
    if (pv.area && pv.area.length >= 3 && typeof pvPlanejar === "function") { try { const p = pvPlanejar(pv.area, pv); baterias = p ? p.partes.length : 0; } catch { baterias = 0; } }
    const r = fdAnalisar(lidas, { area: pv.area && pv.area.length >= 3 ? pv.area : null, alt: pv.area ? pv.alt : null, baterias });
    atual.r = r;
    // de qual ensaio são as fotos
    const lista = ensaios.map(t => t.id === S.trial.id ? Object.assign({}, t, { regiao: fdRegiao(S.trial) }) : t);
    const dono = fdQualEnsaio(r.centro, lista), regAqui = fdRegiao(S.trial);
    let ensaioMsg = "";
    if (r.centro && dono && dono.id !== S.trial.id) ensaioMsg = `<div class="status err"><b>Pelo GPS, estas fotos são do ensaio “${esc(dono.nome)}”</b>, não deste. <div class="btns" style="margin:6px 0 0"><button class="btn primary" type="button" data-ir="${dono.id}">Enviar para “${esc(dono.nome)}”</button></div></div>`;
    else if (r.centro && dono) ensaioMsg = `<div class="status ok">As fotos são da área deste ensaio.</div>`;
    else if (r.centro && regAqui) ensaioMsg = `<div class="status warn">As fotos não caem na área deste ensaio (nem de outro ensaio cadastrado). Confira se escolheu a pasta certa.</div>`;
    // data do voo: vem das fotos
    if (r.data) { const antes = $("upDate").value; $("upDate").value = r.data; if (antes && antes !== r.data) r.avisos.unshift(["warn", `A data digitada (${dataBR(antes)}) foi trocada pela data gravada nas fotos (${dataBR(r.data)}).`]); }
    const resumo = [`<b>${r.enviar.length}</b> fotos`];
    if (r.data) resumo.push(`voo de <b>${dataBR(r.data)}</b>`);
    if (r.alt != null) resumo.push(`a ${Math.round(r.alt)} m`);
    if (r.gsd_cm) resumo.push(`o ortomosaico sai com cerca de <b>${fmt(r.gsd_cm, 1)} cm/px</b>`);
    if (r.baterias) resumo.push(r.baterias > 1 ? `${r.baterias} baterias` : "1 bateria");
    if (r.duracao_min) resumo.push(`${Math.round(r.duracao_min)} min de voo`);
    const cls = { err: "err", warn: "warn", ok: "ok", "": "" };
    $("fdRes").innerHTML = `<p style="margin:4px 0 8px">${resumo.join(" · ")}</p>` + ensaioMsg
      + r.avisos.map(([k, t]) => `<div class="status ${cls[k]}">${esc(t)}</div>`).join("");
    const enviarTxt = r.grave ? "Enviar mesmo assim e montar" : `Enviar ${r.enviar.length} fotos e montar`;
    $("fdBtns").innerHTML = `<button class="btn primary" type="button" data-enviar="1">${enviarTxt}</button><button class="btn" type="button" data-cancelar="1">Cancelar</button>`;
    desenhar(r);
  }

  async function desenhar(r) {
    if (!r.pontos.length) { $("fdMapW").hidden = true; return; }
    $("fdMapW").hidden = false;
    let L;
    try { L = await leaflet(); } catch { $("fdMapW").hidden = true; return; }
    if (!map) {
      map = L.map("fdMap", { preferCanvas: true, maxZoom: 21, attributionControl: true });
      L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", { maxNativeZoom: 19, maxZoom: 21, attribution: "Imagem © Esri" }).addTo(map);
    }
    setTimeout(() => map.invalidateSize(), 30);
    if (camada) camada.remove();
    camada = L.layerGroup().addTo(map);
    const pv = (S.trial.ajustes || {}).plano_voo || {};
    if (pv.area && pv.area.length >= 3) L.polygon(pv.area, { color: "#87b44b", weight: 2, fillOpacity: 0.05, interactive: false }).addTo(camada);
    const g = r.grade;
    if (g && g.cel.length) {
      const cv = document.createElement("canvas"); cv.width = g.nx; cv.height = g.ny;
      const cx = cv.getContext("2d");
      g.cel.forEach(([i, j, k]) => { cx.fillStyle = k === 0 ? "rgba(225,29,72,.7)" : "rgba(245,183,0,.55)"; cx.fillRect(i, g.ny - 1 - j, 1, 1); });
      L.imageOverlay(cv.toDataURL(), g.limites, { interactive: false, className: "fd-grade" }).addTo(camada);
    }
    r.pontos.forEach(p => L.circleMarker(p, { radius: 2.5, color: "#fff", weight: 1, fillColor: "#1a8cff", fillOpacity: 1, interactive: false }).addTo(camada));
    map.fitBounds(L.latLngBounds(r.pontos).pad(0.15));
  }

  $("fdBox").addEventListener("click", async e => {
    const b = e.target.closest("button"); if (!b || !atual) return;
    if (b.dataset.cancelar) fecha();
    else if (b.dataset.enviar) { const r = atual.r, fs = r.enviar.map(f => f.file); fecha(); sendPhotos(fs, r.data); }
    else if (b.dataset.ir) {
      const guarda = atual, id = +b.dataset.ir;
      await flushSave(); await openTrial(id, "imagens");
      atual = guarda; $("fdBox").hidden = false; analisar();
    }
  });

  window.conferirFotos = conferir;
})();
