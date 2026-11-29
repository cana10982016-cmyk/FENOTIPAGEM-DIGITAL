"""Altura = DSM − terreno: voo de solo como DTM, solo estimado e o método antigo (p95 − p5 dentro da parcela)."""
import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform as warp_transform

from app import altura, raster
from app.geometry import plots_of

GSD = 0.05
X0, Y0 = 243000.0, 7531000.0
ROWS, COLS = 2, 4
PW, PH, GAP, BORDA = 6.0, 8.0, 1.5, 4.0        # m
ALT = [[1.2, 2.0, 2.8, 3.4], [1.6, 2.4, 3.0, 3.6]]  # altura verdadeira (m)
W = int(round((2 * BORDA + COLS * PW + (COLS - 1) * GAP) / GSD))
H = int(round((2 * BORDA + ROWS * PH + (ROWS - 1) * GAP) / GSD))


def terreno(xx, yy):
    """Terreno com declive e curvatura (m)."""
    x, y = xx * GSD, yy * GSD
    return 600 + 0.03 * x - 0.02 * y + 0.0006 * (x - 20) ** 2


def plots_px():
    for r in range(ROWS):
        for c in range(COLS):
            x0 = int(round((BORDA + c * (PW + GAP)) / GSD))
            y0 = int(round((BORDA + r * (PH + GAP)) / GSD))
            yield r, c, x0, y0, x0 + int(round(PW / GSD)), y0 + int(round(PH / GSD))


def escreve(path, z, count=1, dtype="float32"):
    with rasterio.open(path, "w", driver="GTiff", width=W, height=H, count=count, dtype=dtype, crs="EPSG:32722",
                       transform=from_origin(X0, Y0, GSD, GSD), nodata=-9999 if dtype == "float32" else None) as d:
        d.write(z if count > 1 else z[None])


def cenario(tmp_path, cobertura=1.0, desnivel=0.0, inclina=0.0, seed=3):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W]
    solo = terreno(xx, yy)
    dsm = solo + rng.normal(0, 0.02, (H, W)) + desnivel + inclina * xx * GSD
    img = np.zeros((3, H, W), "uint8")
    img[0], img[1], img[2] = 150, 110, 80
    for r, c, x0, y0, x1, y1 in plots_px():
        planta = rng.random((y1 - y0, x1 - x0)) < cobertura
        sub = dsm[y0:y1, x0:x1]
        sub[planta] += ALT[r][c] * (0.9 + 0.1 * rng.random(planta.sum()))
        for b, v in enumerate((60, 160, 50)):
            img[b, y0:y1, x0:x1][planta] = v
    escreve(tmp_path / "orto.tif", img, 3, "uint8")
    escreve(tmp_path / "dsm.tif", dsm.astype("float32"))
    escreve(tmp_path / "dtm.tif", (solo + rng.normal(0, 0.02, (H, W))).astype("float32"))


def croqui():
    # cada célula do croqui = parcela + carreador; a margem (% da célula) deixa o carreador de fora
    xa, xb = X0 + BORDA - GAP / 2, X0 + BORDA + COLS * (PW + GAP) - GAP / 2
    ya, yb = Y0 - BORDA + GAP / 2, Y0 - BORDA - ROWS * (PH + GAP) + GAP / 2
    lon, lat = warp_transform("EPSG:32722", "EPSG:4326", [xa, xb, xb, xa], [ya, ya, yb, yb])
    return {"kind": "lonlat", "corners": [[a, b] for a, b in zip(lon, lat)], "rows": ROWS, "cols": COLS, "gx": 1, "gy": 1,
            "margin": 2 * GAP / (PW + GAP) * 100, "cells": [[f"{c + 1}{'AB'[r]}" for c in range(COLS)] for r in range(ROWS)]}


def calcula(tmp_path, dtm=False, metodo=None):
    cq = croqui()
    trts = [{"code": str(i + 1), "sigla": f"T{i + 1}"} for i in range(COLS)]
    plots = plots_of(cq, trts)
    info = {}
    res = raster.compute_flight(tmp_path / "orto.tif", cq, plots, 0.05, None, tmp_path / "dsm.tif",
                                {"alt_metodo": metodo} if metodo else {}, tmp_path / "dtm.tif" if dtm else None, info)
    return res, info


def erros(res):
    out = []
    for r in range(ROWS):
        for c in range(COLS):
            v = res.get(f"{c + 1}{'AB'[r]}")
            out.append(v["ALT"] - ALT[r][c])
    return np.array(out)


def test_superficie_baixa_acha_o_solo():
    rng = np.random.default_rng(0)
    x, y = rng.uniform(0, 50, 400), rng.uniform(0, 50, 400)
    solo = 10 + 0.05 * x - 0.03 * y + 0.001 * x * x
    z = solo + np.where(rng.random(400) < 0.7, 2.5, 0.0) + rng.normal(0, 0.02, 400)  # 70% dos pontos com planta
    sup = altura.superficie_baixa(x, y, z)
    assert abs(sup["frac_solo"] - 0.3) < 0.08
    assert np.abs(altura.avaliar(sup, x, y) - solo).max() < 0.08


def test_dossel_fechado_solo_estimado_melhor_que_parcela(tmp_path):
    # dossel fechado: dentro da parcela não sobra solo, então p95 − p5 erra muito
    cenario(tmp_path, cobertura=1.0)
    antigo = erros(calcula(tmp_path, metodo="parcela")[0])
    novo, info = calcula(tmp_path)
    assert info["tipo"] == "estimado"
    assert np.abs(antigo).mean() > 1.0
    assert np.abs(erros(novo)).max() < 0.15
    # volume do dossel = cobertura × altura
    v = novo["1A"]
    assert abs(v["VOL"] - v["CC"] / 100 * v["ALT"]) < 1e-9


def test_voo_de_solo_com_desnivel_entre_voos(tmp_path):
    # voo sem GCP: DSM 3,2 m acima e levemente inclinado em relação ao voo de solo
    cenario(tmp_path, cobertura=0.85, desnivel=3.2, inclina=0.004)
    res, info = calcula(tmp_path, dtm=True)
    assert info["tipo"] == "dtm"
    assert abs(info["desnivel_m"] - 3.2 - 0.004 * W * GSD / 2) < 0.15
    assert np.abs(erros(res)).max() < 0.12


def test_voo_de_solo_sem_alinhar_mostra_o_desnivel(tmp_path):
    cenario(tmp_path, cobertura=0.85, desnivel=1.0)
    cq = croqui()
    with rasterio.open(tmp_path / "dsm.tif") as d, rasterio.open(tmp_path / "dtm.tif") as t:
        b = altura.modelo_base(d, cq, t, alinhar=False)
    assert b["tipo"] == "dtm" and b["sup"]["coef"] == [0.0]
