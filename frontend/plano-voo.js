"use strict";
/* INOVAAGRO Fenotipagem — plano de voo de mapeamento para o DJI Air 2S.
   Calcula as linhas do voo (vai e volta) sobre a área do ensaio e gera a missão para o app Litchi (CSV),
   que é um dos apps que voam missões por pontos no Air 2S. O DJI Fly não tem missão de mapeamento. */

const PV_DRONES = {
  air2s: { nome: "DJI Air 2S", sw: 13.2, sh: 8.8, f: 8.38, iw: 5472, ih: 3648, bateria_min: 31, util_min: 18, intervalo_s: 2.5 },
};
const PV_PADRAO = { drone: "air2s", alt: 40, fo: 80, so: 75, margem: 10, ang: null, vmax: 6, area: null };

/* ---------------------------------------------------------------- cálculo (sem tela, testável) */
function pvProj(lat0, lon0) {
  const r = lat0 * Math.PI / 180;
  const ky = 111132.92 - 559.82 * Math.cos(2 * r) + 1.175 * Math.cos(4 * r);
  const kx = 111412.84 * Math.cos(r) - 93.5 * Math.cos(3 * r);
  return { to: ([lat, lon]) => [(lon - lon0) * kx, (lat - lat0) * ky], from: ([x, y]) => [lat0 + y / ky, lon0 + x / kx] };
}

function pvAreaM2(P) { let a = 0; for (let i = 0; i < P.length; i++) { const [x1, y1] = P[i], [x2, y2] = P[(i + 1) % P.length]; a += x1 * y2 - x2 * y1; } return Math.abs(a) / 2; }

// recorta o polígono numa faixa lo ≤ v ≤ hi (Sutherland–Hodgman com dois semiplanos)
function pvClip(P, lo, hi) {
  const cut = (pts, keep, edge) => {
    const out = [];
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i], b = pts[(i + 1) % pts.length], ka = keep(a), kb = keep(b);
      if (ka) out.push(a);
      if (ka !== kb) { const t = (edge - a[1]) / (b[1] - a[1]); out.push([a[0] + t * (b[0] - a[0]), edge]); }
    }
    return out;
  };
  return cut(cut(P, p => p[1] >= lo, lo), p => p[1] <= hi, hi);
}

function pvPlanejar(area, o) {
  o = Object.assign({}, PV_PADRAO, o || {});
  const cam = PV_DRONES[o.drone] || PV_DRONES.air2s;
  if (!area || area.length < 3) return null;
  const lat0 = area.reduce((s, p) => s + p[0], 0) / area.length, lon0 = area.reduce((s, p) => s + p[1], 0) / area.length;
  const pj = pvProj(lat0, lon0), P = area.map(pj.to);
  const gsd = o.alt * cam.sw / (cam.f * cam.iw);           // m por pixel
  const largura = gsd * cam.iw, comprimento = gsd * cam.ih; // pegada da foto: lado maior atravessado à linha
  const esp = largura * (1 - o.so / 100), dfoto = comprimento * (1 - o.fo / 100);
  // direção das linhas: a do maior lado da área (menos curvas), ou a escolhida
  let ang = o.ang;
  if (ang == null || !isFinite(ang)) {
    let best = -1;
    for (let i = 0; i < P.length; i++) { const [x1, y1] = P[i], [x2, y2] = P[(i + 1) % P.length], L = Math.hypot(x2 - x1, y2 - y1); if (L > best) { best = L; ang = (Math.atan2(x2 - x1, y2 - y1) * 180 / Math.PI + 360) % 180; } }
  }
  // ang = rumo da linha (graus a partir do norte, sentido horário). Eixo u ao longo da linha, v atravessado.
  const t = ang * Math.PI / 180, ux = Math.sin(t), uy = Math.cos(t), vx = Math.cos(t), vy = -Math.sin(t);
  const R = P.map(([x, y]) => [x * ux + y * uy, x * vx + y * vy]);
  const toXY = ([u, v]) => [u * ux + v * vx, u * uy + v * vy];
  const vmin = Math.min(...R.map(p => p[1])), vmax = Math.max(...R.map(p => p[1])), m = Math.max(0, +o.margem || 0);
  const n = Math.max(1, Math.ceil((vmax - vmin + 2 * m) / esp) + 1), meio = (vmin + vmax) / 2, v0 = meio - (n - 1) * esp / 2;
  const linhas = [];
  for (let i = 0; i < n; i++) {
    // faixa que a foto cobre (±meia distância entre linhas); linhas na margem usam a borda mais próxima da área
    const v = v0 + i * esp, c = v < vmin ? vmin : vmax;
    let lo = Math.max(vmin, v - esp / 2), hi = Math.min(vmax, v + esp / 2);
    if (lo >= hi) { lo = c === vmin ? vmin : vmax - esp / 2; hi = lo + esp / 2; }
    const pts = pvClip(R, lo, hi);
    if (!pts.length) continue;
    const a = Math.min(...pts.map(p => p[0])) - m, b = Math.max(...pts.map(p => p[0])) + m;
    linhas.push(linhas.length % 2 ? [[b, v], [a, v]] : [[a, v], [b, v]]);
  }
  const vel = Math.max(1, Math.min(o.vmax, Math.floor(dfoto / cam.intervalo_s * 10) / 10));
  const L = linhas.map(([a, b]) => Math.abs(b[0] - a[0]));
  const fotosLinha = L.map(l => Math.floor(l / dfoto) + 1);
  const trans = linhas.slice(1).map((ln, i) => Math.hypot(ln[0][0] - linhas[i][1][0], ln[0][1] - linhas[i][1][1]));
  const CURVA_S = 6, extra = 90 + 2 * o.alt / 3; // decolar, subir, ir ao 1º ponto, voltar e pousar
  // divide em baterias: cada uma voa linhas inteiras dentro do tempo útil
  const partes = []; let cur = null;
  linhas.forEach((ln, i) => {
    const tl = L[i] / vel + CURVA_S, tt = cur && cur.linhas.length ? trans[i - 1] / vel : 0;
    if (!cur || (cur.linhas.length && cur.s + tt + tl > cam.util_min * 60 - extra)) { cur = { linhas: [], idx: [], s: 0 }; partes.push(cur); }
    cur.s += (cur.linhas.length ? tt : 0) + tl; cur.linhas.push(ln); cur.idx.push(i);
  });
  partes.forEach(p => { p.s += extra; p.fotos = p.idx.reduce((s, i) => s + fotosLinha[i], 0); });
  const rumo = ([a, b]) => { const [x1, y1] = toXY(a), [x2, y2] = toXY(b); return (Math.atan2(x2 - x1, y2 - y1) * 180 / Math.PI + 360) % 360; };
  const geo = uv => pj.from(toXY(uv));
  partes.forEach(p => { p.pontos = []; p.linhas.forEach(ln => { const h = rumo(ln); p.pontos.push({ ll: geo(ln[0]), rumo: h, ini: true }, { ll: geo(ln[1]), rumo: h, ini: false }); }); });
  const dist = L.reduce((s, x) => s + x, 0) + trans.reduce((s, x) => s + x, 0);
  return {
    drone: cam, alt: o.alt, fo: o.fo, so: o.so, margem: m, ang: Math.round(ang * 10) / 10,
    gsd_cm: gsd * 100, largura, comprimento, esp, dfoto, vel, area_ha: pvAreaM2(P) / 1e4,
    n_linhas: linhas.length, comp_linha: L.length ? Math.max(...L) : 0, dist, fotos: fotosLinha.reduce((s, x) => s + x, 0),
    tempo_s: partes.reduce((s, p) => s + p.s, 0), partes, intervalo_s: cam.intervalo_s,
  };
}

// área do ensaio pelo Caderno: colunas × largura e linhas × comprimento da parcela ("8 X 6 m" = comprimento × largura)
function pvDimsCaderno(croqui, parcela) {
  const m = String(parcela || "").replace(/,/g, ".").match(/(\d+(?:\.\d+)?)\s*m?\s*[x×]\s*(\d+(?:\.\d+)?)/i);
  if (!m || !croqui || !(croqui.rows > 0) || !(croqui.cols > 0) || !(+m[1] > 0) || !(+m[2] > 0)) return null;
  return { w: croqui.cols * +m[2], l: croqui.rows * +m[1], cols: croqui.cols, rows: croqui.rows, comp: +m[1], larg: +m[2] };
}
// retângulo w × l (m) centrado em [lat, lon]; ang = rumo do comprimento, em graus a partir do norte, sentido horário
function pvRetangulo(centro, w, l, ang) {
  const pj = pvProj(centro[0], centro[1]), t = ang * Math.PI / 180, s = Math.sin(t), c = Math.cos(t);
  return [[-w / 2, l / 2], [w / 2, l / 2], [w / 2, -l / 2], [-w / 2, -l / 2]].map(([x, y]) => pj.from([x * c + y * s, y * c - x * s]));
}

const pvN = (x, d) => Number(x).toFixed(d);
// missão do Litchi (Mission Hub › Missões › Importar). Altura relativa à decolagem; foto a cada X m na linha.
function pvLitchiCsv(plano, parte) {
  const h = ["latitude", "longitude", "altitude(m)", "heading(deg)", "curvesize(m)", "rotationdir", "gimbalmode", "gimbalpitchangle"];
  for (let i = 1; i <= 15; i++) h.push(`actiontype${i}`, `actionparam${i}`);
  h.push("altitudemode", "speed(m/s)", "poi_latitude", "poi_longitude", "poi_altitude(m)", "poi_altitudemode", "photo_timeinterval", "photo_distinterval");
  const rows = [h.join(",")];
  parte.pontos.forEach((p, k) => {
    const acts = [];
    if (k === 0) acts.push([5, -90]);          // câmera para baixo
    if (!p.ini) acts.push([1, 0]);            // foto no fim da linha
    while (acts.length < 15) acts.push([-1, 0]);
    rows.push([pvN(p.ll[0], 8), pvN(p.ll[1], 8), pvN(plano.alt, 1), pvN(p.rumo, 1), 0, 0, 2, -90, ...acts.flat(),
      0, pvN(plano.vel, 1), 0, 0, 0, 0, -1, p.ini ? pvN(plano.dfoto, 1) : -1].join(","));
  });
  return rows.join("\n") + "\n";
}

function pvKml(plano, area, nome) {
  const e = s => String(s).replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  const ring = [...area, area[0]].map(p => `${pvN(p[1], 8)},${pvN(p[0], 8)},0`).join(" ");
  const rotas = plano.partes.map((p, i) => `<Placemark><name>Rota bateria ${i + 1}</name><styleUrl>#rota</styleUrl><LineString><altitudeMode>relativeToGround</altitudeMode><coordinates>${p.pontos.map(q => `${pvN(q.ll[1], 8)},${pvN(q.ll[0], 8)},${pvN(plano.alt, 1)}`).join(" ")}</coordinates></LineString></Placemark>`).join("");
  return `<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>${e(nome)}</name>
<Style id="area"><LineStyle><color>ff4bb487</color><width>2</width></LineStyle><PolyStyle><color>334bb487</color></PolyStyle></Style>
<Style id="rota"><LineStyle><color>ff1a8cff</color><width>2</width></LineStyle></Style>
<Placemark><name>Área do ensaio</name><styleUrl>#area</styleUrl><Polygon><outerBoundaryIs><LinearRing><coordinates>${ring}</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>
${rotas}</Document></kml>
`;
}

if (typeof module !== "undefined") module.exports = { pvPlanejar, pvLitchiCsv, pvKml, pvProj, pvClip, pvDimsCaderno, pvRetangulo, PV_DRONES };

/* ---------------------------------------------------------------- tela */
if (typeof document !== "undefined" && document.getElementById("vooView")) (function () {
  let map = null, L = null, lyArea = null, lyRota = null, lyPino = null, mover = null, lyEns = null, cadDims = null, cadSeq = 0, marks = [], desenhando = false, plano = null;
  const cfg = () => { const a = S.trial.ajustes || (S.trial.ajustes = {}); return a.plano_voo || (a.plano_voo = Object.assign({}, PV_PADRAO)); };
  const F = { pvAlt: "alt", pvFo: "fo", pvSo: "so", pvMargem: "margem", pvVmax: "vmax" };

  function carregarLeaflet() {
    if (window.L) return Promise.resolve(window.L);
    return new Promise((ok, erro) => {
      const css = document.createElement("link"); css.rel = "stylesheet"; css.href = "vendor/leaflet/leaflet.css"; document.head.appendChild(css);
      const s = document.createElement("script"); s.src = "vendor/leaflet/leaflet.js"; s.onload = () => ok(window.L); s.onerror = () => erro(new Error("Não consegui carregar o mapa. Veja a internet."));
      document.head.appendChild(s);
    });
  }

  function coord(s) {
    s = String(s || "").trim(); if (!s) return null;
    if (/^-?\d+([.,]\d+)?$/.test(s)) return +s.replace(",", ".");
    const nums = s.replace(/,/g, ".").match(/\d+(\.\d+)?/g); if (!nums) return null;
    const v = +nums[0] + (nums[1] ? +nums[1] / 60 : 0) + (nums[2] ? +nums[2] / 3600 : 0);
    return (/[SWO]/i.test(s) || s.startsWith("-") ? -1 : 1) * v;
  }
  const croquiArea = () => { const c = S.trial.croqui || {}; return c.kind === "lonlat" && c.corners && c.corners.length === 4 ? c.corners.map(([lon, lat]) => [lat, lon]) : null; };

  async function render() {
    const c = cfg();
    for (const [id, k] of Object.entries(F)) $(id).value = c[k];
    $("pvAng").value = c.ang == null ? "" : c.ang;
    $("pvCroqui").disabled = !croquiArea();
    $("pvCroquiDica").hidden = !!croquiArea();
    try { L = await carregarLeaflet(); } catch (e) { $("pvMapMsg").textContent = e.message; $("pvMapMsg").hidden = false; calc(); return; }
    if (!map) {
      map = L.map("pvMap", { zoomControl: true, maxZoom: 21, doubleClickZoom: false });
      L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", { maxNativeZoom: 19, maxZoom: 21, attribution: "Imagem © Esri" }).addTo(map);
      map.on("click", e => { if (!desenhando) return; const a = cfg().area || (cfg().area = []); a.push([e.latlng.lat, e.latlng.lng]); desenharArea(); calc(); });
    }
    setTimeout(() => map.invalidateSize(), 50);
    const a = c.area && c.area.length >= 3 ? c.area : croquiArea();
    if (!c.area && a) c.area = a.map(p => p.slice());
    cadSeq++; cadDims = null; $("pvCadBox").hidden = true; $("pvCaderno").disabled = false;
    desenharArea(); desenharPino(); calc();
    enquadrar();
  }

  /* ponto do ensaio pelas coordenadas do Caderno (Lat./Long.); fica salvo no plano de voo */
  function pontoValido(lat, lon) {
    lat = coord(lat); lon = coord(lon);
    return lat != null && lon != null && Math.abs(lat) <= 90 && Math.abs(lon) <= 180 && (lat || lon) ? [lat, lon] : null;
  }
  function desenharPino() {
    if (!map) return;
    if (lyPino) lyPino.remove(); lyPino = null;
    const p = cfg().ponto; if (!p) return;
    // a ponta do pino (canto de baixo, depois de girar 45°) cai em cima da coordenada
    lyPino = L.marker(p, { interactive: false, keyboard: false, icon: L.divIcon({ className: "", html: '<i class="pv-pino"></i>', iconSize: [20, 20], iconAnchor: [10, 24] }) }).addTo(map);
  }
  function cadMostra(txt, botao) { $("pvCadSt").textContent = txt; $("pvCadOutro").textContent = botao || "Usar outro Caderno (.docx)"; $("pvCadArea").hidden = true; $("pvCadBox").hidden = false; }
  const temArea = () => { const a = cfg().area; return !!(a && a.length >= 3); };
  // monta (ou refaz) a área retangular do Caderno em volta do ponto
  function montarRet() {
    const c = cfg(), d = cadDims; if (!d || !c.ponto) return;
    pararDesenho();
    c.ret = { c: c.ponto.slice(), w: d.w, l: d.l, ang: 0, folga: 15, txt: `${d.cols} colunas × ${fmt(d.larg, 1)} m e ${d.rows} linhas × ${fmt(d.comp, 1)} m, como no Caderno, sem contar carreadores.` };
    $("pvCadArea").hidden = true; aplicarRet(); save(); enquadrar();
  }
  // a área do voo é o ensaio mais a margem de erro da posição (GPS, e o ponto que pode não ser o centro)
  const retArea = r => pvRetangulo(r.c, r.w + 2 * r.folga, r.l + 2 * r.folga, r.ang), retEnsaio = r => pvRetangulo(r.c, r.w, r.l, r.ang);
  function aplicarRet() { const c = cfg(); c.area = retArea(c.ret); desenharArea(); calc(); }
  function soltarRet() { delete cfg().ret; if (mover) mover.remove(); if (lyEns) lyEns.remove(); mover = lyEns = null; $("pvRetBox").hidden = true; }
  function pararDesenho() { desenhando = false; $("pvDesenhar").textContent = "Desenhar no mapa"; $("pvDesenhar").classList.remove("on"); if (map) map.getContainer().style.cursor = ""; }
  function desenharRet() {
    if (mover) mover.remove(); if (lyEns) lyEns.remove(); mover = lyEns = null;
    const r = cfg().ret; $("pvRetBox").hidden = !r; if (!r) return;
    $("pvRetTxt").textContent = `${r.txt} O Caderno não diz a direção nem se o ponto é o centro ou um canto: gire aqui e arraste o botão verde do mapa até o tracejado cair em cima do ensaio. A margem de erro aumenta a área voada em volta dele.`;
    for (const [id, k] of [["pvRetW", "w"], ["pvRetL", "l"], ["pvRetFolga", "folga"], ["pvRetAng", "ang"]]) if (document.activeElement !== $(id)) $(id).value = r[k];
    $("pvRetAngV").textContent = r.ang + "°";
    if (r.folga > 0) lyEns = L.polygon(retEnsaio(r), { color: "#fff", weight: 2, dashArray: "6 5", fill: false, interactive: false }).addTo(map);
    mover = L.marker(r.c, { draggable: true, zIndexOffset: 500, title: "Arraste para mover a área", icon: L.divIcon({ className: "pv-mover", html: "✥", iconSize: [30, 30] }) }).addTo(map);
    mover.on("drag", e => {
      r.c = [e.latlng.lat, e.latlng.lng]; const a = cfg().area = retArea(r);
      lyArea && lyArea.setLatLngs(a); lyEns && lyEns.setLatLngs(retEnsaio(r)); marks.forEach((m, i) => m.setLatLng(a[i])); calc(true);
    });
    mover.on("dragend", () => { aplicarRet(); save(); });
  }
  function irAoPonto(p, fonte) {
    cfg().ponto = p; save(); desenharPino(); map.setView(p, 18);
    const tem = temArea(), d = cadDims;
    if (d && !tem) montarRet();
    cadMostra(`Mapa em lat. ${fmt(p[0], 6)} · long. ${fmt(p[1], 6)} (${fonte}). ${tem ? "A área que já existia continua onde estava." : d ? "Área e plano calculados: confira abaixo e ajuste no satélite." : "Use Desenhar no mapa para marcar os cantos: faltou o croqui ou o tamanho da parcela do Caderno."}`);
    $("pvCadArea").hidden = !(d && tem);
  }
  // sem arquivo: usa o Caderno guardado no ensaio e, se não houver, as coordenadas da ficha
  async function localizarCaderno(arq) {
    if (!map) { toast("O mapa ainda não carregou"); return; }
    const t = S.trial, seq = ++cadSeq, url = `/api/ensaios/${t.id}/caderno`, vale = () => seq === cadSeq && S.trial && S.trial.id === t.id;
    $("pvCaderno").disabled = true; cadDims = null; cadMostra("Lendo as coordenadas do Caderno…");
    let msg = "";
    try {
      const g = arq ? null : (await API.get(url)).caderno;
      if (arq || g) {
        const fd = new FormData(); if (arq) fd.append("caderno", arq);
        const info = await API.upload(url + "/ler", fd), fi = info.ensaio.ficha || {};
        if (!vale()) return;
        cadDims = pvDimsCaderno(info.ensaio.croqui, info.parcela);
        const p = pontoValido(fi.latitude, fi.longitude);
        if (p) { irAoPonto(p, arq ? arq.name : g.nome); return; }
        msg = "Este Caderno está sem Lat. e Long. preenchidas.";
      } else msg = "Este ensaio ainda não tem Caderno guardado nem coordenadas na ficha.";
    } catch (e) { msg = e.message; } finally { if (vale()) $("pvCaderno").disabled = false; }
    if (!vale()) return;
    const f = S.trial.ficha || {}, p = arq ? null : pontoValido(f.latitude, f.longitude);
    if (p) irAoPonto(p, "ficha do ensaio"); else cadMostra(`${msg} Escolha o Caderno do ensaio (.docx).`, "Escolher Caderno (.docx)");
  }

  function enquadrar() {
    const a = cfg().area;
    if (a && a.length) { map.fitBounds(L.latLngBounds(a).pad(0.12)); return; }
    const fi = S.trial.ficha || {}, p = cfg().ponto || pontoValido(fi.latitude, fi.longitude);
    const f = (S.flights || []).find(x => x.limites);
    if (f) { const [w, s, e, n] = f.limites; map.fitBounds([[s, w], [n, e]]); }
    else if (p) map.setView(p, 17);
    else map.setView([-19.76, -48.57], 13);
  }

  function desenharArea() {
    if (!map) return;
    if (lyArea) lyArea.remove(); marks.forEach(m => m.remove()); marks = [];
    const a = cfg().area || [];
    if (a.length >= 2) lyArea = L.polygon(a, { color: "#87b44b", weight: 2, fillOpacity: 0.12, interactive: false }).addTo(map); else lyArea = null;
    a.forEach((p, i) => {
      const m = L.marker(p, { draggable: true, icon: L.divIcon({ className: "pv-vert", iconSize: [14, 14] }), title: "Arraste para ajustar. Clique duas vezes para apagar." }).addTo(map);
      m.on("drag", e => { if (cfg().ret) soltarRet(); a[i] = [e.latlng.lat, e.latlng.lng]; lyArea && lyArea.setLatLngs(a); calc(true); });
      m.on("dragend", () => { calc(); save(); });
      m.on("dblclick", () => { soltarRet(); a.splice(i, 1); desenharArea(); calc(); save(); });
      marks.push(m);
    });
    desenharRet();
  }

  function desenharRota() {
    if (!map) return;
    if (lyRota) lyRota.remove(); lyRota = null;
    if (!plano) return;
    lyRota = L.layerGroup().addTo(map);
    const cores = ["#ff8c1a", "#1a8cff", "#e11d48", "#7c3aed", "#0d9488"];
    plano.partes.forEach((p, i) => {
      L.polyline(p.pontos.map(q => q.ll), { color: cores[i % cores.length], weight: 2.5, interactive: false }).addTo(lyRota);
      L.circleMarker(p.pontos[0].ll, { radius: 7, color: "#fff", weight: 2, fillColor: cores[i % cores.length], fillOpacity: 1 }).bindTooltip(`Início${plano.partes.length > 1 ? " da bateria " + (i + 1) : ""}`).addTo(lyRota);
    });
  }

  const hm = s => { s = Math.round(s); const m = Math.floor(s / 60); return m ? `${m} min ${String(s % 60).padStart(2, "0")} s` : `${s} s`; };
  function calc(rapido) {
    const c = cfg();
    plano = c.area && c.area.length >= 3 ? pvPlanejar(c.area, c) : null;
    desenharRota();
    if (rapido) return;
    $("pvAreaSt").textContent = desenhando ? `Clique no mapa para marcar os cantos da área (${(c.area || []).length} marcados). Depois clique em Concluir.`
      : c.area && c.area.length >= 3 ? `Área com ${c.area.length} cantos. Arraste os pontos brancos para ajustar.` : "Nenhuma área ainda. Use o croqui do ensaio ou desenhe no mapa.";
    $("pvRes").hidden = $("pvBaixar").hidden = $("pvGuia").hidden = !plano;
    if (!plano) return;
    const p = plano, kpi = (t, v, s) => `<div class="pv-k"><span>${t}</span><b>${v}</b>${s ? `<small>${s}</small>` : ""}</div>`;
    $("pvRes").innerHTML = kpi("Resolução (GSD)", `${fmt(p.gsd_cm, 2)} cm/px`, `a ${p.alt} m de altura`)
      + kpi("Área", `${fmt(p.area_ha, 2)} ha`, `+ ${fmt(p.margem, 0)} m de margem`)
      + kpi("Linhas de voo", p.n_linhas, `a cada ${fmt(p.esp, 1)} m · rumo ${fmt(p.ang, 0)}°`)
      + kpi("Fotos", `≈ ${p.fotos}`, `uma a cada ${fmt(p.dfoto, 1)} m`)
      + kpi("Velocidade", `${fmt(p.vel, 1)} m/s`, `${fmt(p.vel * 3.6, 0)} km/h`)
      + kpi("Tempo de voo", hm(p.tempo_s), `${fmt(p.dist / 1000, 2)} km de rota`)
      + kpi("Baterias", p.partes.length, `até ${p.drone.util_min} min cada, com reserva`);
    const w = [];
    if (p.alt < 25) w.push("Abaixo de 25 m o ortomosaico costuma falhar em cana (folhas balançando e pouca textura). Prefira 30 m ou mais.");
    if (p.alt > 120) w.push("Acima de 120 m passa do limite da ANAC/DECEA para drone sem autorização especial.");
    if (p.fo < 70 || p.so < 65) w.push("Sobreposição baixa: o OpenDroneMap pode não conseguir montar o mosaico em cana. Use pelo menos 75% / 70%.");
    if (p.vel < p.dfoto / p.intervalo_s - 0.05 && p.vel === c.vmax) w.push(`Velocidade limitada a ${c.vmax} m/s para a foto não sair borrada.`);
    if (p.partes.some(q => q.pontos.length > 99)) w.push("Uma bateria passou de 99 pontos. Aumente a altura ou divida a área.");
    if (c.baixado && c.baixado.sig !== assinatura()) w.push(`Você mudou o plano depois de baixar a missão (${c.baixado.em.split("-").reverse().join("/")}). Baixe de novo, importe no Litchi Hub e apague a missão antiga, senão o drone voa o plano velho.`);
    $("pvAvisos").innerHTML = w.map(x => `<div class="status warn">${esc(x)}</div>`).join("");
    const n = p.partes.length;
    $("pvBaixar").innerHTML = (n > 1 ? `<button class="btn primary" data-todas="1">Baixar as ${n} missões do Litchi (CSV)<small>uma por bateria, já com o nome do ensaio</small></button>` : "")
      + p.partes.map((q, i) => `<button class="btn${n > 1 ? "" : " primary"}" data-parte="${i}">Missão Litchi${n > 1 ? ` · bateria ${i + 1} de ${n}` : ""} (CSV)<small>${q.linhas.length} linhas · ${q.fotos} fotos · ${hm(q.s)}</small></button>`).join("")
      + `<button class="btn" data-kml="1">Área e rota (KML)<small>Google Earth e outros apps</small></button>`;
    $("pvMissoes").innerHTML = p.partes.map((q, i) => `<div class="pv-nome"><code>${esc(nomeMissao(i))}</code><button class="btn small" type="button" data-copiar="${i}">Copiar nome</button></div>`).join("");
    const intervalo = [2, 3, 5].find(s => p.dfoto / s <= 5) || 5, vman = Math.min(5, Math.floor(p.dfoto / intervalo * 10) / 10);
    $("pvManual").innerHTML = `<ol>
      <li>No DJI Fly, coloque a câmera em <b>Foto › Intervalo (Timed shot) de ${intervalo} s</b>, em JPEG, com a câmera apontada para baixo (−90°).</li>
      <li>Suba a <b>${p.alt} m</b> e vá até o canto do início (ponto colorido no mapa).</li>
      <li>Voe <b>${p.n_linhas} linhas</b> de ${fmt(p.comp_linha, 0)} m no rumo de <b>${fmt(p.ang, 0)}°</b> (e na volta ${fmt((p.ang + 180) % 360, 0)}°), afastadas <b>${fmt(p.esp, 0)} m</b> uma da outra.</li>
      <li>Mantenha uns <b>${fmt(vman, 1)} m/s</b> (${fmt(vman * 3.6, 0)} km/h) em modo Cine ou Normal. Assim sai uma foto a cada ${fmt(p.dfoto, 0)} m, com ${p.fo}% de sobreposição.</li>
      <li>Use a régua de distância do mapa do DJI Fly para manter o espaço entre as linhas. Na dúvida, aproxime as linhas: sobrar foto é melhor que faltar.</li></ol>`;
  }

  async function baixar(nome, txt, tipo) {
    const b = new Blob([txt], { type: tipo }), u = URL.createObjectURL(b), a = document.createElement("a");
    a.href = u; a.download = nome; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 2000);
  }
  const nomeBase = () => (S.trial.nome || "ensaio").normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^\w-]+/g, "-").replace(/^-|-$/g, "").toLowerCase() || "ensaio";
  // nome da missão no Litchi: ensaio + bateria + altura, para achar fácil no celular
  const nomeMissao = i => `${S.trial.nome || "Ensaio"} - ${plano.partes.length > 1 ? `bateria ${i + 1} de ${plano.partes.length}` : "mapeamento"} - ${plano.alt}m`;
  const arquivoMissao = i => `${nomeBase()}_${plano.partes.length > 1 ? `bateria-${i + 1}-de-${plano.partes.length}` : "mapeamento"}_${plano.alt}m.csv`;
  // o que muda a rota: se mudar depois de baixar, a missão no Litchi fica velha
  const assinatura = () => { const c = cfg(); return JSON.stringify([c.alt, c.fo, c.so, c.margem, c.ang, c.vmax, (c.area || []).map(p => p.map(x => +x.toFixed(6)))]); };
  const marcarBaixado = () => { const d = new Date(); cfg().baixado = { sig: assinatura(), em: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}` }; save(); calc(); };
  $("pvBaixar").addEventListener("click", async e => {
    const b = e.target.closest("button"); if (!b || !plano) return;
    if (b.dataset.kml) { baixar(`plano-voo-${nomeBase()}.kml`, pvKml(plano, cfg().area, `Plano de voo · ${S.trial.nome || "ensaio"}`), "application/vnd.google-earth.kml+xml"); return; }
    const idx = b.dataset.todas ? plano.partes.map((_, i) => i) : [+b.dataset.parte], p = plano;
    for (const i of idx) { baixar(arquivoMissao(i), pvLitchiCsv(p, p.partes[i]), "text/csv"); if (idx.length > 1) await sleep(700); }
    marcarBaixado();
  });
  $("pvMissoes").addEventListener("click", async e => {
    const b = e.target.closest("[data-copiar]"); if (!b || !plano) return;
    const t = nomeMissao(+b.dataset.copiar);
    try { await navigator.clipboard.writeText(t); toast("Nome copiado. Cole no Litchi Hub ao salvar a missão."); } catch { toast(t); }
  });
  $("pvIrVoos").onclick = () => go("imagens");

  for (const [id, k] of Object.entries(F)) $(id).addEventListener("input", () => { const v = parseFloat($(id).value); if (isFinite(v)) { cfg()[k] = v; calc(); save(); } });
  $("pvAng").addEventListener("input", () => { const v = parseFloat($("pvAng").value); cfg().ang = isFinite(v) ? ((v % 180) + 180) % 180 : null; calc(); save(); });
  $("pvGirar").onclick = () => { const p = plano; if (!p) return; cfg().ang = (p.ang + 90) % 180; $("pvAng").value = cfg().ang; calc(); save(); };
  $("pvAuto").onclick = () => { cfg().ang = null; $("pvAng").value = ""; calc(); save(); };
  document.querySelectorAll("[data-pvalt]").forEach(b => b.onclick = () => { cfg().alt = +b.dataset.pvalt; $("pvAlt").value = cfg().alt; calc(); save(); });
  $("pvCroqui").onclick = () => { const a = croquiArea(); if (!a) return; pararDesenho(); soltarRet(); cfg().area = a; desenharArea(); calc(); enquadrar(); save(); };
  $("pvDesenhar").onclick = () => {
    if (!map) return;
    desenhando = !desenhando;
    if (desenhando) { soltarRet(); cfg().area = []; desenharArea(); }
    $("pvDesenhar").textContent = desenhando ? "Concluir" : "Desenhar no mapa"; $("pvDesenhar").classList.toggle("on", desenhando);
    map.getContainer().style.cursor = desenhando ? "crosshair" : "";
    calc(); if (!desenhando) save();
  };
  $("pvCaderno").onclick = () => localizarCaderno(null);
  $("pvCadArea").onclick = montarRet;
  for (const [id, k] of [["pvRetW", "w"], ["pvRetL", "l"], ["pvRetFolga", "folga"], ["pvRetAng", "ang"]]) $(id).addEventListener("input", () => {
    const r = cfg().ret, v = parseFloat($(id).value); if (!r || !isFinite(v) || ((k === "w" || k === "l") && !(v >= 1 && v <= 2000)) || (k === "folga" && !(v >= 0 && v <= 200))) return;
    r[k] = v; aplicarRet(); save();
  });
  $("pvCadOutro").onclick = () => $("pvCadArq").click();
  $("pvCadArq").onchange = () => { const f = $("pvCadArq").files[0]; $("pvCadArq").value = ""; if (f) localizarCaderno(f); };
  $("pvLimpar").onclick = () => { soltarRet(); cfg().area = null; desenharArea(); calc(); save(); };
  $("pvLocal").onclick = () => {
    if (!navigator.geolocation || !map) { toast("Este aparelho não informa a localização"); return; }
    navigator.geolocation.getCurrentPosition(p => map.setView([p.coords.latitude, p.coords.longitude], 18), () => toast("Não consegui a localização"), { enableHighAccuracy: true, timeout: 15000 });
  };

  window.renderPlanoVoo = render;
})();
