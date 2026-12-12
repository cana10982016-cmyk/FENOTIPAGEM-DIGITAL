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
from rasterio.mask import mask as rio_mask
from rasterio.warp import transform_geom

log = logging.getLogger("fenotipagem.recorte")
MARGEM_M = 15.0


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


def recortar(path: str | Path, geom_lonlat: dict) -> bool:
    """Corta o GeoTIFF no polígono (lon/lat), no próprio arquivo. Devolve False se não deu (sem georreferência,
    polígono fora da imagem...), e aí o arquivo fica como estava."""
    path = Path(path)
    tmp = path.with_suffix(".recorte.tif")
    try:
        with rasterio.open(path) as src:
            if not src.crs:
                return False
            g = transform_geom("EPSG:4326", src.crs, geom_lonlat)
            temalfa = src.count == 4 and src.colorinterp[3].name == "alpha"
            nodata = src.nodata if src.nodata is not None else (0 if temalfa or src.dtypes[0] == "uint8" else -9999.0)
            arr, tr = rio_mask(src, [g], crop=True, nodata=nodata, filled=True)
            if arr.shape[1] < 10 or arr.shape[2] < 10:
                return False
            # recorte quase do mesmo tamanho: não vale reescrever
            if arr.shape[1] * arr.shape[2] > 0.97 * src.width * src.height:
                return False
            prof = src.profile.copy()
            prof.update(height=arr.shape[1], width=arr.shape[2], transform=tr, nodata=None if temalfa else nodata,
                        compress="deflate", tiled=True, blockxsize=512, blockysize=512, BIGTIFF="IF_SAFER")
            with rasterio.open(tmp, "w", **prof) as dst:
                dst.write(arr)
                dst.colorinterp = src.colorinterp
        os.replace(tmp, path)
        return True
    except Exception:  # noqa: BLE001
        log.exception("não consegui recortar %s", path)
        tmp.unlink(missing_ok=True)
        return False


def marca(path: str | Path) -> Path:
    return Path(f"{path}.recortado")


def recortar_voo(caminho: str | None, dsm: str | None, ajustes: dict | None, croqui: dict | None) -> bool:
    """Recorta ortomosaico e DSM de um voo montado pelo ODM na área do ensaio, uma vez só (deixa uma marca)."""
    if not caminho or not Path(caminho).exists() or marca(caminho).exists():
        return False
    geom = poligono(pontos_ensaio(ajustes, croqui))
    if not geom:
        return False
    ok = recortar(caminho, geom)
    if dsm and Path(dsm).exists():
        recortar(dsm, geom)
    marca(caminho).write_text("ok" if ok else "sem recorte")
    return ok
