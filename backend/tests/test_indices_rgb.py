"""Novos índices RGB: TGI, NGBDI e cor da planta em CIELab."""
import numpy as np
import pytest

from app import raster


def test_cielab_de_cores_conhecidas():
    # sRGB (0, 128, 0) → L* ≈ 46,2; a* ≈ −51,7; b* ≈ 49,9
    lab = raster._lab_medias(np.array([0.0]), np.array([128.0]), np.array([0.0]))
    assert lab["LAB_L"] == pytest.approx(46.2, abs=0.3) and lab["LAB_A"] == pytest.approx(-51.7, abs=0.5)
    assert lab["LAB_B"] == pytest.approx(49.9, abs=0.5)
    branco = raster._lab_medias(np.array([255.0]), np.array([255.0]), np.array([255.0]))
    assert branco["LAB_L"] == pytest.approx(100, abs=0.1) and abs(branco["LAB_A"]) < 0.1


def test_indices_na_parcela():
    rng = np.random.default_rng(0)
    n = 2000
    planta = rng.random(n) < 0.6
    R = np.where(planta, 55, 150).astype("float32")
    G = np.where(planta, 125, 105).astype("float32")
    B = np.where(planta, 45, 75).astype("float32")
    r = raster.pixel_indices(R, G, B, 0.05)
    assert r["NGBDI"] == pytest.approx(np.mean((G - B) / (G + B)), rel=1e-5)
    assert r["TGI"] == pytest.approx(np.mean((G - 0.39 * R - 0.61 * B) / 255), rel=1e-5)
    # a cor CIELab é só da planta: igual à de um pixel de planta
    lab = raster._lab_medias(np.array([55.0]), np.array([125.0]), np.array([45.0]))
    assert r["LAB_A"] == pytest.approx(lab["LAB_A"], rel=1e-5) and r["LAB_A"] < 0
    # média ponderada pelos pixels de planta ao juntar as células
    a = raster.pixel_indices(R[:1000], G[:1000], B[:1000], 0.05)
    b = raster.pixel_indices(R[1000:], G[1000:], B[1000:], 0.05)
    assert raster._merge([a, b])["LAB_A"] == pytest.approx(lab["LAB_A"], rel=1e-5)
