"""Altura de plantas pelo modelo 3D do voo (DSM), descontando o terreno.

Altura = DSM − terreno. O terreno vem, em ordem de preferência:

1. de um voo de referência com o solo exposto (logo após o plantio ou o corte), marcado no ensaio: o DSM desse voo
   é o modelo do terreno (DTM). É o método de Martello et al. (2025, AgriEngineering 7(12): 403, ESALQ), que chegou
   a R² = 0,96 contra a altura medida no campo;
2. sem voo de referência, de uma superfície do solo estimada no próprio voo: os pontos mais baixos das células de
   2 m em volta e dentro do croqui (carreadores, entrelinhas e falhas), ajustados por uma superfície suave que
   acompanha o declive do terreno;
3. no modo "dentro da parcela", como antes: percentil 95 menos percentil 5 do DSM dentro de cada parcela.

Voos sem pontos de controle (GCP/RTK) costumam sair com alguns centímetros ou metros de diferença de altitude
(e às vezes inclinados) entre uma data e outra. Por isso, com o voo de referência, a diferença DSM − DTM é
alinhada pelos pontos de solo do voo atual (a mesma superfície suave, ajustada sobre a diferença).
"""
from __future__ import annotations

import math

import numpy as np
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from rasterio.warp import reproject, transform_geom
from rasterio.windows import Window, from_bounds

CELULA_M = 2.0       # tamanho da célula para achar os pontos de solo
MARGEM_M = 4.0       # quanto além do contorno do croqui entra na busca de solo
TOL_SOLO = 0.15      # pontos até 15 cm acima da superfície contam como solo
MAX_PX = 1600        # leitura reduzida da área toda (só para achar o solo)


def _escala(ds, lat: float | None = None) -> tuple[float, float]:
    """Metros por unidade do arquivo, em x e y."""
    if ds.crs is not None and ds.crs.is_geographic:
        lat = lat or 0.0
        return 111320.0 * math.cos(math.radians(lat)), 110540.0
    f = (ds.crs.linear_units_factor[1] if ds.crs is not None and ds.crs.linear_units_factor else 1.0) or 1.0
    return f, f


def _area(ds, croqui: dict, margem_m: float):
    """Contorno do croqui (com margem) nas coordenadas do arquivo."""
    from .raster import _to_src_geom, offset_quad
    ring = _to_src_geom(croqui["corners"], croqui.get("kind") or "lonlat", ds)["coordinates"][0][:4]
    kx, ky = _escala(ds, float(np.mean([q[1] for q in ring])))
    loc = [[q[0] * kx, q[1] * ky] for q in ring]
    return [[x / kx, y / ky] for x, y in offset_quad(loc, margem_m)]


def _ler(ds, quad, max_px: int = MAX_PX):
    """Lê a área do quadrilátero reduzida para no máximo max_px de lado. Devolve (z com nan, transform)."""
    xs, ys = [q[0] for q in quad], [q[1] for q in quad]
    win = from_bounds(min(xs), min(ys), max(xs), max(ys), ds.transform)
    win = win.round_offsets().round_lengths().intersection(Window(0, 0, ds.width, ds.height))
    if win.width < 2 or win.height < 2:
        return None, None
    k = max(1.0, max(win.width, win.height) / max_px)
    h, w = max(2, int(win.height / k)), max(2, int(win.width / k))
    z = ds.read(1, window=win, out_shape=(h, w), masked=True, resampling=Resampling.nearest).astype("float64").filled(np.nan)
    if ds.nodata is not None:
        z[z == ds.nodata] = np.nan
    z[(z < -1000) | (z > 10000)] = np.nan
    tr = ds.window_transform(win) * Affine.scale(win.width / w, win.height / h)
    geom = {"type": "Polygon", "coordinates": [quad + [quad[0]]]}
    fora = geometry_mask([geom], out_shape=z.shape, transform=tr)
    z[fora] = np.nan
    return z, tr


def _no_grid(dtm, dst_shape, dst_tr, dst_crs):
    """DTM reamostrado (bilinear) para a grade de destino."""
    out = np.full(dst_shape, np.nan, dtype="float64")
    src = dtm.read(1, masked=True).astype("float64").filled(np.nan) if dtm.width * dtm.height <= 4e7 else None
    if src is not None:
        if dtm.nodata is not None:
            src[src == dtm.nodata] = np.nan
        reproject(src, out, src_transform=dtm.transform, src_crs=dtm.crs, dst_transform=dst_tr, dst_crs=dst_crs,
                  resampling=Resampling.bilinear, src_nodata=np.nan, dst_nodata=np.nan)
    else:  # DTM muito grande: lê da banda direto
        from rasterio import band
        reproject(band(dtm, 1), out, dst_transform=dst_tr, dst_crs=dst_crs, resampling=Resampling.bilinear,
                  src_nodata=dtm.nodata, dst_nodata=np.nan)
    out[(out < -1000) | (out > 10000)] = np.nan
    return out


def _termos(u, v, grau: int):
    cols = [np.ones_like(u)]
    if grau >= 1:
        cols += [u, v]
    if grau >= 2:
        cols += [u * u, u * v, v * v]
    return np.column_stack(cols)


def superficie_baixa(x, y, z, tol: float = TOL_SOLO) -> dict | None:
    """Ajusta uma superfície suave (plano ou quadrática) apoiada nos pontos mais baixos.

    Começa pela média e, a cada passo, descarta os pontos que ficaram mais de `tol` acima da superfície
    (planta) e os muito abaixo (buracos, ruído). Converge para o solo quando há solo visível em parte da área.
    """
    x, y, z = map(lambda a: np.asarray(a, float), (x, y, z))
    ok = np.isfinite(z)
    x, y, z = x[ok], y[ok], z[ok]
    n = len(z)
    if n < 4:
        return None
    cx, cy = float(x.mean()), float(y.mean())
    s = float(max(np.ptp(x), np.ptp(y), 1e-9)) / 2
    u, v = (x - cx) / s, (y - cy) / s
    grau = 2 if n >= 30 else 1 if n >= 8 else 0
    keep = np.ones(n, bool)
    coef = None
    for _ in range(30):
        A = _termos(u[keep], v[keep], grau)
        coef, *_ = np.linalg.lstsq(A, z[keep], rcond=None)
        r = z - _termos(u, v, grau) @ coef
        nova = (r <= tol) & (r >= -1.0)
        if nova.sum() < max(4, 0.05 * n, A.shape[1] + 2):
            # poucos pontos: fica com os mais baixos
            nova = r <= np.percentile(r, 10)
        if np.array_equal(nova, keep):
            break
        keep = nova
    rr = z - _termos(u, v, grau) @ coef
    return {"cx": cx, "cy": cy, "s": s, "grau": grau, "coef": [float(c) for c in coef],
            "frac_solo": float(keep.mean()), "n": int(n), "rms": float(np.sqrt(np.mean(rr[keep] ** 2)))}


def avaliar(sup: dict, x, y):
    u, v = (np.asarray(x, float) - sup["cx"]) / sup["s"], (np.asarray(y, float) - sup["cy"]) / sup["s"]
    shp = u.shape
    return (_termos(u.ravel(), v.ravel(), sup["grau"]) @ np.asarray(sup["coef"])).reshape(shp)


def _pontos_celulas(z, tr, cel_px: int):
    """Percentil 5 de cada célula (pontos candidatos a solo)."""
    H, W = z.shape
    xs, ys, zs = [], [], []
    for r0 in range(0, H, cel_px):
        for c0 in range(0, W, cel_px):
            blk = z[r0:r0 + cel_px, c0:c0 + cel_px]
            val = blk[np.isfinite(blk)]
            if val.size < max(4, blk.size * 0.3):
                continue
            q = np.percentile(val, 5)
            # posição: centro da célula
            X, Y = tr * (c0 + blk.shape[1] / 2, r0 + blk.shape[0] / 2)
            xs.append(X); ys.append(Y); zs.append(q)
    return np.array(xs), np.array(ys), np.array(zs)


def modelo_base(dsm, croqui: dict, dtm=None, alinhar: bool = True) -> dict | None:
    """Prepara a base da altura para um voo. `dsm` e `dtm` são datasets abertos do rasterio.

    Devolve {"tipo": "dtm" | "estimado", "sup": superfície (no CRS do DSM), "frac_solo", "desnivel_m"...}.
    """
    if not croqui.get("corners") or len(croqui["corners"]) != 4:
        return None
    try:
        quad = _area(dsm, croqui, MARGEM_M)
    except Exception:  # noqa: BLE001 - croqui em pixels de outro arquivo, por exemplo
        return None
    z, tr = _ler(dsm, quad)
    if z is None or np.isfinite(z).sum() < 50:
        return None
    if dtm is not None:
        base = _no_grid(dtm, z.shape, tr, dsm.crs)
        if np.isfinite(base).sum() < 50 or np.isfinite(z - base).sum() < 50:
            return {"tipo": "erro", "msg": "O voo de solo não cobre a área do croqui."}
        z = z - base
    kx, _ = _escala(dsm, tr.f)
    cel = max(2, int(round(CELULA_M / (abs(tr.a) * kx))))
    xs, ys, zs = _pontos_celulas(z, tr, cel)
    if dtm is not None and not alinhar:
        sup = {"cx": 0.0, "cy": 0.0, "s": 1.0, "grau": 0, "coef": [0.0], "frac_solo": None, "n": len(zs), "rms": None}
    else:
        sup = superficie_baixa(xs, ys, zs)
    if sup is None:
        return None
    out = {"tipo": "dtm" if dtm is not None else "estimado", "sup": sup, "frac_solo": sup.get("frac_solo"),
           "pontos": int(len(zs))}
    if dtm is not None:
        out["desnivel_m"] = float(avaliar(sup, [sup["cx"]], [sup["cy"]])[0])  # diferença de altitude entre os voos
    return out


def altura_parcela(dsm, geom, src_crs, base: dict | None, dtm=None) -> dict | None:
    """Altura da parcela: percentil 95 de (DSM − terreno). Sem base, usa p95 − p5 dentro da parcela."""
    g = geom
    if src_crs is not None and dsm.crs is not None and src_crs != dsm.crs:
        g = transform_geom(src_crs, dsm.crs, g)
    inv = ~dsm.transform
    pix = [inv * tuple(pt[:2]) for pt in g["coordinates"][0]]
    c0, r0 = max(0, math.floor(min(x for x, _ in pix))), max(0, math.floor(min(y for _, y in pix)))
    c1, r1 = min(dsm.width, math.ceil(max(x for x, _ in pix))), min(dsm.height, math.ceil(max(y for _, y in pix)))
    if c1 <= c0 or r1 <= r0:
        return None
    win = Window(c0, r0, c1 - c0, r1 - r0)
    wtr = dsm.window_transform(win)
    z = dsm.read(1, window=win, masked=True).astype("float64").filled(np.nan)
    if dsm.nodata is not None:
        z[z == dsm.nodata] = np.nan
    inside = geometry_mask([g], out_shape=z.shape, transform=wtr, invert=True)
    usa_base = base is not None and base.get("tipo") in ("dtm", "estimado")
    if usa_base:
        if base["tipo"] == "dtm":
            if dtm is None:
                return None
            z = z - _no_grid(dtm, z.shape, wtr, dsm.crs)
        rr, cc = np.mgrid[0:z.shape[0], 0:z.shape[1]]
        X = wtr.a * (cc + .5) + wtr.b * (rr + .5) + wtr.c
        Y = wtr.d * (cc + .5) + wtr.e * (rr + .5) + wtr.f
        z = z - avaliar(base["sup"], X, Y)
    vals = z[inside]
    vals = vals[np.isfinite(vals)]
    if vals.size < 20:
        return None
    if usa_base:
        p50, p95, p99 = np.percentile(vals, [50, 95, 99])
        out = {"ALT": float(max(p95, 0.0)), "alt_max": float(max(p99, 0.0)), "alt_mediana": float(p50)}
        rel = vals
    else:
        p5, p95, p99 = np.percentile(vals, [5, 95, 99])
        out = {"ALT": float(p95 - p5), "alt_max": float(p99 - p5)}
        rel = vals - p5
    out.update(uniformidade(rel, out["ALT"]))
    return out


def uniformidade(rel: np.ndarray, alt: float) -> dict:
    """Uniformidade do dossel pelos pixels de planta (altura acima de 30% da altura da parcela): percentis e CV da altura.
    Parcelas desuniformes (falhas, touceiras fracas, acamamento) têm CV alto e mediana baixa em relação ao p95.
    Percentis e CV da altura pelo DSM ajudaram a prever a população de colmos na Austrália (R² 0,79)."""
    if not alt or alt <= 0.15:
        return {}
    dossel = rel[rel > 0.3 * alt]
    if dossel.size < 20:
        return {}
    p10, p25, p50, p75, p90 = (float(x) for x in np.percentile(dossel, [10, 25, 50, 75, 90]))
    m = float(dossel.mean())
    return {"ALT_P50": p50, "ALT_CV": float(dossel.std() / m * 100) if m > 0 else None,
            "alt_pct": {"p10": round(p10, 3), "p25": round(p25, 3), "p50": round(p50, 3), "p75": round(p75, 3), "p90": round(p90, 3)}}


def taxa_crescimento(voos: list[tuple[int, str, dict]]) -> dict[int, dict]:
    """Taxa de crescimento em altura (CRESC, cm/dia) de cada parcela desde o voo anterior que mediu a altura dela.

    voos: [(id, "AAAA-MM-DD", resultados)]. Devolve {id: resultados com CRESC} só dos voos que mudaram.
    Precisa das datas alinhadas entre si (mesmo lugar) para comparar parcela com parcela.
    """
    from datetime import date

    def dia(d):
        try:
            return date.fromisoformat(str(d)[:10])
        except (TypeError, ValueError):
            return None

    seq = sorted([(dia(d), i, r) for i, d, r in voos if r and dia(d)], key=lambda x: (x[0], x[1]))
    ultimo: dict[str, tuple] = {}  # parcela -> (data, altura)
    mud: dict[int, dict] = {}
    for d, i, res in seq:
        novo = {}
        for pid, v in res.items():
            v = dict(v or {})
            antes = v.pop("CRESC", None)
            alt = v.get("ALT")
            if alt is not None and pid in ultimo and (d - ultimo[pid][0]).days > 0:
                d0, a0 = ultimo[pid]
                v["CRESC"] = round((alt - a0) * 100.0 / (d - d0).days, 3)
            if alt is not None:
                ultimo[pid] = (d, alt)
            if v.get("CRESC") != antes:
                mud[i] = None
            novo[pid] = v
        if i in mud:
            mud[i] = novo
    return mud
