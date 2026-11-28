"""Clima do ensaio: coordenadas, busca no Open-Meteo (simulada), tabela colada e o gráfico no relatório."""
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-clima-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from fastapi.testclient import TestClient  # noqa: E402

from app import clima  # noqa: E402
from app.main import app  # noqa: E402


def test_coordenadas():
    assert abs(clima.coord("21°15'05.53''S") + 21.25154) < 1e-4
    assert abs(clima.coord("47 38 19.46 W") + 47.63874) < 1e-4
    assert clima.coord("-19,30") == -19.3 and clima.coord("") is None


def test_colar_com_cabecalho():
    cl = clima.colar("Data\tChuva (mm)\tT máx\tT mín\n02/01/2026\t12,5\t31\t19\n01/01/2026\t0\t32,4\t20,1\nlixo\t1\t2\t3")
    assert [d["d"] for d in cl["dias"]] == ["2026-01-01", "2026-01-02"] and cl["dias"][1]["chuva"] == 12.5
    r = clima.resumo(cl)
    assert r["chuva_total"] == 12.5 and r["dias_chuva"] == 1


def test_buscar_e_relatorio(monkeypatch):
    pedidos = []

    class R:
        status_code = 200

        def __init__(self, params):
            self.params = params

        def json(self):
            return {"daily": {"time": ["2026-03-01", "2026-03-02", "2026-04-01"], "precipitation_sum": [10.0, 0.0, 30.0],
                              "temperature_2m_max": [30.0, 31.0, 29.0], "temperature_2m_min": [18.0, 19.0, 17.0],
                              "relative_humidity_2m_mean": [70, 65, 80]}}

    def fake_get(url, params=None, timeout=None):
        pedidos.append(params)
        return R(params)

    monkeypatch.setattr(clima.requests, "get", fake_get)
    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        tid = c.post("/api/ensaios", json={"nome": "Clima"}).json()["id"]
        r = c.post(f"/api/ensaios/{tid}/clima", json={"modo": "buscar"})
        assert r.status_code == 400 and "latitude" in r.json()["detail"]
        c.put(f"/api/ensaios/{tid}", json={"ficha": {"latitude": "19°18'S", "longitude": "-48,4", "data_instalacao": "2026-03-01",
                                                     "data_colheita": "2026-04-01", "koppen": "Aw"}})
        r = c.post(f"/api/ensaios/{tid}/clima", json={"modo": "buscar"})
        assert r.status_code == 200, r.text
        f = r.json()["ficha"]
        assert f["koppen"] == "Aw" and len(f["clima"]["dias"]) == 3
        assert pedidos[-1]["latitude"] == -19.3 and pedidos[-1]["start_date"] == "2026-03-01"
        h = c.get(f"/api/ensaios/{tid}/relatorio.html").text
        assert "Dados climáticos" in h and "Chuva no período (mm)" in h and "Aw" in h
        r = c.delete(f"/api/ensaios/{tid}/clima")
        assert "clima" not in r.json()["ficha"] and r.json()["ficha"]["koppen"] == "Aw"
        r = c.post(f"/api/ensaios/{tid}/clima", json={"modo": "colar", "texto": "01/03/2026;5;30;20"})
        assert r.json()["ficha"]["clima"]["fonte"] == "Estação da área"
