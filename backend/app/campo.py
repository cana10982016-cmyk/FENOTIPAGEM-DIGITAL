"""Avaliações de campo (produção e qualidade) digitadas ou coladas por parcela."""
from __future__ import annotations

import re

# chave: (nome, unidade, casas decimais)
VARS = {
    "TCH": ("Toneladas de cana por hectare", "t/ha", 1),
    "ATR": ("Açúcar total recuperável", "kg/t", 1),
    "TAH": ("Toneladas de açúcar por hectare", "t/ha", 2),
    # TCH estimado pela biometria (Landell & Silva, 1995): D² × C × H × 0,007854 / E (D e H em cm)
    "TCH_EST": ("TCH estimado (biometria)", "t/ha", 1),
    "POL": ("Pol da cana", "%", 2),
    "BRIX": ("Brix", "%", 2),
    "FIBRA": ("Fibra", "%", 2),
    "AR": ("Açúcares redutores", "%", 2),
    "PUREZA": ("Pureza", "%", 1),
    "BAGACO": ("Bagaço", "t/ha", 1),
    "PALHA": ("Palha", "t/ha", 1),
    "ENERGIA": ("Energia (cogeração)", "MWh/ha", 1),
    "COMPR": ("Comprimento do colmo", "cm", 1),
    "DIAM": ("Diâmetro do colmo", "cm", 2),
    "PERF": ("Número de perfilhos", "nº", 1),
    "COLMOS": ("Colmos por metro", "colmos/m", 1),
    "ALT_CAMPO": ("Altura medida no campo", "cm", 1),
    # doenças (estria vermelha, ferrugem, mancha parda...): a doença e a escala ficam na avaliação
    "SEV": ("Severidade de doença", "%", 1),
    # severidade avaliada em cada folha, contada a partir do topo (+1 é a primeira com aurícula visível)
    "SEV_F1": ("Severidade na folha +1", "%", 1),
    "SEV_F2": ("Severidade na folha +2", "%", 1),
    "SEV_F3": ("Severidade na folha +3", "%", 1),
    "SEV_G": ("Severidade geral (folha +3)", "%", 1),
    "NOTA": ("Nota de severidade", "nota", 1),
    "INC": ("Incidência de doença", "%", 1),
}
FOLHAS = {1: "SEV_F1", 2: "SEV_F2", 3: "SEV_F3"}
DOENCA = ("SEV", "SEV_F1", "SEV_F2", "SEV_F3", "SEV_G", "NOTA", "INC")  # quanto menor, melhor
DERIVADAS = {"TAH": ("TCH", "ATR"), "TCH_EST": ("COLMOS", "ALT_CAMPO", "DIAM")}
ESPAC_PADRAO = 1.5  # m entre linhas, quando a ficha não diz


def espacamento(ficha: dict | None) -> float:
    """Espaçamento entre linhas da ficha do ensaio (m); aceita '1,5', '1.5 m' ou '0,9 x 1,5' (combinado: usa a média)."""
    txt = str((ficha or {}).get("espacamento") or "").replace(",", ".")
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", txt)]
    nums = [x for x in nums if 0.3 <= x <= 3]
    return sum(nums) / len(nums) if nums else ESPAC_PADRAO


def tch_estimado(colmos: float, altura_cm: float, diam_cm: float, espac_m: float) -> float:
    """Landell & Silva (1995): TCH = D² × C × H × 0,007854 / E, com D e H em cm, C em colmos/m e E em m.
    É o volume dos colmos (cilindro, densidade ~1) por metro de linha levado para o hectare."""
    return diam_cm ** 2 * colmos * altura_cm * 0.007854 / espac_m


def valores(aval: dict, ficha: dict | None = None) -> dict:
    """{parcela: {var: valor}} da avaliação, com TAH = TCH × ATR / 1000 e o TCH estimado pela biometria quando não foram digitados."""
    esp = espacamento(ficha)
    out = {}
    for pid, vs in (aval.get("valores") or {}).items():
        row = {}
        for k, v in (vs or {}).items():
            try:
                if v is not None and str(v).strip() != "":
                    row[k] = float(str(v).replace(",", "."))
            except ValueError:
                pass
        if "TAH" not in row and "TCH" in row and "ATR" in row:
            row["TAH"] = row["TCH"] * row["ATR"] / 1000
        if "TCH_EST" not in row and all(k in row for k in ("COLMOS", "ALT_CAMPO", "DIAM")):
            row["TCH_EST"] = tch_estimado(row["COLMOS"], row["ALT_CAMPO"], row["DIAM"], esp)
        out[pid] = row
    return out


def variaveis(aval: dict) -> list[str]:
    vs = list(aval.get("vars") or [])
    if "TCH" in vs and "ATR" in vs and "TAH" not in vs:
        vs.append("TAH")
    if all(k in vs for k in ("COLMOS", "ALT_CAMPO", "DIAM")) and "TCH_EST" not in vs:
        vs.append("TCH_EST")
    return vs
