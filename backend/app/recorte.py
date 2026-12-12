"""Recorte do ortomosaico e do DSM montados pelo OpenDroneMap na área do ensaio.

Cada foto cobre bem mais que a linha de voo (a 40 m, uns 60 × 40 m), então o ODM devolve um mosaico
muito maior que o plano de voo. Nas bordas cada ponto aparece em poucas fotos e a imagem sai deformada
(manchas "derretidas", riscos). Aqui o mosaico é cortado na área do plano de voo (e do croqui) mais uma
margem, e o que fica fora vira transparente/sem dado.
"""
from __future__ import annotations

import logging
import math
import os
from pathlib import Path

import rasterio
from rasterio.enums import ColorInterp
from rasterio.features import geometry_mask
from rasterio.windows import Window, from_bounds
from rasterio.warp import transform_geom

log = logging.getLogger("fenotipagem.recorte")
MARGEM_M = 15.0
FAIXA = 1024  # linhas por vez


def pontos_ensaio(ajustes: dict | None, croqui: dict | None) -> list[tuple[float, float]]:
    """(lon, lat) da área do plano de voo e dos cantos do croqui."""
    pts: list[tuple[float, float]] = []
    try:
        pv = ((ajustes or {}).get("plano_voo") or {}).get("area") or []
        if len(pv) >= 3:
            pts += [(float(lo), float(la)) for la, lo in pv]
        c = croqui or {}
        if c.get("kind") == "lonlat" and c.get("corners"):
            pts += [(float(lo), float(la)) for lo, la in c["corners"]]
    except (TypeError, ValueError):
        return []
    return [p for p in pts if -180 <= p[0] <= 180 and -90 <= p[1] <= 90 and (p[0] or p[1])]


def _hull(p):
    p = sorted(set(p))
    if len(p) < 3:
        return p
    cr = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])  # noqa: E731
    lo, up = [], []
    for q in p:
        while len(lo) >= 2 and cr(lo[-2], lo[-1], q) <= 0:
            lo.pop()
        lo.append(q)
    for q in reversed(p):
        while len(up) >= 2 and cr(up[-2], up[-1], q) <= 0:
            up.pop()
        up.append(q)
    return lo[:-1] + up[:-1]  # anti-horário


def poligono(pts: list[tuple[float, float]], margem_m: float = MARGEM_M) -> dict | None:
    """Envoltória convexa dos pontos, alargada em margem_m metros, como GeoJSON em lon/lat."""
    if len(pts) < 3:
        return None
    lon0, lat0 = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    ky, kx = 111132.92, 111412.84 * math.cos(math.radians(lat0))
    h = _hull([((lo - lon0) * kx, (la - lat0) * ky) for lo, la in pts])
    if len(h) < 3:
        return None
    n = len(h)
    out = []
    for i in range(n):
        a, v, b = h[i - 1], h[i], h[(i + 1) % n]
        # normais para fora das duas arestas (polígono anti-horário: fora = direita)
        def nrm(p, q):
            dx, dy = q[0] - p[0], q[1] - p[1]
            L = math.hypot(dx, dy) or 1.0
            return dy / L, -dx / L
        n1, n2 = nrm(a, v), nrm(v, b)
        k = 1.0 + n1[0] * n2[0] + n1[1] * n2[1]
        k = max(k, 0.3)  # cantos muito agudos não estouram
        out.append((v[0] + margem_m * (n1[0] + n2[0]) / k, v[1] + margem_m * (n1[1] + n2[1]) / k))
    ring = [(x / kx + lon0, y / ky + lat0) for x, y in out]
    return {"type": "Polygon", "coordinates": [ring + [ring[0]]]}


def recortar(path: str | Path, geom_lonlat: dict) -> str:
    """Corta o GeoTIFF no polígono (lon/lat), no próprio arquivo, em faixas (pouca memória: o servidor
    tem 4 GB e um mosaico de 1 cm/px passa fácil de 1 GB). Devolve "ok" ou o motivo de não ter cortado;
    nesse caso o arquivo fica como estava."""
    path = Path(path)
    tmp = path.with_suffix(".recorte.tif")
    try:
        with rasterio.open(path) as src:
            if not src.crs:
                return "sem georreferência"
            g = transform_geom("EPSG:4326", src.crs, geom_lonlat)
            xs = [c[0] for c in g["coordinates"][0]]
            ys = [c[1] for c in g["coordinates"][0]]
            win = from_bounds(min(xs), min(ys), max(xs), max(ys), transform=src.transform)
            win = win.round_offsets().round_lengths().intersection(Window(0, 0, src.width, src.height))
            if win.width < 10 or win.height < 10:
                return "área do ensaio fora da imagem"
            if win.width * win.height > 0.97 * src.width * src.height:
                return "imagem já do tamanho da área"
            temalfa = src.count == 4 and src.colorinterp[3] == ColorInterp.alpha
            nodata = src.nodata if src.nodata is not None else (None if temalfa else (0 if src.dtypes[0] == "uint8" else -9999.0))
            tr = src.window_transform(win)
            prof = src.profile.copy()
            for k in ("photometric", "compress", "jpeg_quality", "predictor", "interleave"):
                prof.pop(k, None)
            prof.update(height=int(win.height), width=int(win.width), transform=tr, nodata=nodata,
                        compress="deflate", tiled=True, blockxsize=512, blockysize=512, BIGTIFF="IF_SAFER")
            if src.count >= 3 and src.dtypes[0] == "uint8":
                prof["photometric"] = "RGB"
            with rasterio.open(tmp, "w", **prof) as dst:
                dst.colorinterp = src.colorinterp
                for r0 in range(0, int(win.height), FAIXA):
                    h = min(FAIXA, int(win.height) - r0)
                    w = Window(win.col_off, win.row_off + r0, win.width, h)
                    arr = src.read(window=w)
                    fora = geometry_mask([g], out_shape=(h, int(win.width)), transform=src.window_transform(w))
                    if temalfa:
                        arr[3][fora] = 0
                    else:
                        arr[:, fora] = nodata
                    dst.write(arr, window=Window(0, r0, win.width, h))
        os.replace(tmp, path)
        return "ok"
    except Exception as e:  # noqa: BLE001
        log.exception("não consegui recortar %s", path)
        tmp.unlink(missing_ok=True)
        return f"erro: {type(e).__name__}: {e}"[:200]


def marca(path: str | Path) -> Path:
    return Path(f"{path}.recortado")


def recortar_voo(caminho: str | None, dsm: str | None, ajustes: dict | None, croqui: dict | None) -> str:
    """Recorta ortomosaico e DSM de um voo montado pelo ODM na área do ensaio, uma vez só. A marca é gravada
    antes de cortar: se o servidor cair no meio, não tenta de novo em todo reinício. Devolve "ok" ou o motivo."""
    if not caminho or not Path(caminho).exists():
        return "arquivo não encontrado"
    if marca(caminho).exists() and marca(caminho).read_text().strip() != "sem recorte":  # "sem recorte": versão antiga, tenta de novo
        return "já recortado antes"
    geom = poligono(pontos_ensaio(ajustes, croqui))
    if not geom:
        return "ensaio sem área do plano de voo nem croqui no mapa"
    marca(caminho).write_text("tentando")
    res = recortar(caminho, geom)
    if res == "ok" and dsm and Path(dsm).exists():
        rd = recortar(dsm, geom)
        if rd != "ok":
            log.warning("DSM de %s não recortado: %s", caminho, rd)
    marca(caminho).write_text(res)
    return res


# resultado do último recorte de cada voo, mostrado em /api/saude (para conferir sem acessar o servidor)
RESULTADOS: dict[int, str] = {}


def registrar(fid: int, res: str) -> None:
    RESULTADOS[int(fid)] = res
