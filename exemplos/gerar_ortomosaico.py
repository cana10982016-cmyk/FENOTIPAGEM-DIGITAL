"""Gera um ortomosaico RGB e um modelo de altura (DSM) de exemplo para testar o sistema.

Simula um ensaio de cana em DBC: 6 tratamentos x 4 blocos (24 parcelas), linhas de plantio
a 1,5 m, solo exposto, cobertura, falhas na linha e altura diferentes por tratamento.
Também grava o croqui em texto.

Com --doenca, risca estrias avermelhadas nas folhas (simula estria vermelha), com severidade diferente
por tratamento (a testemunha é a mais doente), e grava a severidade real no gabarito.

Com --mato, espalha reboleiras de grama-seda (verde mais claro e textura mais fina) na entrelinha e dentro de
algumas falhas da linha, com infestação diferente por tratamento, e grava a área real de mato no gabarito.

Uso:  python gerar_ortomosaico.py  [pasta de saída]  [--doenca] [--mato]
"""
import json
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

GSD = 0.03                      # 3 cm por pixel
PLOT_W, PLOT_H = 6.0, 10.0      # parcela de 6 m x 10 m (4 linhas de cana a 1,5 m)
ESPAC = 1.5
COLS, ROWS = 6, 4               # 6 parcelas por bloco, 4 blocos (A-D)
GAP, BORDER = 1.0, 4.0          # carreador entre parcelas e borda da imagem (m)
X0, Y0 = 285000.0, 7480000.0    # UTM 23S (SIRGAS 2000), interior de SP
COVER = {1: 0.45, 2: 0.52, 3: 0.60, 4: 0.68, 5: 0.56, 6: 0.74}   # cobertura média
FALHA = {1: 14.0, 2: 10.0, 3: 6.0, 4: 8.0, 5: 4.0, 6: 3.0}       # % de falhas na linha
ALTURA = {1: 1.10, 2: 1.25, 3: 1.45, 4: 1.60, 5: 1.35, 6: 1.80}  # altura das plantas (m)
SOLO_Z = 612.0                  # altitude do solo (m)
MATO = {1: 12.0, 2: 8.0, 3: 5.0, 4: 3.0, 5: 6.0, 6: 1.5}         # % da área da parcela com grama-seda (opção --mato)
SEVER = {1: 18.0, 2: 12.0, 3: 6.0, 4: 9.0, 5: 3.0, 6: 1.5}     # % da área de folha com estria (opção --doenca)


def gerar(out_dir: Path, seed: int = 42, doenca: bool = False, mato: bool = False) -> dict:
    rng = np.random.default_rng(seed)
    rdo = np.random.default_rng(seed + 1)  # sorteios da doença à parte: não mudam o resto do exemplo
    rma = np.random.default_rng(seed + 2)  # sorteios do mato à parte
    layout = []
    for letra in "ABCD":
        trts = rng.permutation(6) + 1
        layout.append([f"{t}{letra}" for t in trts])

    px = lambda m: int(round(m / GSD))  # noqa: E731
    W = px(2 * BORDER + COLS * PLOT_W + (COLS - 1) * GAP)
    H = px(2 * BORDER + ROWS * PLOT_H + (ROWS - 1) * GAP)

    noise = rng.normal(0, 1, (H, W)).astype("float32")
    img = np.empty((3, H, W), dtype="float32")
    img[0], img[1], img[2] = 150 + 12 * noise, 105 + 10 * noise, 75 + 8 * noise
    yy, xx = np.mgrid[0:H, 0:W]
    # solo com leve declive
    dsm = (SOLO_Z + 0.004 * xx * GSD + 0.002 * yy * GSD + rng.normal(0, 0.02, (H, W))).astype("float32")
    verdade = {}
    for r in range(ROWS):
        for c in range(COLS):
            code = layout[r][c]
            trt = int(code[:-1])
            x0, y0 = px(BORDER + c * (PLOT_W + GAP)), px(BORDER + r * (PLOT_H + GAP))
            x1, y1 = x0 + px(PLOT_W), y0 + px(PLOT_H)
            cover = float(np.clip(COVER[trt] + rng.normal(0, 0.04), 0.2, 0.95))
            sub_x = (xx[y0:y1, x0:x1] - x0) * GSD
            sub_y = (yy[y0:y1, x0:x1] - y0) * GSD
            dist = np.abs((sub_x % ESPAC) - ESPAC / 2)  # linhas no centro de cada faixa de 1,5 m
            planta = dist < 0.75 * cover * (1 + 0.25 * rng.normal(0, 1, dist.shape))
            # falhas: trechos de 0,6 a 1,5 m sem planta em cada linha
            linha_id = np.floor(sub_x / ESPAC).astype(int)
            alvo = FALHA[trt] / 100 * PLOT_H
            for k in range(int(PLOT_W / ESPAC)):
                feito = 0.0
                while feito < alvo:
                    comp = float(rng.uniform(0.6, 1.5))
                    ini = float(rng.uniform(0, PLOT_H - comp))
                    planta[(linha_id == k) & (sub_y >= ini) & (sub_y < ini + comp)] = False
                    feito += comp
            g = rng.normal(0, 1, dist.shape)
            for b, (base, amp) in enumerate(((55, 10), (125, 18), (45, 8))):
                band = img[b, y0:y1, x0:x1]
                band[planta] = base + amp * g[planta]
            if mato:
                # reboleiras de grama-seda: círculos de 15 a 45 cm, na entrelinha (2/3) e sobre a linha, onde não há cana
                alvo_m = float(np.clip(MATO[trt] * (1 + 0.15 * rma.normal()), 0, 40)) / 100 * planta.size
                gm = np.zeros(planta.shape, bool)
                hh, ww = planta.shape
                while gm.sum() < alvo_m:
                    rad = rma.uniform(0.15, 0.45) / GSD
                    if rma.random() < 2 / 3:
                        cx = (rma.integers(0, int(PLOT_W / ESPAC)) * ESPAC + rma.uniform(-0.2, 0.2)) / GSD  # meio da entrelinha
                    else:
                        cx = (rma.integers(0, int(PLOT_W / ESPAC)) * ESPAC + ESPAC / 2 + rma.uniform(-0.1, 0.1)) / GSD  # na linha
                    cy = rma.uniform(0, hh)
                    y_a, y_b = int(max(0, cy - rad)), int(min(hh, cy + rad + 1))
                    x_a, x_b = int(max(0, cx - rad)), int(min(ww, cx + rad + 1))
                    if y_b <= y_a or x_b <= x_a:
                        continue
                    yy2, xx2 = np.mgrid[y_a:y_b, x_a:x_b]
                    gm[y_a:y_b, x_a:x_b] |= (yy2 - cy) ** 2 + (xx2 - cx) ** 2 <= rad * rad
                gm &= ~planta
                n_m = int(gm.sum())
                for b, (base, amp) in enumerate(((112, 4), (150, 5), (72, 4))):
                    img[b, y0:y1, x0:x1][gm] = base + amp * rma.normal(0, 1, n_m)
                mato_real = n_m / planta.size * 100
            if doenca:
                # estrias de 1 a 2 pixels de largura e 15 a 40 cm de comprimento, ao longo da folha (sentido da linha)
                alvo_sev = float(np.clip(SEVER[trt] * (1 + 0.15 * rdo.normal()), 0, 60)) / 100
                hh, ww = planta.shape
                seg = 8
                grosso = rdo.random((hh // seg + 2, ww))
                campo = np.repeat(grosso, seg, axis=0)[:hh]
                campo = np.minimum(campo, np.roll(campo, 1, axis=1))
                lim = np.quantile(campo[planta], alvo_sev) if planta.any() and alvo_sev > 0 else -1
                estria = planta & (campo <= lim)
                n = int(estria.sum())
                for b, (base, amp) in enumerate(((128, 14), (72, 10), (48, 8))):
                    img[b, y0:y1, x0:x1][estria] = base + amp * rdo.normal(0, 1, n)
                sev_real = n / max(1, int(planta.sum())) * 100
            alt = ALTURA[trt] + rng.normal(0, 0.05)
            zs = dsm[y0:y1, x0:x1]
            zs[planta] += (alt * (0.85 + 0.15 * rng.random(planta.sum()))).astype("float32")
            # falha real: trechos de 0,5 m ou mais sem planta no centro de cada linha
            vazio_m = 0.0
            for k in range(int(PLOT_W / ESPAC)):
                col = int(round((ESPAC / 2 + k * ESPAC) / GSD))
                vazio = ~planta[:, max(0, col - 3):col + 3].any(axis=1)
                run = 0
                for e in list(vazio) + [False]:
                    if e:
                        run += 1
                    else:
                        if run * GSD >= 0.5:
                            vazio_m += run * GSD
                        run = 0
            falha_real = vazio_m / (PLOT_H * int(PLOT_W / ESPAC)) * 100
            verdade[code] = {"tratamento": trt, "falha_pct": round(falha_real, 1), "altura_m": round(alt, 2)}
            if doenca:
                verdade[code]["severidade_pct"] = round(sev_real, 2)
            if mato:
                verdade[code]["mato_pct"] = round(mato_real, 2)
                verdade[code]["cc_cana_pct"] = round(float(planta.mean()) * 100, 2)

    img = np.clip(img, 0, 255).astype("uint8")
    out_dir.mkdir(parents=True, exist_ok=True)
    tif = out_dir / "ortomosaico_exemplo_cana.tif"
    prof = dict(driver="GTiff", width=W, height=H, crs="EPSG:31983", transform=from_origin(X0, Y0, GSD, GSD), compress="deflate")
    with rasterio.open(tif, "w", count=3, dtype="uint8", photometric="RGB", **prof) as dst:
        dst.write(img)
    with rasterio.open(out_dir / "dsm_exemplo_cana.tif", "w", count=1, dtype="float32", nodata=-9999, **prof) as dst:
        dst.write(dsm, 1)
    (out_dir / "croqui_exemplo.txt").write_text(
        "Croqui do ortomosaico de exemplo (6 tratamentos x 4 blocos, DBC).\n"
        "Linhas = blocos A a D, de cima para baixo. Cole no sistema em Croqui > Colar do Excel:\n\n"
        + "\n".join("\t".join(l) for l in layout) + "\n\n"
        "Linhas: 4   Colunas: 6   Tratamento 1 = controle.   Espaçamento das linhas de cana: 1,5 m.\n"
        "Para a altura, envie o dsm_exemplo_cana.tif no mesmo voo (botão Altura / DSM).\n", encoding="utf-8")
    corners = [(X0 + BORDER, Y0 - BORDER), (X0 + W * GSD - BORDER, Y0 - BORDER),
               (X0 + W * GSD - BORDER, Y0 - H * GSD + BORDER), (X0 + BORDER, Y0 - H * GSD + BORDER)]
    info = {"layout": layout, "cantos_utm": corners, "crs": "EPSG:31983", "verdade": verdade}
    (out_dir / "gabarito_exemplo.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return info


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = Path(args[0]) if args else Path.cwd()
    gerar(out, doenca="--doenca" in sys.argv, mato="--mato" in sys.argv)
    print("Gerado em", out)
