"""Leitura do Caderno de Campo (.docx exportado do sistema de ensaios)."""
import docx, re, zipfile, html
from docx.table import Table

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
RESPONSAVEL = 'MSc. Eng. Agr. Leandro Nascimento'  # como ele assina (22/12/2026)


def nome_responsavel(nome=''):
    """Responsável técnico com o título; vazio ou o próprio Leandro (com ou sem título) sai como RESPONSAVEL."""
    limpo = re.sub(r'^(?:(?:M\.?\s?Sc|MSc|Dra?|Eng\w*|Agr[ªº.\s]|Agr[oô]n\w*|Agr)\b\.?[ªº]?\s*)+', '', (nome or '').strip(), flags=re.I)
    if not limpo or re.fullmatch(r'leandro\b.*\bnascimento|leandro', limpo, flags=re.I):
        return RESPONSAVEL
    return nome.strip() if limpo != nome.strip() else f'Eng. Agr. {limpo}'


def _txt(el):
    return ''.join(t.text or '' for t in el.iter(W + 't'))


def _uniq(cells):
    out = []
    for c in cells:
        x = c.replace('\xa0', ' ').strip()
        if x and (not out or out[-1] != x):
            out.append(x)
    return out


def _kv_rows(rows):
    """Linhas 'Rótulo: | valor | Rótulo2: | valor2' -> dict."""
    kv = {}
    for cs in rows:
        i = 0
        while i < len(cs):
            k = cs[i]
            if k.endswith(':') and i + 1 < len(cs) and not cs[i + 1].endswith(':'):
                kv.setdefault(k.rstrip(':').strip(), cs[i + 1]); i += 2
            elif k.endswith(':'):
                kv.setdefault(k.rstrip(':').strip(), ''); i += 1
            else:
                i += 1
    return kv


def num_br(s):
    """'1.000' -> 1000 ; '3,5' -> 3.5"""
    s = s.strip()
    if re.fullmatch(r'\d{1,3}(\.\d{3})+', s):
        s = s.replace('.', '')
    return float(s.replace(',', '.'))


def parse_valor(s):
    s = (s or '').replace('\xa0', ' ').strip()
    m = re.fullmatch(r'(-?[\d.]*\d(?:,\d+)?)\s*([a-z]*)-?(\*?)', s)
    if not m:
        return None
    return {'txt': m.group(1), 'v': num_br(m.group(1)), 'letra': m.group(2), 'nao_normal': bool(m.group(3))}


def parse_periodo(lbl):
    """'60DAP - 28/07/2025' -> {'dias':60,'sufixo':'DAP','data':'28/07/2025','rotulo':'60 DAP'}"""
    lbl = lbl.strip()
    data = None
    m = re.search(r'(\d{2}/\d{2}/\d{4})', lbl)
    if m:
        data = m.group(1)
    m = re.match(r'(\d+)\s*([A-Z][A-Z0-9]*)', lbl)
    if m:
        d, suf = int(m.group(1)), m.group(2)
        rot = 'Prévia' if d == 0 else f'{d} {suf}'
        return {'dias': d, 'sufixo': suf, 'data': data, 'rotulo': rot, 'original': lbl}
    return {'dias': None, 'sufixo': None, 'data': data, 'rotulo': lbl.split(' - ')[0], 'original': lbl}


def ler_caderno(path):
    d = docx.Document(path)
    body = d.element.body
    els = list(body.iterchildren())
    cad = {'arquivo': path}

    tabelas = [Table(e, d) for e in els if e.tag == W + 'tbl']

    # ---------- Tabela 0: protocolo / tratamentos ----------
    t0 = tabelas[0]
    rows0 = [_uniq([c.text for c in r.cells]) for r in t0.rows]
    kv = _kv_rows(rows0)
    for cs in rows0:
        if cs and cs[0].upper().startswith('TITULO') and len(cs) > 1:
            cad['titulo_caderno'] = cs[1]
        if cs and cs[0] in ('Nome',) and len(cs) > 1:
            cad.setdefault('responsavel', cs[1])
        if cs and cs[0].startswith('Cronograma'):
            pass
    cron = ''
    for i, cs in enumerate(rows0):
        if cs and cs[0].startswith('Cronograma') and i + 1 < len(rows0) and rows0[i + 1]:
            cron = rows0[i + 1][0]
    cad['cronograma'] = cron
    cad['protocolo'] = kv
    trats = []
    for nt in t0._tbl.findall('.//' + W + 'tbl'):
        tt = Table(nt, d)
        hdr = [c.text.strip() for c in tt.rows[0].cells]
        if hdr and hdr[0].startswith('T'):
            for r in tt.rows[1:]:
                cs = [c.text.strip() for c in r.cells]
                if not cs[0].isdigit():
                    continue
                tr = dict(zip(['t', 'produto', 'ia', 'form', 'conc', 'gia', 'dose', 'cod', 'timing', 'modo'], cs))
                # alguns Cadernos trazem "RÓTULO DO TRATAMENTO\nProduto" na mesma célula
                if '\n' in tr.get('produto', ''):
                    linhas = [x.strip() for x in tr['produto'].split('\n') if x.strip()]
                    tr['rotulo'], tr['produto'] = linhas[0], linhas[-1]
                trats.append(tr)
    cad['produtos_trat'] = trats

    # ---------- Tabela 1: cabeçalho do mapa ----------
    t1 = tabelas[1]
    kv1 = _kv_rows([_uniq([c.text for c in r.cells]) for r in t1.rows])
    cad['mapa'] = kv1.get('Nº do MAPA', kv.get('Protocolo', ''))
    cad['local'] = kv1.get('Local do Experimento', '')
    cad['municipio'] = kv1.get('Município', '') or kv.get('Município', '')
    cad['cultura'] = kv1.get('Cultura', '')
    cad['cultivar'] = kv1.get('Cultivar', '') or kv.get('Cultivar/Variedade', '')
    cad['data_plantio'] = kv1.get('Data de Plantio', '') or kv.get('Data de plantio', '')
    cad['tamanho_parcela'] = kv1.get('Tamanho da parcela', '')
    cad['area_parcela'] = kv1.get('Área da parcela', '')
    cad['lat'] = kv1.get('Lat.', kv.get('Lat.', ''))
    cad['long'] = kv1.get('Long.', kv.get('Long.', ''))
    cad['alt'] = kv1.get('Alt.', kv.get('Alt.', ''))
    cad['safra'] = kv.get('Safra Agrícola', '')
    cad['data_inicio'] = kv.get('Data de inicio', '')
    cad['comprimento'] = kv.get('Parcela Comprimento', '')
    cad['largura'] = kv.get('Parcela Largura', '')
    cad['n_rep'] = kv.get('No de Repetições', '')
    cad['delineamento'] = kv.get('Delineamento', '')
    cad['volume_calda'] = kv.get('Volume de Calda', '')
    cad['n_aplicacoes'] = kv.get('No de Aplicações', '')

    # ---------- Tabela de condições de aplicação (tabela com 'CONDIÇÕES VARIÁVEIS') ----------
    aplic = []
    rep_disp = {}
    for t in tabelas:
        if 'CONDIÇÕES VARIÁVEIS' in t._tbl.xml and 'Aplicação Nº' in _txt(t._tbl):
            campos = {}
            for nt in t._tbl.findall('.//' + W + 'tbl'):
                for r in Table(nt, d).rows:
                    cs = [c.text.strip() for c in r.cells]
                    if cs and cs[0]:
                        campos[cs[0]] = cs[1:]
            n = len([x for x in campos.get('Aplicação Nº', []) if x])
            for i in range(n):
                aplic.append({k: (v[i] if i < len(v) else '') for k, v in campos.items()})
            for r in t.rows:
                cs = _uniq([c.text for c in r.cells])
                if len(cs) == 2 and cs[0] in ('Delineamento', 'Nº de repetições', 'Tamanho da parcela', 'Área aplicada', 'Área colhida'):
                    rep_disp[cs[0]] = cs[1]
    cad['aplicacoes'] = aplic
    cad['dispositivo'] = rep_disp
    if not cad['n_rep']:
        cad['n_rep'] = rep_disp.get('Nº de repetições', '')

    # ---------- Manutenções (tratos culturais) ----------
    manut = []
    for t in tabelas:
        x = _txt(t._tbl)
        if 'Trato Cultural' in x:
            for nt in t._tbl.findall('.//' + W + 'tbl'):
                rr = [[c.text.strip() for c in r.cells] for r in Table(nt, d).rows]
                for r in rr[1:]:
                    if r and r[0] not in ('', 'N/A'):
                        manut.append(dict(zip(['data', 'tipo', 'produto', 'dose', 'temp', 'ur', 'visib', 'vento'], r)))
    cad['manutencoes'] = manut

    # ---------- Croqui ----------
    cad['croqui'] = [[re.sub(r'\s*Ordem:.*', '', c.text).strip() for c in r.cells] for r in tabelas[2].rows]

    # ---------- Clima (tabela embutida como texto) ----------
    x = zipfile.ZipFile(path).read('word/document.xml').decode('utf8')
    clima = []
    i = x.find('tableClima')
    if i >= 0:
        seg = x[i:]
        seg = seg[:seg.find('</w:tbl>')]
        for r in re.findall(r'<w:tr>(.*?)</w:tr>', seg):
            cs = [html.unescape(t) for t in re.findall(r'<w:t[^>]*>([^<]*)</w:t>', r)]
            if len(cs) >= 5 and re.match(r'\d{2}/\d{2}/\d{4}', cs[0]):
                try:
                    clima.append({'data': cs[0], 'tmin': float(cs[1]), 'tmax': float(cs[2]), 'ur': float(cs[3]), 'prec': float(cs[4])})
                except ValueError:
                    pass
    cad['clima'] = clima

    # ---------- Tabelas de resultados ----------
    res = []
    for k, el in enumerate(els):
        if el.tag != W + 'p':
            continue
        tx = _txt(el)
        m = re.match(r'\s*Tabela\s+(\d+)\s*:\s*(.*)', tx)
        if not m:
            continue
        j = k + 1
        while j < len(els) and els[j].tag != W + 'tbl':
            j += 1
        if j >= len(els):
            continue
        t = Table(els[j], d)
        legenda = m.group(2)
        mv = re.match(r'Média de (.*?)(?: de Geral| de Saccharum officinarum| na cultura)', legenda)
        variavel = (mv.group(1) if mv else legenda.split(' na cultura')[0]).strip()
        hdr = [c.text.strip() for c in t.rows[0].cells]
        colidx = [i for i, h in enumerate(hdr) if i > 0 and h and not h.startswith('E(%)')]
        periodos = [parse_periodo(hdr[i]) for i in colidx]
        linhas, media, cv = [], [], []
        nota = ''
        for r in t.rows[1:]:
            cs = [c.text.strip() for c in r.cells]
            lab = cs[0]
            vals = [parse_valor(cs[i]) if i < len(cs) else None for i in colidx]
            efs = []
            for i in colidx:
                e = cs[i + 1].strip() if i + 1 < len(cs) and i + 1 < len(hdr) and hdr[i + 1].startswith('E(%)') else ''
                try:
                    efs.append(num_br(e) if e else None)
                except ValueError:
                    efs.append(None)
            mt = re.match(r'(\d+)\s*-\s*(.*)', lab)
            if mt:
                linhas.append({'t': int(mt.group(1)), 'nome': mt.group(2).strip(), 'vals': vals, 'efic': efs})
            elif lab.startswith('Média'):
                media = vals
            elif lab.startswith('CV'):
                cv = vals
            elif '*' in lab:
                nota = lab
        # nota de não normalidade pode estar num parágrafo seguinte
        nn = j + 1
        if nn < len(els) and els[nn].tag == W + 'p' and 'normal' in _txt(els[nn]):
            nota = _txt(els[nn]).strip()
        tem_efic = any(e for l in linhas for e in l['efic'][:] if e)
        res.append({'n': int(m.group(1)), 'legenda': legenda, 'tem_efic': tem_efic, 'variavel': variavel, 'periodos': periodos,
                    'linhas': linhas, 'media': media, 'cv': cv, 'nota': nota})
    cad['resultados'] = res
    return cad


if __name__ == '__main__':
    import sys, json
    c = ler_caderno(sys.argv[1])
    print(json.dumps({k: v for k, v in c.items() if k not in ('clima', 'resultados')}, ensure_ascii=False, indent=1)[:4000])
    print('clima', len(c['clima']))
    for r in c['resultados']:
        print(r['n'], r['variavel'], [p['rotulo'] for p in r['periodos']], len(r['linhas']), r['nota'][:40])
