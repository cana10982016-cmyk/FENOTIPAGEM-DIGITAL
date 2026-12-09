"""Lista de ensaios traz a região de cada um (para reconhecer o ensaio pelo GPS das fotos do drone)."""
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fenotipagem-reg-"))
os.environ.setdefault("ADMIN_EMAIL", "admin@teste.com")
os.environ.setdefault("ADMIN_PASSWORD", "senha-teste")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def test_regiao_na_lista():
    from app import main as M

    with TestClient(app) as c:
        tok = c.post("/api/auth/login", json={"email": os.environ["ADMIN_EMAIL"], "senha": os.environ["ADMIN_PASSWORD"]}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        area = [[-19.766, -48.586], [-19.766, -48.584], [-19.765, -48.584]]
        a = c.post("/api/ensaios", json={"nome": "Com plano", "ajustes": {"plano_voo": {"area": area}}}).json()["id"]
        b = c.post("/api/ensaios", json={"nome": "Com voo"}).json()["id"]
        v = c.post("/api/ensaios", json={"nome": "Vazio"}).json()["id"]
        with M.SessionLocal() as s:
            s.add(M.Flight(ensaio_id=b, rotulo="x", data_voo="2026-08-29", status="pronto", limites=[-48.6, -19.8, -48.59, -19.79]))
            s.commit()
        lista = {t["id"]: t for t in c.get("/api/ensaios").json()}
        assert lista[a]["regiao"] == [-48.586, -19.766, -48.584, -19.765]
        assert lista[b]["regiao"] == [-48.6, -19.8, -48.59, -19.79]
        assert lista[v]["regiao"] is None
