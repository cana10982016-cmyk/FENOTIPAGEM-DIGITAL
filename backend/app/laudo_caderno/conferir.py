"""Pontos a conferir no laudo: afirmações do texto que os dados ou os tratamentos do ensaio não sustentam.
Só avisa; nunca muda o texto. Quem decide é o responsável técnico."""
import re
from statistics import NormalDist

import docx

FINAIS = {'tch': 'TCH', 'atr': 'ATR', 'tah': 'TAH'}
CV_ALTO = 15.0  # acima disso, em produtividade e qualidade, diferenças pequenas dificilmente aparecem
QUEDA = 0.05  # altura ou diâmetro que cai mais que isso entre avaliações merece conferência
SEM_DIF = re.compile(r'semelhan|não\s+(?:houve\s+)?difer|não\s+foram\s+(?:observad|encontrad|constatad)\w+\s+diferen|sem\s+diferen|'
                     r'estatisticamente\s+(?:igua|equivalen)|não\s+significativ', re.I)
RESSALVA = re.compile(r'numéric|numericamente|tendên|tende[ur]|sem\s+diferen|semelhan|confirmad|sugere|não\s', re.I)


def _norm(s):
    return re.sub(r'\s+', ' ', (s or '').replace('\xa0', ' ')).strip()


def _fmt(v):
    return f'{v:.1f}'.replace('.', ',')


def partes(caminho_ou_doc):
    """(discussão, conclusões): parágrafos do texto entre RESULTADOS E DISCUSSÃO e REFERÊNCIAS, sem legendas nem notas."""
    d = docx.Document(caminho_ou_doc) if not hasattr(caminho_ou_doc, 'paragraphs') else caminho_ou_doc
    disc, conc, onde = [], [], None
    for p in d.paragraphs:
        t = _norm(p.text)
        cab = re.sub(r'^[\d.\s]+', '', t).upper()
        if len(t) < 60 and not re.search(r'\d$', t):  # título (a linha do índice termina no nº da página)
            if cab.startswith('RESULTADOS'):
                onde, disc = disc, disc
            elif re.match(r'CONCLUS(ÃO|ÕES)', cab):
                onde = conc
            elif cab.startswith('REFERÊNCIAS') or cab.startswith('ANEXO'):
                onde = None
        elif onde is not None and t and not re.match(r'(tabela|figura)\s+\d+\s*[.:–-]|médias seguidas', t, re.I):
            onde.append(t)
    return disc, conc


def _frases(pars):
    return [f.strip() for p in pars for f in re.split(r'(?<=[.;])\s+(?=[A-ZÀ-Ú])', p) if f.strip()]


def dif_minima(cv, n_rep, n_trat, nivel=5.0):
    """Menor diferença entre duas médias (% da média geral) que o ensaio em blocos consegue separar: t x CV x raiz(2/r).
    Aproximação pelo teste t; Tukey exige diferença maior. None quando faltam dados."""
    try:
        cv, r, n = float(cv), int(n_rep), int(n_trat)
    except (TypeError, ValueError):
        return None
    gl = (r - 1) * (n - 1)
    if cv <= 0 or gl < 3:
        return None
    z = NormalDist().inv_cdf(1 - nivel / 200)
    t = z + (z ** 3 + z) / (4 * gl) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * gl ** 2) \
        + (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / (384 * gl ** 3)
    return t * cv * (2 / r) ** 0.5


def _var(nome):
    n = nome.lower()
    if 'tah' in n or ('tonelada' in n and 'açúcar' in n):
        return 'tah'
    if 'tch' in n or ('tonelada' in n and ('colmo' in n or 'cana' in n)):
        return 'tch'
    return 'atr' if re.search(r'\batr\b|recuper[áa]ve', n) else None


def _difere(a, b):
    """Letras do teste de médias sem nenhuma em comum; sem letras, não há diferença declarada."""
    a, b = set((a or '').lower()), set((b or '').lower())
    return bool(a and b and not a & b)


def finais(resultados):
    """Última avaliação de cada variável: [(chave ou None, nome, {t: valor}, cv)]."""
    out = []
    for r in resultados:
        n = len(r['periodos'])
        for i in range(n - 1, -1, -1):
            v = {l['t']: l['vals'][i] for l in r['linhas'] if i < len(l['vals']) and l['vals'][i]}
            if any(x.get('letra') for x in v.values()):
                cv = r['cv'][i]['v'] if i < len(r['cv']) and r['cv'][i] else None
                k = _var(r['variavel'])
                out.append((k, FINAIS.get(k, r['variavel']), v, cv))
                break
    return out


def _curta(f):
    return f if len(f) <= 170 else f[:167].rsplit(' ', 1)[0] + '…'


def pontos(cad, tratamentos, testemunha, disc, conc):
    """cad: dados do Caderno; tratamentos: {t: [{produto, dose}]}; disc/conc: parágrafos do laudo."""
    out = []
    fin = finais(cad['resultados'])
    chave = [x for x in fin if x[0]]
    texto, conclusao = _frases(disc + conc), ' '.join(conc)
    nomes = {p['produto'].strip().lower(): p['produto'].strip() for ps in tratamentos.values() for p in ps}
    prods = {int(t): {p['produto'].strip().lower(): _norm(p.get('dose')) for p in ps if 'testemunha' not in p['produto'].lower()}
             for t, ps in tratamentos.items()}
    absoluta = not prods.get(testemunha)

    def dif(a, b):
        return any(a in v and b in v and _difere(v[a].get('letra'), v[b].get('letra')) for _, _, v, _ in fin)

    # sinergia: precisa de cada produto isolado no ensaio
    for f in texto:
        if re.search(r'sinerg|sinérgic', f, re.I):
            isolados = {next(iter(p)) for p in prods.values() if len(p) == 1}
            falta = sorted({x for p in prods.values() if len(p) > 1 for x in p} - isolados)
            if falta:
                out.append(f'O texto fala em sinergia, mas não há tratamento isolado de {", ".join(nomes[x] for x in falta)}: o ensaio não consegue '
                           f'mostrar sinergia. Trecho: "{_curta(f)}"')
                break

    # dose maior como vantagem
    ts = sorted(prods)
    pares = [(a, b) for i, a in enumerate(ts) for b in ts[i + 1:]
             if prods[a] and set(prods[a]) == set(prods[b]) and prods[a] != prods[b]]
    if pares and not any(dif(a, b) for a, b in pares):
        for f in texto:
            if re.search(r'dos(?:e|es|agem|agens)\b|concentraç', f, re.I) and not RESSALVA.search(f) \
                    and re.search(r'vantaj|benéfic|recomend|potencializ|intensific|melhor', f, re.I):
                out.append('O texto apresenta uma dose como melhor, mas '
                           + '; '.join(f'T{a} e T{b}' for a, b in pares[:3])
                           + f' (mesmos produtos, doses diferentes) não diferem estatisticamente. Trecho: "{_curta(f)}"')
                break

    # produtividade e qualidade: o que a conclusão precisa registrar
    iguais, outros = [], []
    for k, nome, v, cv in chave:
        t1 = v.get(testemunha)
        if not t1 or len(v) < 2:
            continue
        if any(_difere(x.get('letra'), y.get('letra')) for x in v.values() for y in v.values()):
            topo = max(x['v'] for x in v.values())
            alto = next(t for t, x in v.items() if x['v'] == topo)
            sup = [t for t, x in v.items() if not _difere(x.get('letra'), v[alto].get('letra'))]
            outros.append((nome, sup, v))
        else:
            iguais.append((nome, t1, v))
    if iguais and conc and not SEM_DIF.search(conclusao):
        out.append(f'A conclusão não diz que {"a testemunha" if absoluta else f"T{testemunha}"} foi estatisticamente semelhante aos demais em '
                   + ', '.join(f'{n} ({_fmt(t["v"])} contra {_fmt(min(x["v"] for q, x in v.items() if q != testemunha))} a '
                               f'{_fmt(max(x["v"] for q, x in v.items() if q != testemunha))})' for n, t, v in iguais) + '.')
    for nome, sup, v in outros:
        if conc and not re.search(rf'\b{nome}\b', conclusao):
            out.append(f'{nome} teve diferença estatística, com o melhor resultado em ' + ', '.join(f'T{t} ({_fmt(v[t]["v"])})' for t in sup)
                       + ', e a conclusão não cita essa variável.')
        elif conc and not any(re.search(rf'\b{nome}\b', f) and re.search(r'superior|estatistic|significativ', f, re.I)
                              and not re.search(r'numéric', f, re.I) for f in _frases(conc)):
            out.append(f'{nome} teve diferença estatística, com o melhor resultado em ' + ', '.join(f'T{t} ({_fmt(v[t]["v"])})' for t in sup)
                       + '. Confira se a conclusão registra quem foi superior.')

    # efeito afirmado sem nenhuma diferença estatística no ensaio
    if fin and not any(_difere(x.get('letra'), y.get('letra')) for _, _, v, _ in fin for x in v.values() for y in v.values()):
        for f in texto:
            if re.search(r'efeitos?\s+positiv|(?:são|foi|foram)\s+capaz(?:es)?\s+de|comprov|foram\s+eficazes|foi\s+eficaz|aument(?:ou|aram)\b|'
                         r'contribuí(?:ram|u)', f, re.I) and not RESSALVA.search(f):
                out.append(f'O texto afirma um efeito, mas nenhuma variável teve diferença estatística na última avaliação. Trecho: "{_curta(f)}"')
                break

    # altura ou diâmetro que diminui de uma avaliação para a outra: a planta não encolhe
    for r in cad['resultados']:
        if not re.search(r'altura|di[âa]metro', r['variavel'], re.I):
            continue
        quedas = []
        for l in r['linhas']:
            v = [(i, x['v']) for i, x in enumerate(l['vals']) if x and x.get('v')]
            for (i, x), (j, y) in zip(v, v[1:]):
                if y < x * (1 - QUEDA):
                    quedas.append(f'T{l["t"]} ({_fmt(x)} para {_fmt(y)}, {r["periodos"][i].get("rotulo", "")} para '
                                  f'{r["periodos"][j].get("rotulo", "")})')
        if quedas:
            out.append(f'{r["variavel"]} diminuiu em ' + '; '.join(quedas) + ': confira a planilha de campo (digitação, tombamento '
                       'ou plantas diferentes amostradas).')

    # sem diferença estatística: o que o ensaio conseguiria enxergar
    alcance = []
    for _, nome, v, cv in chave:
        if any(_difere(x.get('letra'), y.get('letra')) for x in v.values() for y in v.values()):
            continue
        dm = dif_minima(cv, cad.get('n_rep'), len(tratamentos))
        vals = [x['v'] for x in v.values()]
        if dm and len(vals) > 1 and sum(vals) > 0:
            alcance.append(f'{nome} (só separa cerca de {_fmt(dm)}% ou mais; a maior diferença foi de '
                           f'{_fmt((max(vals) - min(vals)) / (sum(vals) / len(vals)) * 100)}%)')
    if alcance:
        out.append('Alcance do ensaio, pelo CV e pelo número de repetições (aproximação pelo teste t a 5%): ' + '; '.join(alcance)
                   + '. Não haver diferença não prova que os tratamentos são iguais.')

    altos = [f'{n} ({_fmt(cv)}%)' for _, n, _, cv in chave if cv and cv > CV_ALTO]
    if altos:
        out.append('CV alto em ' + ', '.join(altos) + ': diferenças pequenas entre tratamentos dificilmente aparecem no teste.')
    return out


def pontos_do_laudo(E, caminho):
    """E: Ensaio do gerador; caminho: .docx gerado."""
    disc, conc = partes(caminho)
    return pontos(E.c, {t: d['prods'] for t, d in E.T.items()}, E.t_test, disc, conc)
