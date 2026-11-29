"""Mato (plantas daninhas, ex.: grama-seda) na parcela de cana, só com a imagem RGB.

Inspirado em Di Girolamo-Neto et al. (2019), que separaram grama-seda (Cynodon dactylon) da cana em imagens RGB
de drone usando cor e textura (92,5% de acerto). Aqui não há amostras rotuladas à mão, então o próprio ensaio
fornece os exemplos:

1. As linhas de plantio são achadas pelo perfil de vegetação (o mesmo usado nas falhas).
2. O centro de cada linha é quase só cana: dali sai o "retrato" da cana naquela parcela, em cor e textura
   (verde e vermelho normalizados, brilho, ExG e variação do verde na vizinhança de ~10 cm, só entre pixels de planta).
   O retrato usa média e covariância robustas (MCD), então um pouco de mato na linha não o estraga.
3. Planta que foge muito desse retrato (distância de Mahalanobis acima do quantil de 99,9%) e forma mancha de
   pelo menos ~6 x 6 cm é mato, esteja na entrelinha ou numa falha da linha.
4. Mancha de planta isolada no meio da entrelinha, que não encosta na faixa da linha, também é mato
   (a cana nasce na linha e, enquanto o dossel não fecha, as folhas saem ligadas a ela).

O mato sai da cobertura (CC) e das falhas: falha com grama-seda continua sendo falha.
"""
from __future__ import annotations

import numpy as np

MIN_AMOSTRAS = 300      # pixels de cana no centro da linha para montar o retrato da cana
CONTRASTE_LINHA = 1.5  # planta na linha / planta no meio da entrelinha, mínimo para confiar nas linhas
LIMITE_Q = 0.999        # quantil da distância de Mahalanobis (qui-quadrado) acima do qual não é cana
MANCHA_MIN_M2 = 0.004   # manchas menores que isso (≈ 6 x 6 cm) são ruído


def distancia_linhas(veg: np.ndarray, inside: np.ndarray, u: np.ndarray, v: np.ndarray, width_m: float, length_m: float,
                     espac_m: float) -> np.ndarray | None:
    """Distância (m) de cada pixel da janela até o centro da linha de plantio mais próxima."""
    if inside.sum() < 50 or width_m <= 0 or length_m <= 0:
        return None
    vg = veg[inside].astype("float32")
    best = None
    for full, A in ((u, width_m), (v, length_m)):
        a_m = full[inside] * A
        nb = max(4, int(A / 0.05))
        b = np.clip((a_m / A * nb).astype(int), 0, nb - 1)
        tot = np.bincount(b, minlength=nb)
        hit = np.bincount(b, weights=vg, minlength=nb)
        prof = np.where(tot > 0, hit / np.maximum(tot, 1), 0)
        if best is None or prof.var() > best[0]:
            best = (float(prof.var()), full, A, prof)
    _, full, A, prof = best
    nrows = int(round(A / espac_m))
    if nrows < 1:
        return None
    bw = A / prof.size
    fases = np.arange(0, espac_m, 0.05)
    score = []
    for ph in fases:
        pos = ph + espac_m * np.arange(nrows + 1)
        pos = pos[pos < A]
        score.append(prof[np.clip((pos / bw).astype(int), 0, prof.size - 1)].sum())
    ph = float(fases[int(np.argmax(score))])
    a = full * A
    d = np.abs(((a - ph) + espac_m / 2) % espac_m - espac_m / 2)
    # só vale com linhas visíveis: a faixa da linha precisa ter bem mais planta que o meio da entrelinha
    # (dossel fechado ou plantio sem linhas: não dá para saber o que é mato pela posição)
    di = d[inside]
    na_linha = vg[di <= 0.15 * espac_m].mean() if np.any(di <= 0.15 * espac_m) else 0.0
    no_meio = vg[di >= 0.35 * espac_m].mean() if np.any(di >= 0.35 * espac_m) else 0.0
    if na_linha < 0.3 or na_linha < CONTRASTE_LINHA * no_meio:
        return None
    return d


def _features(R, G, B, veg: np.ndarray, win: int) -> np.ndarray:
    """Cor do pixel e textura da vizinhança calculada só entre pixels de planta (o solo ao lado não conta)."""
    from scipy.ndimage import uniform_filter
    s = R + G + B
    with np.errstate(divide="ignore", invalid="ignore"):
        g = np.nan_to_num(G / s)
        r = np.nan_to_num(R / s)
        exg = 3 * g - 1  # = 2g − r − b
        w = uniform_filter(veg.astype("float32"), win)
        m = np.nan_to_num(uniform_filter(G * veg, win) / w)
        m2 = np.nan_to_num(uniform_filter(G * G * veg, win) / w)
        mexg = np.nan_to_num(uniform_filter(exg * veg, win) / w)
    sd = np.sqrt(np.clip(m2 - m * m, 0, None))
    return np.stack([g, r, s / 765.0, sd / 64.0, mexg], axis=-1)


def detectar(R, G, B, veg: np.ndarray, inside: np.ndarray, dist: np.ndarray | None, espac_m: float, gsd_m: float) -> tuple[np.ndarray, dict]:
    """Máscara de mato (mesma forma da janela) e um resumo de como foi detectado."""
    from scipy.ndimage import binary_opening, label
    from scipy.stats import chi2
    vazio = np.zeros(veg.shape, bool)
    info = {"metodo": "nenhum"}
    if dist is None or B is None or not gsd_m:
        return vazio, info
    vin = veg & inside
    if vin.sum() < 50:
        return vazio, info
    meia = max(0.20, 0.22 * espac_m)  # meia largura da faixa da linha
    linha = dist <= meia
    area_min = max(1, int(MANCHA_MIN_M2 / (gsd_m * gsd_m)))
    lab, n = label(vin, structure=np.ones((3, 3), bool))
    toca = np.zeros(n + 1, bool)
    toca[np.unique(lab[vin & linha])] = True
    area = np.bincount(lab.ravel(), minlength=n + 1)
    isolada = ~toca & (area * gsd_m * gsd_m >= 0.02)
    isolada[0] = False
    mato = isolada[lab]
    info = {"metodo": "entrelinha"}
    # retrato da cana: centro da linha
    centro = vin & (dist <= meia * 0.5)
    if int(centro.sum()) >= MIN_AMOSTRAS:
        try:
            from sklearn.covariance import MinCovDet
            win = int(np.clip(round(0.10 / gsd_m), 3, 15)) | 1
            F = _features(R, G, B, vin, win)
            rng = np.random.default_rng(0)
            idx = np.flatnonzero(centro.ravel())
            idx = rng.choice(idx, min(idx.size, 3000), replace=False)
            mcd = MinCovDet(random_state=0, support_fraction=0.75).fit(F.reshape(-1, F.shape[-1])[idx])
            # piso na variância: imagem muito lisa (ou sintética) não pode deixar a covariância singular
            S = mcd.covariance_ + np.eye(F.shape[-1]) * 1e-4
            Si = np.linalg.inv(S)
            D = F[vin] - mcd.location_
            d2 = np.zeros(veg.shape)
            d2[vin] = np.einsum("ij,jk,ik->i", D, Si, D)
            fora = vin & (d2 > chi2.ppf(LIMITE_Q, F.shape[-1]))
            fora = binary_opening(fora, structure=np.ones((3, 3), bool))
            lf, nf = label(fora, structure=np.ones((3, 3), bool))
            if nf:
                ok = np.bincount(lf.ravel(), minlength=nf + 1) >= area_min
                ok[0] = False
                mato = mato | ok[lf]
            info["metodo"] = "cor_textura"
        except Exception:  # noqa: BLE001 — sem o retrato da cana, fica a regra da entrelinha
            pass
    return mato & inside, info
