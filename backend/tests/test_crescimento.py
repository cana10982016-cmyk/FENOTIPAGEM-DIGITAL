"""Taxa de crescimento em altura entre datas (CRESC, cm/dia)."""
from app.altura import taxa_crescimento


def test_taxa_crescimento():
    v1 = {"1A": {"ALT": 0.50}, "2A": {"ALT": 0.40}}
    v2 = {"1A": {"ALT": 1.10}, "2A": {}}           # 2A sem altura neste voo
    v3 = {"1A": {"ALT": 1.40}, "2A": {"ALT": 1.30}, "3A": {"ALT": 1.0}}
    mud = taxa_crescimento([(3, "2026-12-01", v3), (1, "2026-10-01", v1), (2, "2026-10-31", v2)])
    assert set(mud) == {2, 3}
    assert abs(mud[2]["1A"]["CRESC"] - 2.0) < 1e-9          # 60 cm em 30 dias
    assert "CRESC" not in mud[2]["2A"]
    assert abs(mud[3]["1A"]["CRESC"] - 30 / 31) < 1e-3       # desde o voo 2
    assert abs(mud[3]["2A"]["CRESC"] - 90 / 61) < 1e-3       # desde o voo 1 (o 2 não mediu)
    assert "CRESC" not in mud[3]["3A"]
    # rodar de novo não muda nada; trocar a data recalcula
    v2b, v3b = mud[2], mud[3]
    assert taxa_crescimento([(1, "2026-10-01", v1), (2, "2026-10-31", v2b), (3, "2026-12-01", v3b)]) == {}
    mud = taxa_crescimento([(1, "2026-10-01", v1), (2, "2026-11-15", v2b), (3, "2026-12-01", v3b)])
    assert abs(mud[2]["1A"]["CRESC"] - 60 / 45) < 1e-3
