"""Mato (grama-seda) no exemplo sintético: detecção pela entrelinha + cor/textura, fora da cobertura e das falhas."""
import importlib.util
import tempfile
from pathlib import Path

import numpy as np
from rasterio.warp import transform as warp_transform

from app import raster
from app.geometry import plots_of

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("gerar", ROOT / "exemplos" / "gerar_ortomosaico.py")
gerar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gerar)

TRTS = [{"code": str(i), "sigla": f"T{i}", "nome": "", "ctrl": i == 1} for i in range(1, 7)]


def _run(tmp: Path, com_mato: bool, **aj):
    info = gerar.gerar(tmp, mato=com_mato)
    xs, ys = zip(*info["cantos_utm"])
    lon, lat = warp_transform(info["crs"], "EPSG:4326", list(xs), list(ys))
    cro = {"kind": "lonlat", "corners": [[a, b] for a, b in zip(lon, lat)], "rows": 4, "cols": 6, "margin": 15,
           "gx": 2, "gy": 3, "cells": info["layout"]}
    res = raster.compute_flight(tmp / "ortomosaico_exemplo_cana.tif", cro, plots_of(cro, TRTS), 0.05,
                                ajustes={"espac_m": 1.5, "falha_min_m": 0.5, **aj})
    return info, res


def test_mato_detectado_e_fora_da_cobertura_e_das_falhas():
    info, res = _run(Path(tempfile.mkdtemp(prefix="fenot-mato-")), True)
    _, sem = _run(Path(tempfile.mkdtemp(prefix="fenot-mato-off-")), True, mato=False)
    est, real = [], []
    for pid, v in res.items():
        t = info["verdade"][pid]
        est.append(v["MATO"])
        real.append(t["mato_pct"])
        # falha com grama-seda continua falha
        assert abs(v["FALHA"] - t["falha_pct"]) < 3.5, (pid, v["FALHA"], t["falha_pct"])
        # sem tirar o mato, a cobertura fica inflada; tirando, fica perto da cana real (a borda da parcela entra no cálculo)
        assert v["CC"] < sem[pid]["CC"]
        assert all(c is None or "MATO" in c for c in v["cells"])
    est, real = np.array(est), np.array(real)
    assert np.corrcoef(est, real)[0, 1] > 0.9
    assert np.mean(np.abs(est - real)) < 2.0, (est.round(1), real.round(1))
    # sem a detecção, a grama-seda numa falha esconde a falha
    assert np.mean([sem[p]["FALHA"] for p in sem]) < np.mean([res[p]["FALHA"] for p in res])


def test_sem_mato_nao_inventa():
    info, res = _run(Path(tempfile.mkdtemp(prefix="fenot-semmato-")), False)
    assert max(v["MATO"] for v in res.values()) < 0.5
