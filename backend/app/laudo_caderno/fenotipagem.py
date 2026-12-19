"""
Seção de Fenotipagem Digital (índices RGB de drone) para o Relatório InovaAgro.

Entra no gerar_relatorio.py pelos textos: textos['fenotipagem'] = {...} (o app Fenotipagem Digital monta esse
dicionário). As médias, letras e CV já vêm calculados pelo app, com o mesmo teste de médias do relatório.

Formato:
{
  "teste": "Scott-Knott", "nivel": "10",
  "indices": [{"k": "CC", "nome": "Cobertura vegetal", "sigla": "CC", "unid": "%", "casas": 1,
               "formula": "...", "ref": "WOEBBECKE..."}],
  "principal": "CC",
  "datas": [{"rotulo": "12/03/2026", "trats": {"1": {"CC": {"m": 45.2, "l": "a"}}},
             "stats": {"CC": {"cv": 5.2, "media": 40.1, "p": 0.01}}}],
  "mapas": [{"rotulo": "12/03/2026", "png": "<base64>"}],
  "metodo": {"grade": "3 × 2", "bordadura": 8, "limiar": "...", "gsd_cm": 2.1, "n_parcelas": 36}
}
"""
import base64
import io

FORMULAS_PADRAO = {
    'CC': 'porcentagem de pixels classificados como vegetação (ExG acima do limiar)',
    'ExG': 'ExG = 2g − r − b, com r, g e b normalizados pela soma das bandas',
    'ExGR': 'ExGR = ExG − (1,4r − g)',
    'VARI': 'VARI = (G − R) / (G + R − B)',
    'GLI': 'GLI = (2G − R − B) / (2G + R + B)',
    'NGRDI': 'NGRDI = (G − R) / (G + R)',
    'MGRVI': 'MGRVI = (G² − R²) / (G² + R²)',
    'RGBVI': 'RGBVI = (G² − B·R) / (G² + B·R)',
    'ExGveg': 'ExG médio apenas dos pixels de vegetação',
}
REFS = {
    'ExG': 'WOEBBECKE, D. M. et al. Color indices for weed identification under various soil, residue, and lighting '
           'conditions. Transactions of the ASAE, v. 38, n. 1, p. 259-269, 1995.',
    'ExGR': 'MEYER, G. E.; NETO, J. C. Verification of color vegetation indices for automated crop imaging '
            'applications. Computers and Electronics in Agriculture, v. 63, n. 2, p. 282-293, 2008.',
    'VARI': 'GITELSON, A. A. et al. Novel algorithms for remote estimation of vegetation fraction. Remote Sensing of '
            'Environment, v. 80, n. 1, p. 76-87, 2002.',
    'GLI': 'LOUHAICHI, M.; BORMAN, M. M.; JOHNSON, D. E. Spatially located platform and aerial photography for '
           'documentation of grazing impacts on wheat. Geocarto International, v. 16, n. 1, p. 65-70, 2001.',
    'NGRDI': 'TUCKER, C. J. Red and photographic infrared linear combinations for monitoring vegetation. Remote '
             'Sensing of Environment, v. 8, n. 2, p. 127-150, 1979.',
    'MGRVI': 'BENDIG, J. et al. Combining UAV-based plant height from crop surface models, visible, and near infrared '
             'vegetation indices for biomass monitoring in barley. International Journal of Applied Earth Observation '
             'and Geoinformation, v. 39, p. 79-87, 2015.',
}
REFS['RGBVI'] = REFS['MGRVI']
REFS['CC'] = REFS['ExG']
REFS['ExGveg'] = REFS['ExG']
OTSU = ('OTSU, N. A threshold selection method from gray-level histograms. IEEE Transactions on Systems, Man, and '
        'Cybernetics, v. 9, n. 1, p. 62-66, 1979.')

TITULO_SECAO = 'Fenotipagem digital por imagens de drone'


def _fmt(v, casas):
    if v is None:
        return '-'
    return f'{v:,.{casas}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _lista(itens, conj='e'):
    itens = [i for i in itens if i]
    if len(itens) <= 1:
        return ''.join(itens)
    return ', '.join(itens[:-1]) + f' {conj} ' + itens[-1]


def _idx(fen):
    return {i['k']: i for i in fen.get('indices', [])}


def _sig(fen, st):
    try:
        return st.get('p') is not None and st['p'] < float(str(fen.get('nivel', '5')).replace(',', '.')) / 100
    except ValueError:
        return False


def metodologia(fen, E=None):
    """Parágrafos para 'Metodologia de avaliação'."""
    m = fen.get('metodo', {})
    idx = fen.get('indices', [])
    datas = [d['rotulo'] for d in fen.get('datas', [])]
    n = len(datas)
    gsd = m.get('gsd_cm')
    p1 = (f'Complementarmente, foi realizada a fenotipagem digital do ensaio por meio de imagens aéreas RGB obtidas com '
          f'aeronave remotamente pilotada (drone) em {n} {"data" if n == 1 else "datas"} ({_lista(datas)}). As imagens '
          f'foram processadas em ortomosaico{f" com resolução espacial de {_fmt(gsd, 1)} cm por pixel" if gsd else ""}, '
          f'sobre o qual foi sobreposto o croqui do experimento, delimitando cada parcela')
    if m.get('bordadura'):
        p1 += f' com descarte de {_fmt(m["bordadura"], 0)}% de bordadura'
    p1 += '.'
    p2 = ('Em cada parcela foram calculados os seguintes índices de vegetação a partir das bandas do visível: ' +
          '; '.join(f'{i["nome"]} ({i.get("formula") or FORMULAS_PADRAO.get(i["k"], "")})' for i in idx) + '. ')
    if any(i['k'] in ('CC', 'ExGveg') for i in idx):
        p2 += ('A separação entre vegetação e solo exposto foi feita pelo índice ExG, com limiar ' +
               (m.get('limiar') or 'definido automaticamente pelo método de Otsu (1979)') + '. ')
    p2 += ('Os valores médios de cada parcela foram submetidos à mesma análise estatística das demais variáveis '
           'do ensaio.')
    return [p1, p2]


def referencias(fen):
    refs = []
    for i in fen.get('indices', []):
        r = i.get('ref') or REFS.get(i['k'])
        if r and r not in refs:
            refs.append(r)
    m = fen.get('metodo', {})
    if any(i['k'] in ('CC', 'ExGveg') for i in fen.get('indices', [])) and 'otsu' in (m.get('limiar') or 'otsu').lower():
        refs.append(OTSU)
    return refs


def _grupo_a(fen, d, k, trats):
    return [t for t in trats if (d['trats'].get(str(t), {}).get(k) or {}).get('l', '').startswith('a')]


def texto_data(fen, E, d, ntab):
    idx = _idx(fen)
    trats = list(E.T.keys())
    sig = [k for k in idx if _sig(fen, d['stats'].get(k, {}))]
    ns = [k for k in idx if k not in sig and d['stats'].get(k)]
    partes = []
    if sig:
        partes.append(f'Na avaliação por imagem de {d["rotulo"]}, houve diferença estatística entre os tratamentos para '
                      f'{_lista([idx[k]["sigla"] for k in sig])} (Tabela {ntab}).')
        for k in sig:
            a = _grupo_a(fen, d, k, trats)
            if a and len(a) < len(trats):
                quem = _lista([f'T{t}' for t in a])
                partes.append(f'Para {idx[k]["nome"].lower() if k == "CC" else idx[k]["sigla"]}, '
                              f'{"o tratamento" if len(a) == 1 else "os tratamentos"} {quem} '
                              f'{"compôs" if len(a) == 1 else "compuseram"} o grupo de maiores valores.')
        if ns:
            partes.append(f'Para {_lista([idx[k]["sigla"] for k in ns])}, as diferenças foram apenas numéricas.')
    else:
        partes.append(f'Na avaliação por imagem de {d["rotulo"]}, os tratamentos não diferiram estatisticamente entre '
                      f'si para os índices avaliados, sendo as diferenças apenas numéricas (Tabela {ntab}).')
    return ' '.join(partes)


def _tabela(D, E, fen, d, ntab, local_cap, ano):
    idx = fen['indices']
    trats = list(E.T.keys())
    D.par(f'**Tabela {ntab}.** Índices de vegetação obtidos por imagens RGB de drone na cultura da cana-de-açúcar '
          f'(Saccharum officinarum L.) em função dos tratamentos avaliados, em {d["rotulo"]}. {local_cap}. {ano}.',
          estilo='legenda')
    r1 = ['Tratamentos', E.dose_cab] + [i['sigla'] for i in idx]
    r2 = ['', ''] + [i.get('unid') or 'índice' for i in idx]
    corpo = []
    for t in trats:
        row = [f'{t}. {E.nome_trat(t)}', E.T[t]['dose']]
        for i in idx:
            v = d['trats'].get(str(t), {}).get(i['k'])
            row.append('-' if not v or v.get('m') is None else f'{_fmt(v["m"], i.get("casas", 2))} {v.get("l", "")}'.strip())
        corpo.append(row)
    cvr = ['CV (%)', ''] + [_fmt(d['stats'].get(i['k'], {}).get('cv'), 2) for i in idx]
    mdr = ['Médias', ''] + [_fmt(d['stats'].get(i['k'], {}).get('media'), i.get('casas', 2)) for i in idx]
    linhas = [r1, r2] + corpo + [cvr, mdr]
    nl = len(linhas)
    mesclar = [(0, 0, 1, 0), (0, 1, 1, 1), (nl - 2, 0, nl - 2, 1), (nl - 1, 0, nl - 1, 1)]
    for (a, b, c, e) in mesclar:
        for rr in range(a, c + 1):
            for cc in range(b, e + 1):
                if (rr, cc) != (a, b):
                    linhas[rr][cc] = ''
    nidx = len(idx)
    larg = [6.0 if nidx <= 6 else 4.4, 2.6 if nidx <= 6 else 2.0] + [1.6 if nidx <= 6 else 1.3] * nidx
    D.tabela(linhas, larguras=larg, cab=2, tam=9 if nidx <= 5 else 8, mesclar=mesclar)
    nrep = E.c.get('n_rep')
    nrep_t = f'{nrep}' if nrep else 'XX'
    partes = [f'Médias seguidas pela mesma letra na coluna não diferem entre si pelo teste de {fen.get("teste", "XX")} '
              f'({fen.get("nivel", "XX")}%)', 'dados não transformados']
    if E.dose_nota:
        partes.append(E.dose_nota)
    partes.append(f'valores médios por parcela (média de {nrep_t} repetições)')
    partes += [f'{i["sigla"]}: {i["nome"]}' for i in idx if i['sigla'] != i['nome']]
    partes.append('CV: coeficiente de variação')
    D.par('; '.join(partes) + '.', estilo='nota')


def grafico(fen, E):
    """Barras do índice principal por tratamento e data, com as letras do teste."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    try:
        import visual
        visual.fonte_graficos()
    except Exception:  # noqa: BLE001
        pass
    k = fen.get('principal') or fen['indices'][0]['k']
    info = _idx(fen).get(k) or fen['indices'][0]
    trats = list(E.T.keys())
    datas = fen['datas']
    cores = ['#4E7A0B', '#8CC63F', '#2F5D16', '#B5D98A', '#7F7F7F', '#5E8C12', '#A6A6A6']  # paleta InovaAgro
    nd = len(datas)
    larg = 0.8 / max(nd, 1)
    fig, ax = plt.subplots(figsize=(9, 4.2), dpi=150)
    vmax = 0
    for j, d in enumerate(datas):
        xs, ys, ls = [], [], []
        for i, t in enumerate(trats):
            v = d['trats'].get(str(t), {}).get(k)
            if not v or v.get('m') is None:
                continue
            xs.append(i + (j - (nd - 1) / 2) * larg)
            ys.append(v['m'])
            ls.append(v.get('l', ''))
        vmax = max([vmax] + ys)
        ax.bar(xs, ys, width=larg * 0.92, color=cores[j % len(cores)], label=d['rotulo'])
        for x, y, l in zip(xs, ys, ls):
            if l:
                ax.text(x, y, l, ha='center', va='bottom', fontsize=7)
    ax.set_xticks(range(len(trats)))
    ax.set_xticklabels([f'T{t}' for t in trats])
    un = info.get('unid')
    ax.set_ylabel(f'{info["sigla"]}{f" ({un})" if un else ""}')
    if vmax > 0:
        ax.set_ylim(0, vmax * 1.15)
    ax.set_title(info['nome'], fontsize=11, color='#595959')
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    if nd > 1:
        ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.1), ncol=min(nd, 6), frameon=False, fontsize=8)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format='png')
    plt.close(fig)
    return buf.getvalue()


def secao_resultados(D, E, fen, ntab, local_cap, ano, nfig=2):
    """Escreve a subseção de resultados. Retorna (ntab, nfig) seguintes."""
    D.titulo(TITULO_SECAO, 1)
    for d in fen.get('datas', []):
        D.par(texto_data(fen, E, d, ntab))
        _tabela(D, E, fen, d, ntab, local_cap, ano)
        ntab += 1
    idx = _idx(fen)
    k = fen.get('principal') or fen['indices'][0]['k']
    try:
        png = grafico(fen, E)
        D.par(f'A evolução de {idx[k]["nome"].lower() if k == "CC" else idx[k]["sigla"]} ao longo das avaliações por '
              f'imagem está apresentada na **Figura {nfig}**.')
        _p = D.imagem(png, largura_cm=15)
        if _p is not None:
            _p.paragraph_format.keep_with_next = True
        D.par(f'**Figura {nfig}.** {idx[k]["nome"]} por tratamento nas datas de avaliação por imagem de drone. '
              f'Letras iguais na mesma data não diferem pelo teste de {fen.get("teste", "XX")} ({fen.get("nivel", "XX")}%). '
              f'{local_cap}. {ano}.', estilo='nota', tam=10)
        nfig += 1
    except Exception as e:  # matplotlib ausente: segue sem o gráfico
        E.pend(f'Gráfico da fenotipagem não gerado ({e}).')
    for mp in fen.get('mapas', []):
        try:
            png = base64.b64decode(mp['png'])
        except Exception:
            continue
        _p = D.imagem(png, largura_cm=15, altura_max_cm=17)
        if _p is not None:
            _p.paragraph_format.keep_with_next = True
        D.par(f'**Figura {nfig}.** Ortomosaico da área experimental em {mp["rotulo"]} com as parcelas coloridas pelo índice '
              f'{mp.get("indice", idx[k]["nome"])}{" (" + mp["faixa"] + ")" if mp.get("faixa") else ""}. '
              f'{local_cap}. {ano}.', estilo='nota', tam=10)
        nfig += 1
    return ntab, nfig


def conclusao(fen, E):
    idx = _idx(fen)
    trats = list(E.T.keys())
    sig = []
    for d in fen.get('datas', []):
        for k in idx:
            if _sig(fen, d['stats'].get(k, {})) and idx[k]['sigla'] not in sig:
                sig.append(idx[k]['sigla'])
    if not sig:
        return ('A fenotipagem digital por imagens de drone não detectou diferenças estatísticas entre os tratamentos '
                'nos índices de vegetação avaliados')
    k = fen.get('principal')
    ult = fen['datas'][-1]
    a = _grupo_a(fen, ult, k, trats) if k in idx and _sig(fen, ult['stats'].get(k, {})) else []
    txt = f'A fenotipagem digital por imagens de drone detectou diferenças entre os tratamentos para {_lista(sig)}'
    if a and len(a) < len(trats):
        txt += (f', com {_lista([f"T{t}" for t in a])} no grupo de maiores valores de {idx[k]["sigla"]} na última '
                f'avaliação ({ult["rotulo"]})')
    return txt + ' [XX – revisar]'
