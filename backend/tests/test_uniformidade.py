"""Uniformidade da parcela: percentis e CV da altura pelo DSM e solo visível."""
import numpy as np

from app import altura, raster

from test_avaliacoes import _run  # noqa: E402


def test_cv_sobe_com_dossel_irregular():
    rng = np.random.default_rng(0)
    solo = np.zeros(400)
    lisa = np.r_[solo, 2.0 + rng.normal(0, 0.05, 1600)]
    irregular = np.r_[solo, np.where(rng.random(1600) < 0.5, 1.2, 2.2) + rng.normal(0, 0.05, 1600)]
    a, b = altura.uniformidade(lisa, 2.05), altura.uniformidade(irregular, 2.25)
    assert a["ALT_CV"] < 5 < b["ALT_CV"]
    assert abs(a["ALT_P50"] - 2.0) < 0.05 and b["ALT_P50"] < 2.1
    assert altura.uniformidade(lisa, 0.1) == {}  # planta pequena: não calcula


def test_parcelas_do_exemplo():
    _, res = _run()
    for v in res.values():
        assert 0 < v["ALT_CV"] < 15 and v["ALT_P50"] <= v["ALT"] + 0.05
        assert set(v["alt_pct"]) == {"p10", "p25", "p50", "p75", "p90"}
        assert 0 <= v["SOLO"] <= 100 and abs(v["SOLO"] + v["CC"] - 100) < 5  # sem sombra no exemplo
        assert all(c is None or "SOLO" in c for c in v["cells"])
