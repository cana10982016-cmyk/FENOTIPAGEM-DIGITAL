"""Alinhamento (corregistro) dos ortomosaicos de um ensaio entre datas.

Sem RTK, o GPS do drone (ex.: DJI Air 2S) erra a posição de 1 a 5 m de um voo para o outro, e o
OpenDroneMap georreferencia o ortomosaico com esse GPS. O croqui é desenhado uma vez, em
longitude/latitude, então numa data deslocada as parcelas caem no lugar errado.

Aqui medimos o deslocamento de cada data em relação a uma data de referência por correlação de fase
(sobre as bordas da imagem: carreadores, linhas de plantio, terraços), em duas etapas (grossa e fina),
e corrigimos a georreferência do arquivo (só a origem; os pixels não são reamostrados).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.transform import Affine, from_origin
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import from_bounds
from scipy import ndimage

from .indices import RasterError

WGS84 = "EPSG:4326"
MAX_DESLOC_M = 30.0   # mais que isso não é erro de GPS: provavelmente correlação errada
CONF_MIN = 12.0       # nitidez mínima do pico (PSR) para aplicar sozinho (ruído puro dá 6 a 8)


def _crs_metrico(src_crs, lon: float, lat: float):
    if src_crs is not None and not src_crs.is_geographic:
        return src_crs
    zona = int((lon + 180) // 6) + 1
    return CRS.from_epsg((32600 if lat >= 0 else 32700) + zona)


def _ler_grade(path: str | Path, dst_crs, dst_tr: Affine, w: int, h: int, ids=(1, 2, 3)):
    """Lê o raster na grade (dst_crs, dst_tr, w×h), já reduzido (usa as overviews) e reprojetado."""
    with rasterio.open(path) as src:
        if src.crs is None or src.transform.is_identity:
            raise RasterError("Imagem sem georreferência: não dá para alinhar automaticamente.")
        ids = [i for i in ids if i and i <= src.count] or [1]
        left, top = dst_tr * (0, 0)
        right, bottom = dst_tr * (w, h)
        b = transform_bounds(dst_crs, src.crs, left, bottom, right, top, densify_pts=11)
        win = from_bounds(*b, transform=src.transform).round_offsets().round_lengths()
        win = win.intersection(rasterio.windows.Window(0, 0, src.width, src.height))
        # resolução de leitura: um pouco mais fina que a da grade de destino
        res_dst = abs(dst_tr.a)
        res_src = abs(src.transform.a) if not src.crs.is_geographic else abs(src.transform.a) * 111320 * math.cos(math.radians((b[1] + b[3]) / 2))
        f = max(1.0, res_dst / res_src / 1.5)
        ow, oh = max(1, int(win.width / f)), max(1, int(win.height / f))
        arr = src.read(ids, window=win, out_shape=(len(ids), oh, ow), resampling=Resampling.average, boundless=False).astype("float32")
        msk = src.dataset_mask(window=win, out_shape=(oh, ow), resampling=Resampling.nearest)
        str_ = src.window_transform(win) * Affine.scale(win.width / ow, win.height / oh)
        gray = arr.mean(axis=0)
        gray[msk == 0] = np.nan
        gray[arr.sum(axis=0) == 0] = np.nan
        out = np.full((h, w), np.nan, dtype="float32")
        reproject(gray, out, src_transform=str_, src_crs=src.crs, dst_transform=dst_tr, dst_crs=dst_crs,
                  src_nodata=np.nan, dst_nodata=np.nan, resampling=Resampling.bilinear)
    return out


def _feicao(gray: np.ndarray, res: float) -> np.ndarray:
    """Imagem passa-banda (detalhes de ~0,15 a 3 m: linhas, carreadores, terraços), normalizada, com as bordas da
    área válida suavizadas para não casar o contorno da foto. Usa a intensidade e não as bordas: quando o dossel
    alarga, as duas bordas da linha se afastam, mas o centro da linha fica no mesmo lugar."""
    valid = np.isfinite(gray)
    if valid.sum() < 100:
        return np.zeros_like(gray)
    g = np.where(valid, gray, np.nanmean(gray))
    s1, s2 = max(0.7, 0.15 / res), max(2.0, 3.0 / res)
    bp = ndimage.gaussian_filter(g, s1) - ndimage.gaussian_filter(g, s2)
    peso = ndimage.gaussian_filter(ndimage.binary_erosion(valid, iterations=int(s2) + 2).astype("float32"), s2 / 2)
    m = bp[peso > 0.5] if (peso > 0.5).any() else bp[valid]
    bp = (bp - m.mean()) / (m.std() + 1e-6)
    h, w = gray.shape
    jan = np.outer(np.hanning(h), np.hanning(w)) ** 0.5
    return (np.clip(bp, -4, 4) * peso * jan).astype("float32")


def _correlacao_fase(a: np.ndarray, b: np.ndarray):
    """Deslocamento (linhas, colunas) do conteúdo de b em relação a a, com subpixel, e a nitidez do pico (PSR)."""
    A, B = np.fft.rfft2(a), np.fft.rfft2(b)
    R = A * np.conj(B)
    # branqueamento parcial (raiz da magnitude): o total deixa o pico duplo quando o dossel alarga as linhas
    R /= np.sqrt(np.abs(R)) + 1e-9
    r = np.fft.irfft2(R, s=a.shape)
    r = np.fft.fftshift(r)
    h, w = r.shape
    iy, ix = np.unravel_index(int(np.argmax(r)), r.shape)

    def sub(c, m, p):
        d = m - 2 * c + p
        return 0.0 if abs(d) < 1e-12 else 0.5 * (m - p) / d

    dy = sub(r[iy, ix], r[(iy - 1) % h, ix], r[(iy + 1) % h, ix])
    dx = sub(r[iy, ix], r[iy, (ix - 1) % w], r[iy, (ix + 1) % w])
    # nitidez: pico contra o resto da superfície (fora de uma janela em volta do pico)
    fora = np.ones_like(r, dtype=bool)
    fora[max(0, iy - 5):iy + 6, max(0, ix - 5):ix + 6] = False
    psr = float((r[iy, ix] - r[fora].mean()) / (r[fora].std() + 1e-12))
    # A·conj(B) dá o pico em -d quando b(x) = a(x - d)
    return -((iy - h // 2) + dy), -((ix - w // 2) + dx), psr


def _grade(cx: float, cy: float, meia: float, res: float):
    n = int(math.ceil(2 * meia / res))
    return from_origin(cx - meia, cy + meia, res, res), n, n


def estimar(ref_path: str | Path, mov_path: str | Path, area_lonlat: list[float] | None = None,
            ids_ref=(1, 2, 3), ids_mov=(1, 2, 3)) -> dict:
    """Mede quanto o ortomosaico `mov` está deslocado em relação a `ref`.

    area_lonlat: [oeste, sul, leste, norte] da área de interesse (o croqui); sem ela usa a sobreposição das imagens.
    Retorna {dx_m, dy_m (correção a aplicar em mov: leste, norte), confianca, res_m}.
    """
    with rasterio.open(ref_path) as r, rasterio.open(mov_path) as m:
        for s in (r, m):
            if s.crs is None or s.transform.is_identity:
                raise RasterError("Imagem sem georreferência: não dá para alinhar automaticamente.")
        br = transform_bounds(r.crs, WGS84, *r.bounds)
        bm = transform_bounds(m.crs, WGS84, *m.bounds)
        ov = [max(br[0], bm[0]), max(br[1], bm[1]), min(br[2], bm[2]), min(br[3], bm[3])]
        if ov[2] <= ov[0] or ov[3] <= ov[1]:
            raise RasterError("As duas imagens não se sobrepõem.")
        area = list(area_lonlat) if area_lonlat else ov
        lon, lat = (area[0] + area[2]) / 2, (area[1] + area[3]) / 2
        crs = _crs_metrico(r.crs, lon, lat)
        gsd = []
        for s in (r, m):
            a = abs(s.transform.a)
            gsd.append(a * 111320 * math.cos(math.radians(lat)) if s.crs.is_geographic else a)
    x0, y0, x1, y1 = transform_bounds(WGS84, crs, *area, densify_pts=11)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    meia = max(x1 - x0, y1 - y0) / 2

    # 1) grosso: área + 30 m em volta, ~0,25 m/px ou mais grosso (até 1024 px)
    m1 = meia + MAX_DESLOC_M
    res1 = max(0.25, max(gsd), 2 * m1 / 1024)
    tr, w, h = _grade(cx, cy, m1, res1)
    a = _feicao(_ler_grade(ref_path, crs, tr, w, h, ids_ref), res1)
    b = _feicao(_ler_grade(mov_path, crs, tr, w, h, ids_mov), res1)
    if not a.any() or not b.any():
        raise RasterError("A área do ensaio não aparece nas duas imagens.")
    dr1, dc1, psr1 = _correlacao_fase(a, b)
    ex, ny = dc1 * res1, -dr1 * res1  # conteúdo de mov está deslocado (leste, norte) em relação a ref

    # 2) fino: área + 8 m, até 2048 px, lendo mov já compensado do deslocamento grosso
    m2 = meia + 8
    res2 = max(0.04, max(gsd) * 1.2, 2 * m2 / 2048)
    tr2, w2, h2 = _grade(cx, cy, m2, res2)
    a2 = _feicao(_ler_grade(ref_path, crs, tr2, w2, h2, ids_ref), res2)
    b2 = _feicao(_ler_grade(mov_path, crs, Affine.translation(ex, ny) * tr2, w2, h2, ids_mov), res2)
    dr2, dc2, psr2 = _correlacao_fase(a2, b2)
    if abs(dr2 * res2) < 3 and abs(dc2 * res2) < 3:  # o fino só refina; se pular longe, fica o grosso
        ex, ny = ex + dc2 * res2, ny - dr2 * res2
    conf = min(psr1, psr2)
    return {"dx_m": round(float(-ex), 3), "dy_m": round(float(-ny), 3), "confianca": round(float(conf), 1), "res_m": round(float(res2), 3)}


def deslocar(path: str | Path, dx_m: float, dy_m: float) -> None:
    """Move a georreferência do arquivo dx_m para leste e dy_m para norte (sem mexer nos pixels)."""
    if not path or not Path(path).exists():
        return
    with rasterio.open(path, "r+") as ds:
        if ds.crs is None or ds.transform.is_identity:
            raise RasterError("Imagem sem georreferência: não dá para mover.")
        if ds.crs.is_geographic:
            lat = (ds.bounds.top + ds.bounds.bottom) / 2
            ex, ny = dx_m / (111320.0 * math.cos(math.radians(lat))), dy_m / 110540.0
        else:
            f = (ds.crs.linear_units_factor[1] if ds.crs.linear_units_factor else 1.0) or 1.0
            ex, ny = dx_m / f, dy_m / f
        ds.transform = Affine.translation(ex, ny) * ds.transform


# ---------------------------------------------------------------- pontos de controle (giro, escala e deformação)
# As correções ficam numa transformação afim T em metros locais (leste, norte) em volta de uma âncora (lon0, lat0):
#   E' = a·E + b·N + c ;  N' = d·E + e·N + f
# Assim a mesma correção vale para o ortomosaico e o DSM, mesmo que estejam em projeções diferentes, e dá para desfazer.

IDENT = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]


def _en(lon, lat, ancora):
    lon0, lat0 = ancora
    return (np.asarray(lon) - lon0) * 111320.0 * math.cos(math.radians(lat0)), (np.asarray(lat) - lat0) * 110540.0


def _lonlat(e, n, ancora):
    lon0, lat0 = ancora
    return np.asarray(e) / (111320.0 * math.cos(math.radians(lat0))) + lon0, np.asarray(n) / 110540.0 + lat0


def compor(t2: list, t1: list) -> list:
    """T2 ∘ T1 (primeiro T1, depois T2)."""
    a2, b2, c2, d2, e2, f2 = t2
    a1, b1, c1, d1, e1, f1 = t1
    return [a2 * a1 + b2 * d1, a2 * b1 + b2 * e1, a2 * c1 + b2 * f1 + c2,
            d2 * a1 + e2 * d1, d2 * b1 + e2 * e1, d2 * c1 + e2 * f1 + f2]


def inversa(t: list) -> list:
    a, b, c, d, e, f = t
    det = a * e - b * d
    ia, ib, id_, ie = e / det, -b / det, -d / det, a / det
    return [ia, ib, -(ia * c + ib * f), id_, ie, -(id_ * c + ie * f)]


def ajustar(origem: list, destino: list, modelo: str = "auto") -> dict:
    """Ajusta T (em metros) que leva os pontos `origem` [(E, N)] aos `destino`.

    modelo: "desloc" (1+ pontos), "similar" (giro + escala, 2+), "afim" (deformação, 3+), "auto" = o mais completo
    que os pontos permitem até "similar" (afim só quando pedido: com poucos pontos ele exagera).
    """
    P, Q = np.asarray(origem, float), np.asarray(destino, float)
    n = len(P)
    if n < 1:
        raise RasterError("Marque pelo menos 1 ponto.")
    if modelo == "auto":
        modelo = "similar" if n >= 2 else "desloc"
    if modelo == "afim" and n < 3:
        raise RasterError("A correção com deformação precisa de pelo menos 3 pontos.")
    if modelo == "similar" and n < 2:
        raise RasterError("Giro e escala precisam de pelo menos 2 pontos.")
    if modelo == "desloc":
        c, f = (Q - P).mean(axis=0)
        t = [1.0, 0.0, float(c), 0.0, 1.0, float(f)]
    elif modelo == "similar":
        mp, mq = P.mean(axis=0), Q.mean(axis=0)
        p, q = P - mp, Q - mq
        den = (p ** 2).sum()
        if den < 1e-6:
            raise RasterError("Os pontos estão em cima um do outro: espalhe-os pela área.")
        a = (p[:, 0] * q[:, 0] + p[:, 1] * q[:, 1]).sum() / den
        b = (p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]).sum() / den
        # E' = a·E − b·N + tx ; N' = b·E + a·N + ty
        tx, ty = mq[0] - (a * mp[0] - b * mp[1]), mq[1] - (b * mp[0] + a * mp[1])
        t = [float(a), float(-b), float(tx), float(b), float(a), float(ty)]
    elif modelo == "afim":
        A = np.c_[P, np.ones(n)]
        if np.linalg.matrix_rank(A) < 3:
            raise RasterError("Os pontos estão em linha: para a deformação, espalhe-os pela área.")
        sx = np.linalg.lstsq(A, Q[:, 0], rcond=None)[0]
        sy = np.linalg.lstsq(A, Q[:, 1], rcond=None)[0]
        t = [float(v) for v in (*sx, *sy)]
    else:
        raise RasterError("Modelo de correção desconhecido.")
    R = np.c_[P[:, 0] * t[0] + P[:, 1] * t[1] + t[2], P[:, 0] * t[3] + P[:, 1] * t[4] + t[5]] - Q
    res = np.hypot(R[:, 0], R[:, 1])
    escala = math.sqrt(abs(t[0] * t[4] - t[1] * t[3]))
    giro = math.degrees(math.atan2(t[3] - t[1], t[0] + t[4]))
    if not (0.8 < escala < 1.25) or abs(giro) > 15:
        raise RasterError(f"A correção ficou grande demais (giro {giro:.1f}°, escala {escala:.3f})".replace(".", ",") + f". Confira se clicou nos pontos certos.")
    return {"T": t, "modelo": modelo, "residuos_m": [round(float(r), 3) for r in res],
            "rmse_m": round(float(np.sqrt((res ** 2).mean())), 3), "giro_graus": round(giro, 3), "escala": round(escala, 5)}


def aplicar(path: str | Path, t: list, ancora: list) -> None:
    """Aplica T (metros locais em volta da âncora) à georreferência do arquivo, em qualquer projeção."""
    from rasterio.warp import transform as warp_pts
    if not path or not Path(path).exists():
        return
    with rasterio.open(path, "r+") as ds:
        if ds.crs is None or ds.transform.is_identity:
            raise RasterError("Imagem sem georreferência: não dá para mover.")
        tr = ds.transform
        px = [(0, 0), (ds.width, 0), (0, ds.height)]
        xs, ys = zip(*[tr * p for p in px])
        lon, lat = warp_pts(ds.crs, WGS84, list(xs), list(ys))
        e, n = _en(lon, lat, ancora)
        e2, n2 = t[0] * e + t[1] * n + t[2], t[3] * e + t[4] * n + t[5]
        lon2, lat2 = _lonlat(e2, n2, ancora)
        x2, y2 = warp_pts(WGS84, ds.crs, list(lon2), list(lat2))
        # transformação de pixel → coordenada que leva os 3 cantos aos lugares novos (exata)
        (x0, y0), (x1, y1), (x3, y3) = zip(x2, y2)
        ds.transform = Affine((x1 - x0) / ds.width, (x3 - x0) / ds.height, x0, (y1 - y0) / ds.width, (y3 - y0) / ds.height, y0)
