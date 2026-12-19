"""Dados de clima do ensaio: chuva e temperatura diárias pelas coordenadas (Open-Meteo, gratuito e sem chave)
ou colados da estação meteorológica da fazenda. Ficam guardados na ficha do ensaio (ficha["clima"])."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import requests

API = "https://archive-api.open-meteo.com/v1/archive"


class ClimaError(Exception):
    pass


def coord(txt) -> float | None:
    """-19.30 · -19,30 · 21°15'05.53''S · 47 38 19 W"""
    if txt is None:
        return None
    if isinstance(txt, (int, float)):
        return float(txt)
    s = str(txt).strip().upper().replace(",", ".")
    if not s:
        return None
    neg = s.startswith("-") or s.endswith(("S", "W", "O"))
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", s)]
    if not nums:
        return None
    v = nums[0] + (nums[1] / 60 if len(nums) > 1 else 0) + (nums[2] / 3600 if len(nums) > 2 else 0)
    return -v if neg else v


def ponto(t) -> tuple[float, float] | None:
    """(lat, lon) da ficha; senão o centro do croqui georreferenciado."""
    f = t.ficha or {}
    lat, lon = coord(f.get("latitude")), coord(f.get("longitude"))
    if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
        return lat, lon
    cq = t.croqui or {}
    if cq.get("kind") == "lonlat" and cq.get("corners") and len(cq["corners"]) == 4:
        return sum(c[1] for c in cq["corners"]) / 4, sum(c[0] for c in cq["corners"]) / 4
    return None


def _d(s) -> date | None:
    try:
        return datetime.strptime(str(s or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def periodo(t, hoje: date | None = None) -> tuple[date, date]:
    """Da instalação (ou do primeiro voo/avaliação) até a colheita (ou hoje). O arquivo tem uns 5 dias de atraso."""
    hoje = hoje or date.today()
    f = t.ficha or {}
    datas = [_d(v.data_voo) for v in t.voos] + [_d(a.get("data")) for a in (t.campo or [])]
    datas = [d for d in datas if d]
    ini = _d(f.get("data_instalacao")) or (min(datas) - timedelta(days=30) if datas else hoje - timedelta(days=365))
    fim = _d(f.get("data_colheita")) or (max(datas) if datas else hoje)
    fim = min(max(fim, max(datas) if datas else fim), hoje - timedelta(days=6))
    if fim < ini:
        raise ClimaError("O período do ensaio ainda não tem dados de clima (o arquivo atrasa uns 5 dias).")
    return ini, fim


def buscar(t) -> dict:
    p = ponto(t)
    if not p:
        raise ClimaError("Preencha a latitude e a longitude na ficha (ou marque o croqui num ortomosaico georreferenciado).")
    ini, fim = periodo(t)
    params = {"latitude": round(p[0], 4), "longitude": round(p[1], 4), "start_date": ini.isoformat(), "end_date": fim.isoformat(),
              "daily": "precipitation_sum,temperature_2m_max,temperature_2m_min,relative_humidity_2m_mean", "timezone": "America/Sao_Paulo"}
    try:
        r = requests.get(API, params=params, timeout=40)
    except requests.RequestException as e:
        raise ClimaError(f"Sem acesso ao serviço de clima ({type(e).__name__}). Confira a internet do computador.") from e
    try:
        d = r.json()
    except ValueError:
        d = {}
    if r.status_code >= 400 or d.get("error"):
        raise ClimaError(f"O serviço de clima recusou o pedido: {d.get('reason') or r.status_code}.")
    dd = d.get("daily") or {}
    dias = [{"d": x, "chuva": c, "tmax": a, "tmin": b, "ur": u} for x, c, a, b, u in
            zip(dd.get("time", []), dd.get("precipitation_sum", []), dd.get("temperature_2m_max", []),
                dd.get("temperature_2m_min", []), dd.get("relative_humidity_2m_mean", []))]
    if not dias:
        raise ClimaError("O serviço de clima não devolveu dados para este período.")
    return {"fonte": "Open-Meteo (ERA5)", "lat": round(p[0], 4), "lon": round(p[1], 4), "dias": dias}


def _num(s: str) -> float | None:
    s = (s or "").strip().replace(",", ".")
    try:
        return float(s) if s else None
    except ValueError:
        return None


def _data_txt(s: str) -> str | None:
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def colar(txt: str) -> dict:
    """Tabela colada do Excel: data, chuva (mm), temp. máxima, temp. mínima e umidade (%), nessa ordem ou com cabeçalho."""
    linhas = [re.split(r"\t|;", ln) for ln in (txt or "").splitlines() if ln.strip()]
    if not linhas:
        raise ClimaError("Cole as linhas da planilha de clima.")
    ordem = ["d", "chuva", "tmax", "tmin", "ur"]
    if not _data_txt(linhas[0][0]):
        nomes = []
        for h in linhas[0]:
            h = h.strip().lower()
            nomes.append("d" if "data" in h or h == "dia" else "chuva" if ("chuva" in h or "precip" in h or h == "mm") else
                         "tmax" if ("máx" in h or "max" in h) else "tmin" if ("mín" in h or "min" in h) else
                         "ur" if ("umid" in h or h.startswith("ur")) else "")
        if "d" in nomes:
            ordem = nomes
        linhas = linhas[1:]
    dias = []
    for ln in linhas:
        row = dict(zip(ordem, ln))
        d = _data_txt(row.get("d", ""))
        if not d:
            continue
        dias.append({"d": d, **{k: _num(row.get(k, "")) for k in ("chuva", "tmax", "tmin", "ur")}})
    if not dias:
        raise ClimaError("Não encontrei datas na tabela colada (use dd/mm/aaaa na primeira coluna).")
    dias.sort(key=lambda x: x["d"])
    return {"fonte": "Estação da área", "dias": dias}


_TENTADO: dict = {}  # ensaio → (início, fim, hora) da última busca que falhou, para não tentar a cada relatório


def completar(t, hoje: date | None = None) -> dict | None:
    """Clima do período inteiro do ensaio. O Caderno de campo traz só uns 60 dias: o resto (até a última avaliação ou voo)
    vem do Open-Meteo, sem trocar os dias que já existem. Devolve o clima novo, ou None se já cobre o período ou não deu."""
    import time
    cl = (t.ficha or {}).get("clima") or {}
    dias = [x for x in cl.get("dias") or [] if _d(x.get("d"))]
    try:
        ini, fim = periodo(t, hoje)
    except ClimaError:
        return None
    if dias:
        d0, d1 = _d(dias[0]["d"]), _d(dias[-1]["d"])
        if d0 <= ini + timedelta(days=3) and d1 >= fim - timedelta(days=3):
            return None
    chave = (getattr(t, "id", None), ini, fim)
    if chave in _TENTADO and time.time() - _TENTADO[chave] < 3600:
        return None
    try:
        novo = buscar(t)
    except ClimaError:
        _TENTADO[chave] = time.time()
        return None
    ja = {x["d"]: x for x in dias}
    junto = {**{x["d"]: x for x in novo["dias"]}, **ja}
    fonte_ant = cl.get("fonte") or ""
    fonte = novo["fonte"] if not dias else (f"{fonte_ant} + {novo['fonte']}" if fonte_ant and novo["fonte"] not in fonte_ant else fonte_ant or novo["fonte"])
    return {**cl, **{k: v for k, v in novo.items() if k not in ("dias", "fonte")}, "fonte": fonte,
            "dias": [junto[k] for k in sorted(junto)]}


def resumo(cl: dict | None) -> dict | None:
    dias = (cl or {}).get("dias") or []
    if not dias:
        return None
    ch = [x["chuva"] for x in dias if isinstance(x.get("chuva"), (int, float))]
    tx = [x["tmax"] for x in dias if isinstance(x.get("tmax"), (int, float))]
    tn = [x["tmin"] for x in dias if isinstance(x.get("tmin"), (int, float))]
    return {"inicio": dias[0]["d"], "fim": dias[-1]["d"], "chuva_total": sum(ch) if ch else None,
            "dias_chuva": sum(1 for c in ch if c >= 1), "tmax_media": sum(tx) / len(tx) if tx else None,
            "tmin_media": sum(tn) / len(tn) if tn else None, "tmed": (sum(tx) / len(tx) + sum(tn) / len(tn)) / 2 if tx and tn else None}


def mensal(cl: dict | None) -> list[dict]:
    """Chuva somada e temperaturas médias por mês (para o gráfico)."""
    meses: dict[str, dict] = {}
    for x in (cl or {}).get("dias") or []:
        m = meses.setdefault(x["d"][:7], {"m": x["d"][:7], "chuva": 0.0, "tmax": [], "tmin": [], "ur": []})
        if isinstance(x.get("chuva"), (int, float)):
            m["chuva"] += x["chuva"]
        for k in ("tmax", "tmin", "ur"):
            if isinstance(x.get(k), (int, float)):
                m[k].append(x[k])
    out = []
    for m in meses.values():
        out.append({"m": m["m"], "chuva": m["chuva"], **{k: (sum(m[k]) / len(m[k]) if m[k] else None) for k in ("tmax", "tmin", "ur")}})
    return sorted(out, key=lambda x: x["m"])


TB_PADRAO = 12.0   # temperatura base da cana (°C); ajustável na ficha (tbase)
T_SUP = 35.0       # acima disso a cana não acelera: a máxima é limitada aqui


def tbase(ficha: dict | None) -> float:
    try:
        v = float(str((ficha or {}).get("tbase") or "").replace(",", "."))
        return v if 0 <= v <= 30 else TB_PADRAO
    except ValueError:
        return TB_PADRAO


def graus_dia(cl: dict | None, ini, fim, tb: float = TB_PADRAO, tsup: float = T_SUP) -> float | None:
    """Graus-dia acumulados de `ini` (exclusive) a `fim` (inclusive): soma de max(0, (Tmáx + Tmín)/2 − Tb), com a
    máxima limitada a `tsup`. Devolve None se faltar mais de 10% dos dias no período."""
    a, b = _d(ini), _d(fim)
    if not a or not b or b < a:
        return None if not a or not b else 0.0
    dias = {x.get("d"): x for x in (cl or {}).get("dias") or []}
    tot, falta, n = 0.0, 0, (b - a).days
    if n == 0:
        return 0.0
    for i in range(1, n + 1):
        x = dias.get((a + timedelta(days=i)).isoformat())
        tx, tn = (x or {}).get("tmax"), (x or {}).get("tmin")
        if not isinstance(tx, (int, float)) or not isinstance(tn, (int, float)):
            falta += 1
            continue
        tot += max(0.0, (min(tx, tsup) + tn) / 2 - tb)
    if falta > 0.1 * n:
        return None
    return tot * n / (n - falta) if falta else tot


def graus_dia_ensaio(t) -> dict | None:
    """{tb, inicio, voos: {id: GD}, campo: {id: GD}} a partir da instalação (ou do 1º dia com clima)."""
    f = t.ficha or {}
    cl = f.get("clima")
    if not cl or not cl.get("dias"):
        return None
    ini = f.get("data_instalacao") or min(x["d"] for x in cl["dias"] if x.get("d"))
    tb = tbase(f)
    voos = {str(v.id): graus_dia(cl, ini, v.data_voo, tb) for v in t.voos if v.data_voo}
    campo = {str(a.get("id")): graus_dia(cl, ini, a.get("data"), tb) for a in (t.campo or []) if a.get("data")}
    voos = {k: round(x) for k, x in voos.items() if x is not None}
    campo = {k: round(x) for k, x in campo.items() if x is not None}
    if not voos and not campo:
        return None
    return {"tb": tb, "inicio": ini, "voos": voos, "campo": campo}
