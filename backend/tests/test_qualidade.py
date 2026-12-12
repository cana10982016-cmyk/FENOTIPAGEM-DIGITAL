"""Qualidade do voo: nitidez, sombra de nuvem, cobertura do croqui e estouro."""
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform as warp_transform
from scipy import ndimage

from app import qualidade

TMP = Path(tempfile.mkdtemp(prefix="fenotipagem-qual-"))
X0, Y0, GSD, N = 243000.0, 7531000.0, 0.02, 3000  # 60 m × 60 m a 2 cm


def _cena():
    rng = np.random.default_rng(5)
    yy, xx = np.mgrid[0:N, 0:N]
    linhas = (np.sin(2 * np.pi * xx * GSD / 1.5) > 0.2) & (rng.random((N, N)) > 0.3)
    img = np.empty((3, N, N), "float32")
    for b, v in enumerate((175, 130, 100)):
        img[b] = v + rng.normal(0, 14, (N, N))
    for b, v in enumerate((70, 150, 55)):
        img[b][linhas] = v + rng.normal(0, 14, int(linhas.sum()))
    return img, yy, xx


def _grava(name, img):
    p = TMP / name
    with rasterio.open(p, "w", driver="GTiff", width=N, height=N, count=3, dtype="uint8", crs="EPSG:32722",
                       transform=from_origin(X0, Y0, GSD, GSD)) as d:
        d.write(np.clip(img, 0, 255).astype("uint8"))
    return p


def _croqui(x0=5, x1=55):
    xs, ys = [X0 + x0, X0 + x1, X0 + x1, X0 + x0], [Y0 - 5, Y0 - 5, Y0 - 55, Y0 - 55]
    lon, lat = warp_transform("EPSG:32722", "EPSG:4326", xs, ys)
    return {"kind": "lonlat", "corners": [[a, b] for a, b in zip(lon, lat)], "rows": 2, "cols": 2}


def test_qualidade():
    img, yy, xx = _cena()
    q = qualidade.avaliar(_grava("ok.tif", img), _croqui())
    assert q["nivel"] == "ok", q
    assert q["cobertura_pct"] > 99 and q["nitidez"] >= 70 and q["sombra_pct"] < 5 and abs(q["gsd_cm"] - 2) < 0.01

    q = qualidade.avaliar(_grava("borrada.tif", ndimage.gaussian_filter(img, (0, 2.5, 2.5))), _croqui())
    assert q["nitidez"] < 50 and q["nivel"] == "ruim", q

    # sombra de nuvem: mais escura e azulada (só a luz do céu), numa mancha de 18 m de raio
    r = np.hypot(xx - 1500, yy - 1500) * GSD
    t = np.clip((r - 18) / 4, 0, 1)
    fac = np.array([0.38, 0.43, 0.6], "float32")[:, None, None]
    q = qualidade.avaliar(_grava("sombra.tif", img * (t + (1 - t) * fac)), _croqui())
    assert q["sombra_pct"] > 15 and q["nivel"] == "ruim", q

    # croqui saindo da imagem
    q = qualidade.avaliar(TMP / "ok.tif", _croqui(30, 90))
    assert q["cobertura_pct"] < 60 and any("cobre só" in a for a in q["avisos"]), q
