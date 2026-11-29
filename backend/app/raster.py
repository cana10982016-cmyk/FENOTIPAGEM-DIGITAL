"""Leitura do ortomosaico, pré-visualização e cálculo dos índices RGB.

Os índices são calculados na resolução total do ortomosaico, lendo só a janela de
cada parcela, então arquivos de vários GB não precisam caber na memória.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from rasterio.warp import calculate_default_transform, reproject, transform_geom
from rasterio.windows import Window

from . import mato as mato_mod
from .geometry import plot_quad

WGS84 = "EPSG:4326"
DARK = 60  # soma R+G+B (escala 8 bits) abaixo disso é sombra: não conta como planta
OTSU_MIN, OTSU_MAX = 0.02, 0.20

from .indices import BANDAS_PADRAO, DOSSEL, INDICES, PIXEL_INDICES, PLANTA, RasterError  # noqa: E402,F401

NDVI_VEG = 0.4  # sem banda azul: planta = NDVI acima disso


# ---------------------------------------------------------------- leitura

def _bands(bandas: dict | None) -> dict:
    b = dict(BANDAS_PADRAO)
    b.update({k: int(v or 0) for k, v in (bandas or {}).items() if k in b})
    return b


def _check_bands(src, b: dict) -> None:
    for k in ("r", "g"):
        if not b[k]:
            raise RasterError("Informe as bandas do vermelho e do verde.")
    for k, v in b.items():
        if v and v > src.count:
            raise RasterError(f"A imagem tem {src.count} bandas; a banda {v} indicada não existe.")


def _rgb_ids(b: dict) -> list[int]:
    """Bandas usadas na pré-visualização (sem azul, repete o verde)."""
    return [b["r"], b["g"], b["b"] or b["g"]]


def _scale_8bit(src, ids=(1, 2, 3)) -> float:
    """Fator para levar a imagem à escala 0-255 (imagens de 16 bits ou float). O mesmo fator vale para todas as bandas."""
    if src.dtypes[0] == "uint8":
        return 1.0
    f = max(1, int(max(src.width, src.height) / 1500))
    arr = src.read(list(ids), out_shape=(3, max(1, src.height // f), max(1, src.width // f)), masked=True)
    vals = arr.compressed() if np.ma.isMaskedArray(arr) else arr.ravel()
    vals = vals[np.isfinite(vals)]
    if vals.size == 0:
        return 1.0
    hi = float(np.percentile(vals, 99.5))
    return 255.0 / hi if hi > 0 else 1.0


def inspect(path: str | Path) -> dict:
    with rasterio.open(path) as src:
        if src.count < 3:
            raise RasterError("A imagem precisa ter ao menos 3 bandas (vermelho, verde e azul).")
        geo = src.crs is not None and not src.transform.is_identity
        gsd = None
        if geo:
            rx = abs(src.transform.a)
            if src.crs.is_geographic:
                lat = (src.bounds.top + src.bounds.bottom) / 2
                gsd = rx * 111320 * math.cos(math.radians(lat))
            else:
                gsd = rx * (src.crs.linear_units_factor[1] if src.crs.linear_units_factor else 1.0)
        return {"width": src.width, "height": src.height, "crs": src.crs.to_string() if src.crs else "", "georref": geo, "gsd_m": gsd}


def _rgba_preview_array(src, max_px: int, scale: float, ids=(1, 2, 3)):
    """Lê a imagem reduzida (usa as overviews do arquivo, quando houver)."""
    f = max(1.0, max(src.width, src.height) / max_px)
    w, h = max(1, int(src.width / f)), max(1, int(src.height / f))
    rgb = src.read(list(ids), out_shape=(3, h, w), resampling=Resampling.average).astype("float32")
    mask = src.dataset_mask(out_shape=(h, w), resampling=Resampling.nearest)
    rgb = np.clip(np.nan_to_num(rgb * scale), 0, 255).astype("uint8")
    black = rgb.sum(axis=0) == 0
    alpha = np.where((mask > 0) & ~black, 255, 0).astype("uint8")
    transform = src.transform * Affine.scale(src.width / w, src.height / h)
    return np.concatenate([rgb, alpha[None]], axis=0), transform


def make_preview(path: str | Path, out_png: str | Path, max_px: int = 4096, bandas: dict | None = None) -> dict:
    """Gera um PNG para o mapa. Georreferenciada: reprojetada para lon/lat (EPSG:4326)."""
    b = _bands(bandas)
    with rasterio.open(path) as src:
        _check_bands(src, b)
        ids = _rgb_ids(b)
        scale = _scale_8bit(src, ids)
        arr, tr = _rgba_preview_array(src, max_px, scale, ids)
        geo = src.crs is not None and not src.transform.is_identity
        bounds = None
        if geo:
            h, w = arr.shape[1:]
            dtr, dw, dh = calculate_default_transform(src.crs, WGS84, w, h, *rasterio.transform.array_bounds(h, w, tr))
            out = np.zeros((4, dh, dw), dtype="uint8")
            for k in range(4):
                reproject(arr[k], out[k], src_transform=tr, src_crs=src.crs, dst_transform=dtr, dst_crs=WGS84,
                          resampling=Resampling.nearest if k == 3 else Resampling.bilinear)
            arr = out
            west, north = dtr * (0, 0)
            east, south = dtr * (dw, dh)
            bounds = [west, south, east, north]
        otsu = otsu_exg(arr) if b["b"] else None
    Image.fromarray(np.moveaxis(arr, 0, -1), "RGBA").save(out_png, optimize=True)
    return {"previa_w": int(arr.shape[2]), "previa_h": int(arr.shape[1]), "limites": bounds, "otsu": otsu}


# ---------------------------------------------------------------- índices

def otsu_exg(rgba: np.ndarray) -> float:
    """Limiar de Otsu sobre o ExG da imagem, limitado a [0,02; 0,20]."""
    r, g, b = (rgba[i].astype("float32") for i in range(3))
    s = r + g + b
    ok = (rgba[3] > 0) & (s >= DARK)
    if ok.sum() < 100:
        return 0.05
    exg = (2 * g[ok] - r[ok] - b[ok]) / s[ok]
    hist, edges = np.histogram(exg, bins=300, range=(-1, 2))
    centers = (edges[:-1] + edges[1:]) / 2
    w0 = np.cumsum(hist)
    w1 = w0[-1] - w0
    m0 = np.cumsum(hist * centers)
    mt = m0[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        var = w0 * w1 * ((m0 / w0) - (mt - m0) / w1) ** 2
    var = np.nan_to_num(var)
    th = float(centers[int(np.argmax(var))])
    return float(min(OTSU_MAX, max(OTSU_MIN, th)))


def _nd(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.clip(np.nan_to_num((a - b) / (a + b)), -1, 1)


def veg_mask(R, G, B, thr: float, NIR=None) -> np.ndarray:
    """Pixels de planta: ExG acima do limiar; sem banda azul, NDVI acima de 0,4."""
    if B is None:
        return _nd(NIR, R) > NDVI_VEG if NIR is not None else np.zeros(R.shape, bool)
    s = R + G + B
    with np.errstate(divide="ignore", invalid="ignore"):
        exg = np.nan_to_num((2 * G - R - B) / s)
    return (s >= DARK) & (exg > thr)


def symptom_masks(R, G, B, thr: float, win_px: int) -> tuple[np.ndarray, np.ndarray]:
    """Dossel e sintoma avermelhado (estria vermelha, ferrugem, queima) numa janela 2D.

    Sintoma = pixel não verde e avermelhado (R > G) dentro do contorno da folhagem: o fechamento morfológico da
    máscara de planta preenche buracos de até ~10 cm (as lesões), mas não o solo entre as linhas, que também é
    avermelhado e forma faixas largas sem planta. Dossel = planta verde + sintoma."""
    from scipy.ndimage import binary_closing
    s = R + G + B
    with np.errstate(divide="ignore", invalid="ignore"):
        exg = np.nan_to_num((2 * G - R - B) / s)
    ok = s >= DARK
    veg = ok & (exg > thr)
    k = max(3, win_px | 1)
    env = binary_closing(veg, structure=np.ones((k, k), bool), border_value=0)
    les = ok & ~veg & env & (R > G * 1.02)
    return veg | les, les


def glcm_textura(gray: np.ndarray, mask: np.ndarray, niveis: int = 32) -> dict | None:
    """Contraste, homogeneidade e entropia da matriz de coocorrência (GLCM, Haralick et al., 1973).

    Canal verde (ou cinza). Pares de pixels vizinhos (horizontal e vertical, simétrica) com os dois pixels no dossel; cinza em 32 níveis
    na escala fixa 0-255, para que parcelas diferentes sejam comparáveis."""
    q = np.clip((gray / 256.0 * niveis).astype(int), 0, niveis - 1)
    pares = []
    for a, b, ma, mb in ((q[:, :-1], q[:, 1:], mask[:, :-1], mask[:, 1:]), (q[:-1, :], q[1:, :], mask[:-1, :], mask[1:, :])):
        m = ma & mb
        pares.append((a[m], b[m]))
    i = np.concatenate([p[0] for p in pares] + [p[1] for p in pares])
    j = np.concatenate([p[1] for p in pares] + [p[0] for p in pares])
    if i.size < 200:
        return None
    P = np.bincount(i * niveis + j, minlength=niveis * niveis).reshape(niveis, niveis).astype("float64")
    P /= P.sum()
    ii, jj = np.indices(P.shape)
    d2 = (ii - jj) ** 2
    nz = P[P > 0]
    return {"TEX_CON": float((P * d2).sum()), "TEX_HOM": float((P / (1 + d2)).sum()), "TEX_ENT": float(-(nz * np.log2(nz)).sum())}


def pixel_indices(R: np.ndarray, G: np.ndarray, B, thr: float, RE=None, NIR=None, can=None, les=None, mato=None) -> dict:
    """Índices médios para um conjunto de pixels válidos (arrays float, escala 0-255).

    can/les: máscaras do dossel e do sintoma (symptom_masks) para os índices de doença.
    mato: pixels de planta daninha (mato.py); saem da cobertura e viram o índice MATO."""
    n = int(R.size)
    if n == 0:
        return {"n": 0}
    ms = {}
    if NIR is not None:
        ms["NDVI"] = float(_nd(NIR, R).mean())
        ms["GNDVI"] = float(_nd(NIR, G).mean())
        if RE is not None:
            ms["NDRE"] = float(_nd(NIR, RE).mean())
    if B is None:  # câmera sem azul: só índices multiespectrais e cobertura pelo NDVI
        veg = veg_mask(R, G, None, thr, NIR)
        return {"n": n, "CC": float(veg.sum()) / n * 100, **ms}
    s = R + G + B
    with np.errstate(divide="ignore", invalid="ignore"):
        r, g, b = R / s, G / s, B / s
        exg = np.where(s >= DARK, 2 * g - r - b, 0.0)
        exg = np.nan_to_num(exg)
        exr = np.nan_to_num(1.4 * r - g)
        dv = G + R - B
        vari = np.where(dv != 0, np.clip((G - R) / dv, -1, 1), np.nan)
        gli = np.nan_to_num((2 * G - R - B) / (2 * G + R + B))
        ngrdi = np.nan_to_num((G - R) / (G + R))
        mgrvi = np.nan_to_num((G * G - R * R) / (G * G + R * R))
        rgbvi = np.nan_to_num((G * G - B * R) / (G * G + B * R))
        ngbdi = np.nan_to_num((G - B) / (G + B))
        tgi = (G - 0.39 * R - 0.61 * B) / 255.0
    veg = exg > thr
    ms["SOLO"] = float(((s >= DARK) & ~veg).sum()) / n * 100
    if mato is not None:
        veg &= ~mato
        ms["MATO"] = float(mato.sum()) / n * 100
    nveg = int(veg.sum())
    vv = vari[np.isfinite(vari)]
    if can is not None:
        nc = int(can.sum())
        ms["ncan"] = nc
        if nc:
            ms["SINT"] = float(les.sum()) / nc * 100
            ms["ExR"] = float(exr[can].mean())
            ms["RCC"] = float(np.nan_to_num(r[can]).mean())
            ms["GRVI"] = float(ngrdi[can].mean())
    return {
        "n": n,
        "CC": nveg / n * 100,
        "ExG": float(exg.mean()),
        "ExGR": float((exg - exr).mean()),
        "VARI": float(vv.mean()) if vv.size else None,
        "GLI": float(gli.mean()),
        "NGRDI": float(ngrdi.mean()),
        "MGRVI": float(mgrvi.mean()),
        "RGBVI": float(rgbvi.mean()),
        "NGBDI": float(ngbdi.mean()),
        "TGI": float(tgi.mean()),
        **(_lab_medias(R[veg], G[veg], B[veg]) if nveg else {}),
        "ExGveg": float(exg[veg].mean()) if nveg else None,
        **ms,
    }


def _lab_medias(R, G, B) -> dict:
    """Cor da planta no espaço CIELab (D65): L* (claridade), a* (verde − / vermelho +), b* (azul − / amarelo +).
    Médias só dos pixels de planta: o amarelecimento (b* sobe, a* menos negativo) aparece sem a influência do solo."""
    rgb = np.stack([R, G, B], axis=-1) / 255.0
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = lin @ M.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    L = 116 * f[:, 1] - 16
    a = 500 * (f[:, 0] - f[:, 1])
    b = 200 * (f[:, 1] - f[:, 2])
    return {"LAB_L": float(L.mean()), "LAB_A": float(a.mean()), "LAB_B": float(b.mean())}


def _merge(parts: list[dict]) -> dict:
    """Média ponderada pelo nº de pixels (equivale a calcular sobre todos os pixels)."""
    parts = [p for p in parts if p and p.get("n")]
    if not parts:
        return {"n": 0}
    n = sum(p["n"] for p in parts)
    out = {"n": n}
    nc = sum(p.get("ncan") or 0 for p in parts)
    if any("ncan" in p for p in parts):
        out["ncan"] = nc
    for k in PIXEL_INDICES:
        if k in DOSSEL:
            w = [(p[k], p["ncan"]) for p in parts if p.get(k) is not None and p.get("ncan")]
            tw = sum(x[1] for x in w)
            if tw:
                out[k] = sum(v * wt for v, wt in w) / tw
            continue
        if k in PLANTA:
            w = [(p[k], p["n"] * p["CC"] / 100) for p in parts if p.get(k) is not None]
            tw = sum(x[1] for x in w)
            out[k] = sum(v * wt for v, wt in w) / tw if tw else None
            continue
        w = [(p[k], p["n"]) for p in parts if p.get(k) is not None]
        tw = sum(x[1] for x in w)
        if tw:
            out[k] = sum(v * wt for v, wt in w) / tw
    return out


def _to_src_geom(quad, croqui_kind: str, src):
    ring = [list(p) for p in quad] + [list(quad[0])]
    if croqui_kind == "lonlat":
        if src.crs is None:
            raise RasterError("O croqui está em coordenadas, mas esta imagem não é georreferenciada.")
        geom = {"type": "Polygon", "coordinates": [ring]}
        return transform_geom(WGS84, src.crs, geom)
    # fração da imagem -> pixel -> coordenadas do arquivo
    pts = [src.transform * (x * src.width, y * src.height) for x, y in ring]
    return {"type": "Polygon", "coordinates": [[list(p) for p in pts]]}


# ---------------------------------------------------------------- falhas de plantio

def _local_uv(quad_src, X, Y):
    """Coordenadas locais (0 a 1) de cada pixel dentro da parcela, tratando-a como paralelogramo."""
    p0, p1, p3 = np.array(quad_src[0][:2]), np.array(quad_src[1][:2]), np.array(quad_src[3][:2])
    e1, e2 = p1 - p0, p3 - p0
    M = np.array([[e1[0], e2[0]], [e1[1], e2[1]]])
    inv = np.linalg.inv(M)
    dx, dy = X - p0[0], Y - p0[1]
    return inv[0, 0] * dx + inv[0, 1] * dy, inv[1, 0] * dx + inv[1, 1] * dy, float(np.hypot(*e1)), float(np.hypot(*e2))


# Stolf (1986): qualidade do plantio pela % de falhas (trechos sem cana de 0,5 m ou mais)
STOLF = [(10, "excelente"), (20, "normal"), (35, "subnormal"), (50, "ruim"), (math.inf, "péssimo")]
CLASSES_FALHA = [("0,5–1 m", 0, 1.0), ("1–2 m", 1.0, 2.0), ("2–4 m", 2.0, 4.0), ("> 4 m", 4.0, math.inf)]
GSD_FALHA = 0.02  # acima disso (≈ 60 m de altura com RGB comum) falhas curtas, abaixo de ~1,5 m, podem sumir


def gaps(veg: np.ndarray, inside: np.ndarray, u: np.ndarray, v: np.ndarray, width_m: float, length_m: float,
         espac_m: float = 1.5, falha_min_m: float = 0.5, passo_m: float = 0.1) -> dict | None:
    """Falhas na linha de plantio (critério de Stolf: trecho sem planta maior que falha_min_m).

    Acha o sentido das linhas e a posição de cada linha pelo perfil de vegetação, depois
    percorre cada linha em passos de 10 cm e soma os trechos vazios maiores que o mínimo."""
    if inside.sum() < 50 or width_m <= 0 or length_m <= 0:
        return None
    vg, uu, vv = veg[inside].astype("float32"), u[inside], v[inside]
    best = None
    for across, along, A, L in ((uu, vv, width_m, length_m), (vv, uu, length_m, width_m)):
        a_m, l_m = across * A, along * L
        nb = max(4, int(A / 0.05))
        tot = np.bincount(np.clip((a_m / A * nb).astype(int), 0, nb - 1), minlength=nb)
        hit = np.bincount(np.clip((a_m / A * nb).astype(int), 0, nb - 1), weights=vg, minlength=nb)
        prof = np.where(tot > 0, hit / np.maximum(tot, 1), 0)
        var = float(prof.var())
        if best is None or var > best[0]:
            best = (var, a_m, l_m, A, L, prof)
    _, a_m, l_m, A, L, prof = best
    nrows = int(round(A / espac_m))
    if nrows < 1:
        return None
    # fase que coloca as linhas sobre o máximo de vegetação
    bw = A / prof.size
    fases = np.arange(0, espac_m, 0.05)
    score = []
    for ph in fases:
        pos = ph + espac_m * np.arange(nrows + 1)
        pos = pos[pos < A]
        score.append(prof[np.clip((pos / bw).astype(int), 0, prof.size - 1)].sum())
    ph = fases[int(np.argmax(score))]
    centers = ph + espac_m * np.arange(nrows + 1)
    centers = centers[(centers >= 0) & (centers < A)]
    half = min(0.25, espac_m * 0.2)
    nbins = max(1, int(np.ceil(L / passo_m)))
    rows = []
    for c in centers:
        sel = np.abs(a_m - c) < half
        if sel.sum() < 10:
            continue
        idx = np.clip((l_m[sel] / passo_m).astype(int), 0, nbins - 1)
        tot = np.bincount(idx, minlength=nbins)
        hit = np.bincount(idx, weights=vg[sel], minlength=nbins)
        rows.append((float(vg[sel].mean()), tot > 0, (hit / np.maximum(tot, 1)) >= 0.1))
    if not rows:
        return None
    # posições sem cana (carreador ou bordadura dentro do retângulo) não são linhas
    top = max(r[0] for r in rows)
    rows = [r for r in rows if r[0] >= 0.25 * top]
    # o comprimento útil vai da primeira à última planta (descarta carreador nas pontas)
    anyocc = np.any([r[2] for r in rows], axis=0)
    occ_idx = np.flatnonzero(anyocc)
    if occ_idx.size == 0:
        return None
    k0, k1 = int(occ_idx[0]), int(occ_idx[-1]) + 1
    linha = 0.0
    trechos: list[float] = []
    for _, has, occ in rows:
        has, occ = has[k0:k1], occ[k0:k1]
        linha += has.sum() * passo_m
        run = 0
        for k in range(has.size):
            if has[k] and not occ[k]:
                run += 1
            else:
                if run * passo_m >= falha_min_m:
                    trechos.append(run * passo_m)
                run = 0
        if run * passo_m >= falha_min_m:
            trechos.append(run * passo_m)
    if linha <= 0:
        return None
    falha = float(sum(trechos))
    ha = linha * espac_m / 10000  # área útil das linhas medidas (comprimento × espaçamento)
    pct = falha / linha * 100
    classes = {rot: round(sum(t for t in trechos if a <= t < b), 2) for rot, a, b in CLASSES_FALHA}
    return {"FALHA": pct, "FALHA_MHA": falha / ha, "ESTANDE": (linha - falha) / ha, "FALHA_N": len(trechos) / linha * 100,
            "falha_m": round(falha, 2), "linha_m": round(linha, 2), "n_linhas": int(len(rows)), "n_falhas": len(trechos),
            "falha_classes": classes, "stolf": next(r for lim, r in STOLF if pct <= lim)}


# ---------------------------------------------------------------- altura (modelo digital de superfície)

def plot_height(dsm, geom_wgs_or_src, src_crs) -> dict | None:
    """Altura = percentil 95 menos percentil 5 do DSM dentro da parcela (o solo entre as linhas é a base)."""
    g = geom_wgs_or_src
    if src_crs is not None and dsm.crs is not None and src_crs != dsm.crs:
        g = transform_geom(src_crs, dsm.crs, g)
    inv = ~dsm.transform
    pix = [inv * tuple(pt[:2]) for pt in g["coordinates"][0]]
    c0, r0 = max(0, math.floor(min(x for x, _ in pix))), max(0, math.floor(min(y for _, y in pix)))
    c1, r1 = min(dsm.width, math.ceil(max(x for x, _ in pix))), min(dsm.height, math.ceil(max(y for _, y in pix)))
    if c1 <= c0 or r1 <= r0:
        return None
    win = Window(c0, r0, c1 - c0, r1 - r0)
    z = dsm.read(1, window=win, masked=True).astype("float64")
    inside = geometry_mask([g], out_shape=z.shape, transform=dsm.window_transform(win), invert=True)
    vals = z.filled(np.nan)[inside]
    vals = vals[np.isfinite(vals)]
    if dsm.nodata is not None:
        vals = vals[vals != dsm.nodata]
    if vals.size < 20:
        return None
    p5, p95, p99 = np.percentile(vals, [5, 95, 99])
    return {"ALT": float(p95 - p5), "alt_max": float(p99 - p5)}


# ---------------------------------------------------------------- cálculo do voo

def compute_flight(path: str | Path, croqui: dict, plots: list, thr: float, bandas: dict | None = None,
                   dsm_path: str | Path | None = None, ajustes: dict | None = None, dtm_path: str | Path | None = None,
                   info: dict | None = None) -> dict:
    """Calcula os índices de cada parcela e de cada célula da grade, as falhas e a altura.

    Altura (ver altura.py): com `dtm_path` (DSM do voo de solo exposto), altura = DSM − DTM; sem ele, DSM − solo
    estimado no próprio voo; com ajustes["alt_metodo"] == "parcela", p95 − p5 dentro da parcela. `info` recebe
    como a base da altura foi obtida.
    """
    from . import altura
    gx, gy = int(croqui.get("gx", 1) or 1), int(croqui.get("gy", 1) or 1)
    kind = croqui.get("kind", "lonlat")
    aj = ajustes or {}
    espac = float(aj.get("espac_m") or 1.5)
    fmin = float(aj.get("falha_min_m") or 0.5)
    b = _bands(bandas)
    results: dict = {}
    dsm = rasterio.open(dsm_path) if dsm_path and Path(dsm_path).exists() else None
    dtm = rasterio.open(dtm_path) if dsm is not None and dtm_path and Path(dtm_path).exists() else None
    base = None
    if dsm is not None and aj.get("alt_metodo") != "parcela":
        try:
            base = altura.modelo_base(dsm, croqui, dtm, alinhar=aj.get("alt_alinhar", True) is not False)
        except Exception as e:  # noqa: BLE001 - sem base, cai no método dentro da parcela
            base = {"tipo": "erro", "msg": str(e)}
        if base and base.get("tipo") == "erro" and dtm is not None:
            dtm.close()
            dtm = None
            base = altura.modelo_base(dsm, croqui, None)
    if info is not None and dsm is not None:
        info.clear()
        info["tipo"] = (base or {}).get("tipo") if base and base.get("tipo") in ("dtm", "estimado") else "parcela"
        for k in ("frac_solo", "desnivel_m", "pontos"):
            if base and base.get(k) is not None:
                info[k] = round(float(base[k]), 3)
    try:
        with rasterio.open(path) as src:
            _check_bands(src, b)
            ids = [b["r"], b["g"]] + ([b["b"]] if b["b"] else []) + ([b["re"]] if b["re"] else []) + ([b["nir"]] if b["nir"] else [])
            scale = _scale_8bit(src, _rgb_ids(b))
            metric = src.crs is not None and not src.crs.is_geographic
            uf = (src.crs.linear_units_factor[1] if src.crs and src.crs.linear_units_factor else 1.0) if metric else 1.0
            px_area = abs(src.transform.a * src.transform.e) * uf * uf if metric else None
            if metric:
                gsd = abs(src.transform.a) * uf
            elif src.crs is not None and src.crs.is_geographic:
                gsd = abs(src.transform.a) * 111320 * math.cos(math.radians((src.bounds.top + src.bounds.bottom) / 2))
            else:
                gsd = None
            win_px = int(np.clip(round(0.10 / gsd), 3, 15)) if gsd else 5  # vizinhança de ~10 cm para o sintoma
            for p in plots:
                pgeom = _to_src_geom(plot_quad(croqui, p.r, p.c), kind, src)
                inv = ~src.transform
                pix = [inv * tuple(pt[:2]) for pt in pgeom["coordinates"][0]]
                c0, r0 = math.floor(min(x for x, _ in pix)), math.floor(min(y for _, y in pix))
                c1, r1 = math.ceil(max(x for x, _ in pix)), math.ceil(max(y for _, y in pix))
                c0, r0, c1, r1 = max(0, c0), max(0, r0), min(src.width, c1), min(src.height, r1)
                if c1 <= c0 or r1 <= r0:  # parcela fora da imagem
                    continue
                win = Window(c0, r0, c1 - c0, r1 - r0)
                data = src.read(ids, window=win).astype("float32") * scale
                bandmap = dict(zip([k for k in ("r", "g", "b", "re", "nir") if b[k]], data))
                R, G = bandmap["r"], bandmap["g"]
                B, RE, NIR = bandmap.get("b"), bandmap.get("re"), bandmap.get("nir")
                valid = src.read_masks(b["r"], window=win) > 0
                valid &= data.sum(axis=0) > 0
                wtr = src.window_transform(win)
                pick = lambda a, m: None if a is None else a[m]  # noqa: E731
                can = les = None
                if B is not None:
                    can, les = symptom_masks(R, G, B, thr, win_px)
                    can &= valid
                # linhas de plantio e mato (só com coordenadas métricas e RGB): o mato sai da cobertura e das falhas
                geo = None
                mato_m = None
                if metric:
                    inside = geometry_mask([pgeom], out_shape=valid.shape, transform=wtr, invert=True) & valid
                    rr, cc = np.mgrid[0:valid.shape[0], 0:valid.shape[1]]
                    X = wtr.a * (cc + .5) + wtr.b * (rr + .5) + wtr.c
                    Y = wtr.d * (cc + .5) + wtr.e * (rr + .5) + wtr.f
                    u, v, wl, ll = _local_uv(pgeom["coordinates"][0], X, Y)
                    veg_all = veg_mask(R, G, B, thr, NIR) & valid
                    geo = (inside, u, v, wl, ll, veg_all)
                    if B is not None and gsd and aj.get("mato", True) is not False:
                        try:
                            dist = mato_mod.distancia_linhas(veg_all, inside, u, v, wl * uf, ll * uf, espac)
                            mato_m, _ = mato_mod.detectar(R, G, B, veg_all, inside, dist, espac, gsd)
                        except Exception:  # noqa: BLE001 — sem detecção de mato, segue como antes
                            mato_m = None
                cells = []
                for j in range(gy):
                    for i in range(gx):
                        cq = plot_quad(croqui, p.r, p.c, i / gx, (i + 1) / gx, j / gy, (j + 1) / gy)
                        cg = _to_src_geom(cq, kind, src)
                        inside = geometry_mask([cg], out_shape=valid.shape, transform=wtr, invert=True, all_touched=False)
                        sel = inside & valid
                        cells.append(pixel_indices(R[sel], G[sel], pick(B, sel), thr, pick(RE, sel), pick(NIR, sel),
                                                   pick(can, sel), pick(les, sel), pick(mato_m, sel)))
                tot = _merge(cells)
                if not tot.get("n"):
                    continue
                if px_area:
                    tot["area"] = tot["n"] * px_area
                if can is not None:
                    dentro = geometry_mask([pgeom], out_shape=valid.shape, transform=wtr, invert=True)
                    tx = glcm_textura(G, can & dentro)  # canal verde: o que mais muda com lesão e amarelecimento
                    if tx:
                        tot.update(tx)
                if geo is not None:
                    inside, u, v, wl, ll, veg_all = geo
                    if mato_m is not None:
                        veg_all = veg_all & ~mato_m
                        tot["mato_m2"] = round(float(mato_m.sum()) * (px_area or 0), 2)
                    gres = gaps(veg_all, inside, u, v, wl * uf, ll * uf, espac, fmin)
                    if gres:
                        tot.update(gres)
                if dsm is not None:
                    h = altura.altura_parcela(dsm, pgeom, src.crs, base, dtm)
                    if h:
                        tot.update(h)
                        if tot.get("CC") is not None:
                            # volume do dossel (m³ de planta por m² de parcela): cobertura × altura (Sumesh et al., 2021)
                            tot["VOL"] = tot["CC"] / 100 * h["ALT"]
                tot["cells"] = [c if c.get("n") else None for c in cells]
                results[p.id] = tot
    finally:
        if dsm is not None:
            dsm.close()
        if dtm is not None:
            dtm.close()
    return results


def inspect_dsm(path: str | Path) -> dict:
    with rasterio.open(path) as src:
        if src.crs is None or src.transform.is_identity:
            raise RasterError("O modelo de altura (DSM) precisa ser um GeoTIFF georreferenciado.")
        if src.count > 2 or src.dtypes[0] == "uint8":
            raise RasterError("Esse arquivo parece ser o ortomosaico (imagem colorida), não o modelo de altura. "
                              "O DSM tem uma só banda com a altitude em metros (ex.: dsm.tif).")
        return {"width": src.width, "height": src.height, "crs": src.crs.to_string()}


# ---------------------------------------------------------------- recorte do ortomosaico pelo croqui

def offset_quad(pts, d: float):
    """Afasta cada lado de um quadrilátero convexo d unidades para fora (d < 0 aproxima)."""
    p = [np.array(q[:2], float) for q in pts[:4]]
    area = sum(p[i][0] * p[(i + 1) % 4][1] - p[(i + 1) % 4][0] * p[i][1] for i in range(4))
    sg = 1.0 if area > 0 else -1.0
    lines = []
    for i in range(4):
        a, b = p[i], p[(i + 1) % 4]
        t = b - a
        nrm = np.array([t[1], -t[0]]) * sg / (np.hypot(*t) or 1.0)
        lines.append((a + nrm * d, t))
    out = []
    for i in range(4):
        (a1, t1), (a2, t2) = lines[i - 1], lines[i]
        den = t1[0] * t2[1] - t1[1] * t2[0]
        if abs(den) < 1e-12:
            out.append(a2)
            continue
        s = ((a2[0] - a1[0]) * t2[1] - (a2[1] - a1[1]) * t2[0]) / den
        out.append(a1 + t1 * s)
    return [[float(x), float(y)] for x, y in out]


def clip_to_croqui(path: str | Path, croqui: dict, margem_m: float, out_path: str | Path) -> dict:
    """Recorta o raster (ortomosaico ou DSM) no contorno do croqui com uma margem em metros.

    Fora do contorno os pixels ficam transparentes (banda alfa) ou sem dado (nodata). Mantém bandas, tipo e georreferência.
    """
    corners = croqui.get("corners")
    if not corners or len(corners) != 4:
        raise RasterError("Marque os 4 cantos do croqui antes de recortar.")
    with rasterio.open(path) as src:
        ring = _to_src_geom(corners, croqui.get("kind") or "lonlat", src)["coordinates"][0][:4]
        # margem em unidades do arquivo: metros (projeção métrica) ou graus (lon/lat) com escala local
        if src.crs is not None and src.crs.is_geographic:
            lat = float(np.mean([q[1] for q in ring]))
            kx, ky = 111320.0 * math.cos(math.radians(lat)), 110540.0
        else:
            f = (src.crs.linear_units_factor[1] if src.crs is not None and src.crs.linear_units_factor else 1.0) or 1.0
            kx = ky = f
        loc = [[q[0] * kx, q[1] * ky] for q in ring]
        quad = [[x / kx, y / ky] for x, y in offset_quad(loc, float(margem_m))]
        geom = {"type": "Polygon", "coordinates": [quad + [quad[0]]]}
        inv = ~src.transform
        px = [inv @ (x, y) for x, y in quad]
        c0 = max(0, int(math.floor(min(c for c, _ in px)))); c1 = min(src.width, int(math.ceil(max(c for c, _ in px))))
        r0 = max(0, int(math.floor(min(r for _, r in px)))); r1 = min(src.height, int(math.ceil(max(r for _, r in px))))
        if c1 <= c0 or r1 <= r0:
            raise RasterError("O contorno do croqui não cai dentro desta imagem.")
        win = Window(c0, r0, c1 - c0, r1 - r0)
        tr = src.window_transform(win)
        data = src.read(window=win)
        dentro = ~geometry_mask([geom], out_shape=(win.height, win.width), transform=tr)
        prof = src.profile.copy()
        alpha = [i for i, ci in enumerate(src.colorinterp) if ci.name == "alpha"]
        if alpha:
            data[alpha[0]][~dentro] = 0
        else:
            nd = src.nodata
            if nd is None:
                nd = -9999.0 if np.issubdtype(data.dtype, np.floating) else 0
                prof["nodata"] = nd
            data[:, ~dentro] = nd
        prof.update(driver="GTiff", width=win.width, height=win.height, transform=tr, compress="deflate",
                    tiled=True, blockxsize=256, blockysize=256, BIGTIFF="IF_SAFER")
        prof.pop("photometric", None)
        with rasterio.open(out_path, "w", **prof) as dst:
            dst.write(data)
            try:
                dst.colorinterp = src.colorinterp
            except Exception:  # noqa: BLE001 - alguns tipos não aceitam a interpretação de cores
                pass
        return {"largura": int(win.width), "altura": int(win.height), "margem_m": float(margem_m)}
