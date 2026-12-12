"""Qualidade do voo: confere o ortomosaico antes de confiar nos índices.

- resolução (cm/px) do arquivo;
- cobertura: quanto da área do croqui tem imagem (buracos e cortes);
- nitidez: energia dos detalhes finos (1 a 2 px) contra a dos detalhes médios; foto tremida, fora de foco ou
  ortomosaico "derretido" perdem os detalhes finos;
- sombra de nuvem: blocos de ~10 m em que o solo (ou a planta, onde não há solo) está bem mais escuro que no resto
  da área. Compara solo com solo e planta com planta, então a cana escura não conta como sombra;
- estouro: pixels brancos (sol refletindo, exposição alta).
"""
from __future__ import annotations

import math

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from rasterio.windows import Window, from_bounds
from scipy import ndimage

NITIDEZ_REF = 0.70   # razão típica de um ortomosaico nítido (ODM, 2 cm/px)
BLOCO_M = 10.0
AZUL_MIN = 0.015     # quanto a fração de azul sobe na sombra (luz do céu)
SOMBRA_FATOR = 0.65  # bloco com brilho abaixo de 65 % dos blocos ao sol da mesma classe = sombra


def _razao_nitidez(g: np.ndarray) -> float | None:
    if g.size < 64 * 64 or not np.isfinite(g).all():
        return None
    a = ndimage.gaussian_filter(g, 0.7)
    b = ndimage.gaussian_filter(g, 2.5)
    den = float(np.std(a - b))
    if den < 0.5:  # área lisa (solo nu uniforme): não dá para medir
        return None
    return float(np.std(g - a)) / den


def avaliar(path, croqui: dict | None = None, bandas: dict | None = None) -> dict:
    from .raster import WGS84, _bands, _rgb_ids, _scale_8bit, _to_src_geom
    b = _bands(bandas)
    ids = _rgb_ids(b)
    out: dict = {}
    with rasterio.open(path) as src:
        geo = src.crs is not None and not src.transform.is_identity
        if geo:
            a = abs(src.transform.a)
            if src.crs.is_geographic:
                lat = (src.bounds.top + src.bounds.bottom) / 2
                a *= 111320 * math.cos(math.radians(lat))
            out["gsd_cm"] = round(a * 100, 2)
        else:
            a = None
        scale = _scale_8bit(src, ids)
        geom = None
        if croqui and croqui.get("corners") and len(croqui["corners"]) == 4 and (croqui.get("kind") != "lonlat" or geo):
            try:
                geom = _to_src_geom(croqui["corners"], croqui.get("kind") or "lonlat", src)
            except Exception:  # noqa: BLE001
                geom = None
        if geom:
            xs = [p[0] for p in geom["coordinates"][0]]
            ys = [p[1] for p in geom["coordinates"][0]]
            win = from_bounds(min(xs), min(ys), max(xs), max(ys), src.transform)
            win = win.round_offsets().round_lengths()
        else:
            win = Window(0, 0, src.width, src.height)
        full = Window(0, 0, src.width, src.height)
        dentro_img = win.intersection(full) if (win.col_off < src.width and win.row_off < src.height
                                               and win.col_off + win.width > 0 and win.row_off + win.height > 0) else None
        if dentro_img is None or dentro_img.width < 4 or dentro_img.height < 4:
            out.update(cobertura_pct=0.0)
            return _veredito(out)
        # leitura reduzida da área (até ~1500 px) para cobertura, sombra e estouro
        k = max(1.0, max(win.width, win.height) / 1500)
        h, w = max(4, int(win.height / k)), max(4, int(win.width / k))
        rgb = src.read(ids, window=win, out_shape=(3, h, w), boundless=True, fill_value=0,
                       resampling=Resampling.average).astype("float32") * scale
        msk = src.read_masks(1, window=win, out_shape=(h, w), boundless=True, resampling=Resampling.nearest) > 0
        msk &= rgb.sum(axis=0) > 0
        tr = src.window_transform(win) * Affine.scale(win.width / w, win.height / h)
        area = geometry_mask([geom], out_shape=(h, w), transform=tr, invert=True) if geom else np.ones((h, w), bool)
        n_area = int(area.sum())
        if n_area and geom:
            out["cobertura_pct"] = round(100.0 * float((msk & area).sum()) / n_area, 1)
        ok = msk & area
        if ok.sum() > 100:
            R, G, B = rgb
            out["estouro_pct"] = round(100.0 * float(((R >= 250) & (G >= 250) & (B >= 250) & ok).sum()) / float(ok.sum()), 2)
            # sombra: em cada bloco de ~10 m, o brilho dos pixels mais claros (percentil 90: folhas e solo ao sol).
            # Debaixo de uma nuvem até eles ficam escuros e azulados (só luz do céu); no dossel fechado, o topo das
            # folhas continua ao sol, então a cana densa não conta como sombra.
            brilho = rgb.max(axis=0)
            azul = B / (R + G + B + 1e-6)
            px_m = (a * k) if a else None
            bl = max(4, int(round(BLOCO_M / px_m))) if px_m else max(4, min(h, w) // 12)
            blocos = []
            for r0 in range(0, h, bl):
                for c0 in range(0, w, bl):
                    s_ = ok[r0:r0 + bl, c0:c0 + bl]
                    if s_.sum() < 0.3 * bl * bl:
                        continue
                    bb = brilho[r0:r0 + bl, c0:c0 + bl][s_]
                    p90 = float(np.percentile(bb, 90))
                    topo = bb >= p90 * 0.9
                    blocos.append((p90, int(s_.sum()), float(np.median(azul[r0:r0 + bl, c0:c0 + bl][s_][topo]))))
            sombra_px, total_px = 0, 0
            if len(blocos) >= 4:
                ref = float(np.percentile([m for m, _, _ in blocos], 75))
                ref_az = float(np.median([z for m, _, z in blocos if m >= SOMBRA_FATOR * ref] or [0]))
                total_px = sum(n for _, n, _ in blocos)
                sombra_px = sum(n for m, n, z in blocos if m < SOMBRA_FATOR * ref and z > ref_az + AZUL_MIN)
            if total_px:
                out["sombra_pct"] = round(100.0 * sombra_px / total_px, 1)
        # nitidez: até 6 janelas de 384 px na resolução total, espalhadas pela área
        razoes = []
        cw, ch = int(dentro_img.width), int(dentro_img.height)
        lado = 384
        for fx, fy in ((.25, .25), (.75, .25), (.5, .5), (.25, .75), (.75, .75), (.5, .2)):
            c0 = int(dentro_img.col_off + fx * cw - lado / 2)
            r0 = int(dentro_img.row_off + fy * ch - lado / 2)
            wj = Window(max(0, c0), max(0, r0), lado, lado).intersection(full)
            if wj.width < 128 or wj.height < 128:
                continue
            g = src.read(ids, window=wj).astype("float32")
            mj = src.read_masks(1, window=wj) > 0
            if mj.mean() < 0.95:
                continue
            r = _razao_nitidez(g.mean(axis=0) * scale)
            if r is not None:
                razoes.append(r)
        if razoes:
            rz = float(np.median(razoes))
            out["nitidez"] = int(round(min(100.0, 100.0 * rz / NITIDEZ_REF)))
    return _veredito(out)


def _br(x: float, d: int = 0) -> str:
    return f"{x:.{d}f}".replace(".", ",")


def _veredito(q: dict) -> dict:
    avisos, nivel = [], 0

    def av(n, txt):
        nonlocal nivel
        avisos.append(txt)
        nivel = max(nivel, n)

    cob = q.get("cobertura_pct")
    if cob is not None:
        if cob < 90:
            av(2, f"A imagem cobre só {cob:.0f}% da área do croqui: há parcelas cortadas ou buracos. Confira o voo ou o croqui.")
        elif cob < 99:
            av(1, f"A imagem cobre {cob:.0f}% da área do croqui (algum buraco ou borda cortada).")
    nit = q.get("nitidez")
    if nit is not None:
        if nit < 50:
            av(2, "Imagem borrada (tremida, fora de foco ou ortomosaico deformado): as falhas, a textura e o mato perdem precisão.")
        elif nit < 70:
            av(1, "Imagem um pouco borrada: confira as falhas e o mato com cuidado.")
    so = q.get("sombra_pct")
    if so is not None:
        if so >= 15:
            av(2, f"Sombra de nuvem em cerca de {so:.0f}% da área: os índices de cor ficam mais baixos nessas parcelas. Se der, voe de novo com céu limpo ou todo nublado.")
        elif so >= 5:
            av(1, f"Possível sombra de nuvem em cerca de {so:.0f}% da área.")
    es = q.get("estouro_pct")
    if es is not None and es >= 2:
        av(1 if es < 8 else 2, f"{es:.0f}% dos pixels estourados (brancos): diminua a exposição da câmera no próximo voo.")
    g = q.get("gsd_cm")
    if g is not None and g > 5:
        av(1, f"Resolução de {_br(g, 1)} cm/px: as falhas e o mato pedem 3 cm/px ou menos (voe mais baixo).")
    q["avisos"] = avisos
    q["nivel"] = ["ok", "atencao", "ruim"][nivel]
    return q
