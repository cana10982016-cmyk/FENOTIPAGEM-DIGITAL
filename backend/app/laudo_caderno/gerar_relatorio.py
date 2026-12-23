#!/usr/bin/env python3
"""
Gerador de Relatório Técnico (InovaAgro) a partir do Caderno de Campo (.docx).

Uso:
    python3 gerar_relatorio.py CADERNO.docx [-o SAIDA.docx] [--textos textos.json] [--data-emissao DD/MM/AAAA]

Tudo o que está no Caderno (cabeçalho, tratamentos e doses, aplicações, clima,
cronograma, tabelas de médias com letras do Scott-Knott e CV) é preenchido
automaticamente. O que o Caderno não traz fica marcado como XX em amarelo.

--textos permite substituir os textos corridos (título, introdução, objetivo,
discussão de cada seção, conclusões, empresa requerente). Ver README.md.
"""
import argparse, copy, datetime as dt, io, json, os, re, sys, unicodedata
from collections import OrderedDict

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Cm, Emu, RGBColor

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
from caderno import ler_caderno, nome_responsavel, num_br  # noqa: E402

MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro',
         'outubro', 'novembro', 'dezembro']
EXTENSO = {1: 'um', 2: 'dois', 3: 'três', 4: 'quatro', 5: 'cinco', 6: 'seis', 7: 'sete', 8: 'oito',
           9: 'nove', 10: 'dez', 11: 'onze', 12: 'doze', 13: 'treze', 14: 'quatorze', 15: 'quinze'}
ORDINAL_F = {1: 'primeira', 2: 'segunda', 3: 'terceira', 4: 'quarta', 5: 'quinta', 6: 'sexta'}
NOMES_CIENTIFICOS = ['Saccharum officinarum', 'Colletotrichum falcatum', 'C. falcatum', 'Bacillus amyloliquefaciens',
                     'Bacillus pumilus', 'Bacillus aryabhattai', 'Bacillus subtilis', 'Ascophyllum nodosum',
                     'Puccinia melanocephala', 'Puccinia kuehnii', 'Sporisorium scitamineum',
                     'Xanthomonas albilineans', 'Acidovorax avenae', 'Leifsonia xyli', 'Cercospora longipes',
                     'Fusarium', 'Trichoderma', 'Diatraea saccharalis', 'D. saccharalis', 'Mahanarva fimbriolata',
                     'M. fimbriolata', 'Sphenophorus levis', 'S. levis', 'Isaria fumosorosea', 'Beauveria bassiana',
                     'Metarhizium anisopliae', 'Azospirillum', 'Cordyceps fumosorosea', 'Azospirillum brasilense', 'Pratylenchus zeae', 'Meloidogyne']
SC = 'cana-de-açúcar (Saccharum officinarum L.)'
# identidade visual InovaAgro (cores do logo). VIS['on'] = False volta ao visual simples (preto e cinza).
VIS = {'on': True, 'verde': '4E7A0B', 'verde2': '8CC63F', 'claro': 'EEF5E1', 'zebra': 'F5F9EE', 'cinza': '404040'}
ESPACAMENTO = '1,5'  # m entre linhas: sempre 1,5 m nos ensaios da InovaAgro (Leandro, 19/12/2026)
# amostragem padrão por parcela (Leandro, 23/12/2026); alguns ensaios usam 5 m, por isso o laudo avisa para conferir
METROS_AMOSTRA = 16  # metros de linha: contagem de perfilhos e colheita para TCH
PLANTAS_AMOSTRA = 10  # plantas (altura) e colmos (diâmetro)
TAM_LEGENDA = 10  # títulos de tabelas e figuras, todos no mesmo tamanho
COR_BARRA = '#5E8C12'


def secoes_extra(D, secoes, ntab, nfig, local_cap, ano):
    """Subseções extras de resultados vindas dos textos: [{titulo, blocos: [{par}|{tabela}|{figura}]}].
    tabela: {legenda, linhas, cab, larguras, nota}; figura: {arquivo|png_b64, legenda, largura_cm}.
    Nos textos, {TAB} e {FIG} viram o número da próxima tabela/figura; {TAB+1} etc. também."""
    import base64

    def sub(txt):
        txt = re.sub(r'\{TAB\+(\d+)\}', lambda m: str(ntab + int(m.group(1))), txt)
        txt = re.sub(r'\{FIG\+(\d+)\}', lambda m: str(nfig + int(m.group(1))), txt)
        return txt.replace('{TAB}', str(ntab)).replace('{FIG}', str(nfig))
    for sx in secoes:
        D.titulo(sx['titulo'], 1)
        for b in sx.get('blocos', []):
            if 'par' in b:
                D.par(sub(b['par']))
            elif 'tabela' in b:
                tb = b['tabela']
                D.par(f'**Tabela {ntab}.** {sub(tb["legenda"])}. {local_cap}. {ano}.', estilo='legenda')
                D.tabela(tb['linhas'], larguras=tb.get('larguras'), cab=tb.get('cab', 1), tam=tb.get('tam', 9),
                         mesclar=[tuple(m) for m in tb.get('mesclar', [])] or None)
                if tb.get('nota'):
                    D.par(sub(tb['nota']), estilo='nota', depois=4)
                ntab += 1
            elif 'figura' in b:
                fg = b['figura']
                png = open(fg['arquivo'], 'rb').read() if fg.get('arquivo') else base64.b64decode(fg['png_b64'])
                _p = D.imagem(png, largura_cm=fg.get('largura_cm', 15), altura_max_cm=fg.get('altura_max_cm', 9))
                if _p is not None:
                    _p.paragraph_format.keep_with_next = True
                D.par(f'**Figura {nfig}.** {sub(fg["legenda"])}. {local_cap}. {ano}.', estilo='nota', tam=TAM_LEGENDA)
                nfig += 1
    return ntab, nfig


# =====================================================================
# Utilidades de formatação
# =====================================================================
CASAS_IR = 2  # IR (%) com 2 casas decimais (decisão do Leandro, 16/12/2026)


def fmt(v, casas=1):
    if v is None:
        return '-'
    from decimal import Decimal, ROUND_HALF_UP
    q = Decimal(repr(round(v, 9))).quantize(Decimal(1).scaleb(-casas), rounding=ROUND_HALF_UP)
    s = f'{q:.{casas}f}'.replace('.', ',')
    return '0,0' if s in ('-0,0',) else s


def fmt_int_br(v):
    s = f'{v:,.0f}'.replace(',', '.')
    return s


def data_extenso(d):
    return f'{d.day} de {MESES[d.month - 1]} de {d.year}'


def pdata(s):
    try:
        return dt.datetime.strptime(s.strip()[:10], '%d/%m/%Y').date()
    except Exception:
        return None


def ext(n):
    return EXTENSO.get(n, str(n))


def lista_pt(itens, conj='e'):
    itens = [i for i in itens if i]
    if not itens:
        return ''
    if len(itens) == 1:
        return itens[0]
    return ', '.join(itens[:-1]) + f' {conj} ' + itens[-1]


def unid_sup(s):
    return s.replace('ha-1', 'ha⁻¹').replace('ton-1', 'ton⁻¹').replace('L-1', 'L⁻¹')


# =====================================================================
# Escrita no Word
# =====================================================================
class Doc:
    def __init__(self, modelo):
        self.d = docx.Document(modelo)
        body = self.d.element.body
        self.body = body
        self.capa_sect = list(body.iterchildren())[0]  # parágrafo com sectPr da capa
        self.final_sect = body[-1]
        self.modo = 'capa'

    # --- inserção ---------------------------------------------------
    def _insert(self, el):
        if self.modo == 'capa':
            self.capa_sect.addprevious(el)
        else:
            self.final_sect.addprevious(el)

    def _new_p(self):
        p = OxmlElement('w:p')
        self._insert(p)
        return docx.text.paragraph.Paragraph(p, self.d._body)

    def par(self, texto='', estilo='corpo', negrito=False, tam=None, alin=None, recuo=True, antes=None, depois=None,
            italico=False, entrelinhas=None):
        """Parágrafo com marcação simples: **negrito**, XX destacado, nomes científicos em itálico."""
        p = self._new_p()
        pf = p.paragraph_format
        if estilo == 'corpo':
            pf.line_spacing = 1.5 if entrelinhas is None else entrelinhas
            if recuo:
                pf.first_line_indent = Cm(1.25)
            pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if alin is None else alin
            pf.space_after = Pt(0 if depois is None else depois)
        elif estilo == 'legenda':  # título de tabela/figura
            pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            tam = tam or TAM_LEGENDA
            pf.space_before = Pt(12 if antes is None else antes)
            pf.space_after = Pt(3)
            pf.keep_with_next = True
        elif estilo == 'nota':
            pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            pf.space_after = Pt(10 if depois is None else depois)
            tam = tam or 8.5
        else:
            pf.alignment = alin if alin is not None else WD_ALIGN_PARAGRAPH.LEFT
        if antes is not None and estilo != 'legenda':
            pf.space_before = Pt(antes)
        if depois is not None and estilo not in ('corpo', 'nota'):
            pf.space_after = Pt(depois)
        self.runs(p, texto, negrito=negrito, tam=tam, italico=italico,
                  cor_negrito=VIS['verde'] if (VIS['on'] and estilo in ('legenda', 'nota') and texto.startswith('**')) else None)
        return p

    def caixa(self, p, fill=None, borda=None):
        """Fundo colorido + barra à esquerda (resumo, título da capa)."""
        if not VIS['on']:
            return p
        pPr = p._p.get_or_add_pPr()
        bd = OxmlElement('w:pBdr')
        for side in ('top', 'left', 'bottom', 'right'):
            e = OxmlElement(f'w:{side}')
            if side == 'left':
                e.set(qn('w:val'), 'single'); e.set(qn('w:sz'), '24'); e.set(qn('w:space'), '8')
                e.set(qn('w:color'), borda or VIS['verde'])
            else:
                e.set(qn('w:val'), 'single'); e.set(qn('w:sz'), '2'); e.set(qn('w:space'), '4')
                e.set(qn('w:color'), fill or VIS['claro'])
            bd.append(e)
        pPr.append(bd)
        shd = OxmlElement('w:shd'); shd.set(qn('w:val'), 'clear'); shd.set(qn('w:color'), 'auto')
        shd.set(qn('w:fill'), fill or VIS['claro']); pPr.append(shd)
        return p

    def runs(self, p, texto, negrito=False, tam=None, italico=False, cor=None, cor_negrito=None):
        # divide por **negrito**
        partes = re.split(r'(\*\*.*?\*\*)', texto)
        for parte in partes:
            if not parte:
                continue
            b = negrito
            if parte.startswith('**') and parte.endswith('**'):
                parte = parte[2:-2]; b = True
            # itálico p/ nomes científicos e destaque p/ XX
            pad = '|'.join(re.escape(n) for n in sorted(NOMES_CIENTIFICOS, key=len, reverse=True))
            # restaura a grafia correta de nomes científicos que vieram em minúsculas (ex.: "diatraea saccharalis")
            parte = re.sub(rf'\b({pad})\b', lambda m: next(n for n in NOMES_CIENTIFICOS if n.lower() == m.group(0).lower()),
                           parte, flags=re.I)
            tokens = re.split(rf'({pad}|\bXX(?:/XX)*\b|\[XX[^\]]*\])', parte)
            for tk in tokens:
                if not tk:
                    continue
                r = p.add_run(tk)
                r.bold = b or None
                if italico:
                    r.italic = True
                if tam:
                    r.font.size = Pt(tam)
                c_ = cor_negrito if (b and cor_negrito) else cor
                if c_:
                    r.font.color.rgb = RGBColor.from_string(c_)
                if re.fullmatch(pad, tk):
                    r.italic = True
                if tk.startswith('XX') or tk.startswith('[XX'):
                    r.font.highlight_color = WD_COLOR_INDEX.YELLOW

    def titulo(self, texto, nivel=0):
        p = self._new_p()
        p.style = self.d.styles['Heading 2']
        pPr = p._p.get_or_add_pPr()
        self.cont = getattr(self, 'cont', [0, 0, 0])
        self.cont[nivel] += 1
        for k in range(nivel + 1, 3):
            self.cont[k] = 0
        if nivel < 2:
            numPr = OxmlElement('w:numPr')
            il = OxmlElement('w:ilvl'); il.set(qn('w:val'), str(nivel))
            ni = OxmlElement('w:numId'); ni.set(qn('w:val'), '3')
            numPr.append(il); numPr.append(ni)
            pPr.append(numPr)
        else:
            texto = '.'.join(str(x) for x in self.cont[:3]) + ' ' + texto
        p.paragraph_format.space_before = Pt(14 if nivel == 0 else 10)
        p.paragraph_format.space_after = Pt(12)
        p.paragraph_format.keep_with_next = True
        if nivel > 0:
            p.paragraph_format.left_indent = Cm(0.9 * nivel)
        r = p.add_run(texto)
        if VIS['on']:
            r.font.color.rgb = RGBColor.from_string(VIS['verde'] if nivel < 2 else VIS['cinza'])
            # cor também na marca do parágrafo, para o número automático ("1.", "3.2") sair verde
            mrp = OxmlElement('w:rPr'); cc = OxmlElement('w:color')
            cc.set(qn('w:val'), VIS['verde'] if nivel < 2 else VIS['cinza']); mrp.append(cc)
            if nivel == 0:
                sz = OxmlElement('w:sz'); sz.set(qn('w:val'), '26'); mrp.append(sz)
            pPr.append(mrp)
            if nivel == 0:
                r.font.size = Pt(13)
                bd = OxmlElement('w:pBdr'); e = OxmlElement('w:bottom')
                e.set(qn('w:val'), 'single'); e.set(qn('w:sz'), '8'); e.set(qn('w:space'), '2'); e.set(qn('w:color'), VIS['verde2'])
                bd.append(e); pPr.append(bd)
        return p

    def quebra_pagina(self):
        p = self._new_p()
        p.add_run().add_break(WD_BREAK.PAGE)

    def iniciar_corpo(self):
        self.modo = 'corpo'

    # --- tabelas ----------------------------------------------------
    def tabela(self, linhas, larguras=None, cab=1, tam=9, mesclar=None, alin_primeira='left',
               linhas_negrito=(), sombra_cab=True, borda_todas=False):
        """linhas: lista de listas de str. cab: nº de linhas de cabeçalho.
        mesclar: lista de (r0,c0,r1,c1)."""
        nl, nc = len(linhas), max(len(l) for l in linhas)
        t = self.d.add_table(rows=nl, cols=nc)
        self.d.element.body.remove(t._tbl)
        self._insert(t._tbl)
        t.autofit = False
        tblPr = t._tbl.tblPr
        jc = OxmlElement('w:jc'); jc.set(qn('w:val'), 'center'); tblPr.append(jc)
        if larguras:
            tot = sum(larguras)
            ws = [Cm(17.5 * l / tot) for l in larguras]
            for i, gc in enumerate(t._tbl.tblGrid.findall(qn('w:gridCol'))):
                gc.set(qn('w:w'), str(int(ws[i].twips if hasattr(ws[i], 'twips') else ws[i] / 635)))
            lay = OxmlElement('w:tblLayout'); lay.set(qn('w:type'), 'fixed'); tblPr.append(lay)
            for row in t.rows:
                for i, c in enumerate(row.cells):
                    c.width = ws[i]
        for i, l in enumerate(linhas):
            for j in range(nc):
                txt = l[j] if j < len(l) else ''
                c = t.cell(i, j)
                p = c.paragraphs[0]
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.space_before = Pt(0)
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                if j == 0 and i >= cab and alin_primeira == 'left':
                    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                cab_verde = VIS['on'] and i < cab and sombra_cab
                self.runs(p, txt, negrito=(i < cab or i in linhas_negrito), tam=tam, cor='FFFFFF' if cab_verde else None)
                c.vertical_alignment = 1
                # mantém só o cabeçalho junto (e tabelas curtas inteiras); tabelas longas podem quebrar
                if i < nl - 1 and (i < cab or nl <= 14):
                    p.paragraph_format.keep_with_next = True
                if i < cab and sombra_cab:
                    self._shade(c, VIS['verde'] if VIS['on'] else 'DBDBDB')
                elif VIS['on'] and i >= cab and (i - cab) % 2 == 1:
                    self._shade(c, VIS['zebra'])
        for i, row in enumerate(t.rows):
            trPr = row._tr.get_or_add_trPr()
            cs = OxmlElement('w:cantSplit'); trPr.append(cs)
            if i < cab:
                th = OxmlElement('w:tblHeader'); trPr.append(th)
        if mesclar:
            for (r0, c0, r1, c1) in mesclar:
                a = t.cell(r0, c0); b = t.cell(r1, c1)
                txt = a.text
                m = a.merge(b)
                # remove parágrafos duplicados gerados pela mescla
                ps = m.paragraphs
                for extra in ps[1:]:
                    if not extra.text.strip() or extra.text == txt:
                        extra._p.getparent().remove(extra._p)
        # bordas: superior do cabeçalho, inferior do cabeçalho, inferior da tabela
        for i, row in enumerate(t.rows):
            for c in row.cells:
                b = {}
                if borda_todas:
                    b = {'top': 4, 'bottom': 4, 'left': 4, 'right': 4}
                else:
                    if i == 0:
                        b['top'] = 8
                    if i == cab - 1:
                        b['bottom'] = 4
                    if i == nl - 1:
                        b['bottom'] = 8
                self._borders(c, b)
        return t

    @staticmethod
    def _shade(cell, fill):
        tcPr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement('w:shd'); shd.set(qn('w:val'), 'clear'); shd.set(qn('w:color'), 'auto'); shd.set(qn('w:fill'), fill)
        tcPr.append(shd)

    @staticmethod
    def _borders(cell, b):
        tcPr = cell._tc.get_or_add_tcPr()
        old = tcPr.find(qn('w:tcBorders'))
        if old is not None:
            tcPr.remove(old)
        tb = OxmlElement('w:tcBorders')
        for side in ('top', 'left', 'bottom', 'right'):
            e = OxmlElement(f'w:{side}')
            if side in b:
                e.set(qn('w:val'), 'single'); e.set(qn('w:sz'), str(b[side]))
                e.set(qn('w:color'), VIS['verde'] if VIS['on'] else '000000')
            else:
                e.set(qn('w:val'), 'nil')
            tb.append(e)
        tcPr.append(tb)

    def imagem(self, png_bytes, largura_cm=16.5, altura_max_cm=None):
        p = self._new_p()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(6)
        larg = largura_cm
        if altura_max_cm:
            from PIL import Image
            w, h = Image.open(io.BytesIO(png_bytes)).size
            larg = min(largura_cm, altura_max_cm * w / h)
        p.add_run().add_picture(io.BytesIO(png_bytes), width=Cm(larg))
        return p

    def sumario(self, itens):
        """Campo de sumário do Word (atualiza ao abrir) com prévia dos títulos."""
        p = self._new_p()
        r = p.add_run()
        f1 = OxmlElement('w:fldChar'); f1.set(qn('w:fldCharType'), 'begin'); f1.set(qn('w:dirty'), 'true')
        r._r.append(f1)
        r2 = p.add_run()
        it = OxmlElement('w:instrText'); it.set(qn('xml:space'), 'preserve'); it.text = ' TOC \\o "1-3" \\h \\z \\u '
        r2._r.append(it)
        r3 = p.add_run()
        f2 = OxmlElement('w:fldChar'); f2.set(qn('w:fldCharType'), 'separate'); r3._r.append(f2)
        p.add_run('Clique com o botão direito aqui e escolha "Atualizar campo" para numerar as páginas.').font.size = Pt(9)
        last = p
        for nivel, txt in itens:
            q = self.par(('    ' * nivel) + txt, estilo='livre', tam=11, depois=2)
            last = q
        r4 = last.add_run()
        f3 = OxmlElement('w:fldChar'); f3.set(qn('w:fldCharType'), 'end'); r4._r.append(f3)
        st = self.d.settings.element
        uf = OxmlElement('w:updateFields'); uf.set(qn('w:val'), 'true')
        st.append(uf)

    # ordem dos elementos exigida pelo esquema OOXML (o Word recusa arquivos fora de ordem; o LibreOffice não)
    _ORDEM = {
        'pPr': ['pStyle', 'keepNext', 'keepLines', 'pageBreakBefore', 'framePr', 'widowControl', 'numPr',
                'suppressLineNumbers', 'pBdr', 'shd', 'tabs', 'suppressAutoHyphens', 'kinsoku', 'wordWrap',
                'overflowPunct', 'topLinePunct', 'autoSpaceDE', 'autoSpaceDN', 'bidi', 'adjustRightInd', 'snapToGrid',
                'spacing', 'ind', 'contextualSpacing', 'mirrorIndents', 'suppressOverlap', 'jc', 'textDirection',
                'textAlignment', 'textboxTightWrap', 'outlineLvl', 'divId', 'cnfStyle', 'rPr', 'sectPr', 'pPrChange'],
        'tcPr': ['cnfStyle', 'tcW', 'gridSpan', 'hMerge', 'vMerge', 'tcBorders', 'shd', 'noWrap', 'tcMar',
                 'textDirection', 'tcFitText', 'vAlign', 'hideMark'],
        'trPr': ['cnfStyle', 'divId', 'gridBefore', 'gridAfter', 'wBefore', 'wAfter', 'cantSplit', 'trHeight',
                 'tblHeader', 'tblCellSpacing', 'jc', 'hidden'],
        'tblPr': ['tblStyle', 'tblpPr', 'tblOverlap', 'bidiVisual', 'tblStyleRowBandSize', 'tblStyleColBandSize',
                  'tblW', 'jc', 'tblCellSpacing', 'tblInd', 'tblBorders', 'shd', 'tblLayout', 'tblCellMar', 'tblLook'],
    }

    def _ordenar(self, raiz):
        W_ = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        for tag, ordem in self._ORDEM.items():
            pos = {n: i for i, n in enumerate(ordem)}
            for el in raiz.iter(W_ + tag):
                filhos = list(el)
                vistos, uniq = set(), []
                for ch in filhos:  # remove duplicados do mesmo tipo (fica o último)
                    nome = ch.tag.replace(W_, '')
                    if nome in pos:
                        uniq = [u for u in uniq if u.tag != ch.tag]
                    uniq.append(ch)
                uniq.sort(key=lambda ch: pos.get(ch.tag.replace(W_, ''), 999))
                for ch in filhos:
                    el.remove(ch)
                for ch in uniq:
                    el.append(ch)

    def salvar(self, caminho):
        self._ordenar(self.d.element)
        for s in self.d.sections:
            for hf in (s.header, s.footer, s.first_page_header, s.first_page_footer):
                try:
                    self._ordenar(hf._element)
                except Exception:
                    pass
        self.d.save(caminho)


# =====================================================================
# Interpretação do Caderno
# =====================================================================
def classificar_variavel(nome):
    n = nome.lower()
    w = lambda pat: re.search(pat, n)
    if w(r'aacpd'):
        return 'aacpd'
    if w(r'broca|ninfa|cigarrinha|tocos? atacad|gorgulho|bicudo|sphenoph|infesta|f[oó]rmulas? biol|formas? biol|larva|lagarta|praga|nemat|dano'):
        return 'praga'
    if w(r'falha'):
        return 'falhas'
    if w(r'perfilh'):
        return 'perfilhos'
    if w(r'altura'):
        return 'altura'
    if w(r'di[aâ]metro'):
        return 'diametro'
    if w(r'\bpeso'):
        return 'peso'
    if w(r'severidade'):
        return 'severidade'
    if w(r'incid'):
        return 'incidencia'
    if w(r'sintoma|sadias'):
        return 'sintomas'
    if w(r'\btch\b|toneladas de cana'):
        return 'tch'
    if w(r'\btah\b|toneladas de a[cç][uú]car'):
        return 'tah'
    if w(r'\batr\b|a[cç][uú]car total'):
        return 'atr'
    if w(r'\bbrix'):
        return 'brix'
    if w(r'\bpol\b'):
        return 'pol'
    if w(r'\bsolo\b'):
        return 'solo'
    if w(r'foliar'):
        return 'foliar'
    return 'outra'


VAR = {
    'perfilhos': dict(titulo='Número de Perfilhos', unid='perfilhos/m', menor_melhor=False, secao='perf',
                      m='número de perfilhos', nome='número de perfilhos'),
    'altura': dict(titulo='Altura de Plantas (cm)', unid='cm', menor_melhor=False, secao='bio', m='valores de altura',
                   nome='altura de plantas'),
    'diametro': dict(titulo='Diâmetro de Colmo (cm)', unid='cm', menor_melhor=False, secao='bio',
                     m='valores de diâmetro de colmos', nome='diâmetro de colmos'),
    'peso': dict(titulo='Peso Unitário (Kg)', unid='Kg', menor_melhor=False, secao='prod', m='peso unitário',
                 nome='peso unitário de colmos'),
    'severidade': dict(titulo='Severidade (%) de Doenças', unid='%', menor_melhor=True, secao='fito',
                       m='notas de severidade', nome='severidade de doenças'),
    'incidencia': dict(titulo='Incidência (%)', unid='%', menor_melhor=True, secao='fito', m='valores de incidência',
                       nome='incidência'),
    'aacpd': dict(titulo='AACPD', unid='', menor_melhor=True, secao='fito', m='AACPD', nome='AACPD'),
    'sintomas': dict(titulo='Estado sintomático', unid='%', menor_melhor=False, secao='fito',
                     m='percentual de plantas sadias, doentes e mortas', nome='estado sintomático'),
    'tch': dict(titulo='TCH', unid='ton.ha⁻¹', menor_melhor=False, secao='prod', m='produtividade de colmos',
                nome='produtividade de colmos (TCH)'),
    'tah': dict(titulo='TAH', unid='ton.ha⁻¹', menor_melhor=False, secao='prod', m='produtividade de açúcar',
                nome='produtividade de açúcar (TAH)'),
    'atr': dict(titulo='ATR', unid='Kg.ton⁻¹', menor_melhor=False, secao='qual', m='ATR', nome='ATR'),
    'brix': dict(titulo='ºBRIX', unid='%', menor_melhor=False, secao='qual', m='ºBrix', nome='ºBrix'),
    'pol': dict(titulo='POL', unid='%', menor_melhor=False, secao='qual', m='POL', nome='POL'),
    'solo': dict(titulo='Amostra de solo', unid='', menor_melhor=False, secao='outras', m='', nome='análise de solo'),
    'foliar': dict(titulo='Amostra foliar', unid='', menor_melhor=False, secao='outras', m='', nome='análise foliar'),
    'outra': dict(titulo='', unid='', menor_melhor=False, secao='outras', m='', nome=''),
    'praga': dict(titulo='', unid='', menor_melhor=True, secao='pragas', m='valores médios', nome=''),
    'falhas': dict(titulo='Falhas de Plantio (%)', unid='%', menor_melhor=True, secao='bio', m='percentual de falhas',
                   nome='falhas de plantio'),
}

SECOES = OrderedDict([
    ('perf', 'Número de perfilhos'),
    ('bio', 'Análises biométricas'),
    ('fito', 'Aspecto fitossanitário'),
    ('pragas', 'Aspecto entomológico'),
    ('prod', 'Componentes de produtividade'),
    ('qual', 'Qualidade tecnológica'),
    ('outras', 'Outras avaliações'),
])

SUFIXOS = {
    'DAP': 'dias após o plantio da cultura',
    'DAI': 'dias após a instalação do ensaio',
    'DAA': 'dias após a aplicação A',
    'DAB': 'dias após a aplicação B',
}


def desc_sufixo(s):
    if s in SUFIXOS:
        return SUFIXOS[s]
    m = re.fullmatch(r'DA(\d)A', s or '')
    if m:
        n = int(m.group(1))
        return f'dias após a {ORDINAL_F.get(n, str(n) + "ª")} aplicação dos tratamentos'
    return s or ''


def parse_dose(s):
    s = (s or '').strip()
    if s in ('', '-'):
        return None, None
    m = re.match(r'([\d.,]+)\s*([a-zA-Z]*)', s)
    if not m:
        return s, None
    v = num_br(m.group(1))
    u = m.group(2)
    u = {'g': 'g', 'ml': 'mL', 'kg': 'kg', 'l': 'L'}.get(u.lower(), u or None)
    vs = fmt_int_br(v) if v >= 10000 else (str(int(v)) if v == int(v) else fmt(v, 2))
    return vs, u


UNID_NOME = {'g': 'gramas', 'mL': 'mililitros', 'kg': 'quilogramas', 'L': 'litros'}


def rotulo_bonito(r):
    """'AGRION 100%' -> 'Agrion 100%'; '100 % QUIMICO' -> '100% Químico'."""
    r = re.sub(r'(\d)\s+%', r'\1%', r.strip())
    if r.isupper():
        r = ' '.join(w if re.search(r'\d', w) else w.capitalize() for w in r.split())
    for a, b in {'Quimico': 'Químico', 'Organico': 'Orgânico', 'Biologico': 'Biológico', 'Mineral': 'Mineral'}.items():
        r = r.replace(a, b)
    return r


class Ensaio:
    def __init__(self, cad, textos=None, base=None):
        self.c = cad
        self.tx = textos or {}
        self.base = base
        self.pendencias = []
        self._tratamentos()
        self._aplicacoes()
        # adubo granulado no sulco: todos os produtos (exceto testemunha) com formulação GR, ou informado nos textos
        forms = [p.get('form', '') for p in self.produtos]
        self.granulado = self.tx.get('aplicacao_sulco', bool(forms) and all(f == 'GR' for f in forms))
        # adubo granulado junto de produto líquido: o granulado não passa pelo pulverizador
        self.mistos = None
        if any(f == 'GR' for f in forms) and any(f not in ('GR', '', '-') for f in forms):
            self.mistos = ([p['produto'] for p in self.produtos if p.get('form') == 'GR'],
                           [p['produto'] for p in self.produtos if p.get('form') not in ('GR', '', '-', None)])
        self._blocos()

    # ------------------------------------------------------------------
    def pend(self, msg):
        if msg not in self.pendencias:
            self.pendencias.append(msg)

    def _tratamentos(self):
        trats = OrderedDict()
        for p in self.c['produtos_trat']:
            t = int(p['t'])
            trats.setdefault(t, []).append(p)
        nomes_res = {}
        for r in self.c['resultados']:
            for l in r['linhas']:
                nomes_res.setdefault(l['t'], l['nome'])
        if not trats:
            for t, n in nomes_res.items():
                trats[t] = [{'produto': n, 'dose': '', 'cod': '', 'form': '', 'ia': '', 'conc': ''}]
            self.pend('Tabela de tratamentos/doses não encontrada no Caderno: doses ficaram como XX.')
        self.trats = trats
        unids = []
        self.T = OrderedDict()
        for t, prods in trats.items():
            doses, cods, nomes = [], [], []
            for p in prods:
                v, u = parse_dose(p['dose'])
                if u and u not in unids:
                    unids.append(u)
                doses.append(v if v else '-')
                if p.get('cod') and p['cod'] != '-' and p['cod'] not in cods:
                    cods.append(p['cod'])
                nomes.append(p['produto'])
            nome = ' + '.join(nomes)
            rot = prods[0].get('rotulo', '')
            if rot and rot.lower() != prods[0]['produto'].lower():
                nome = f'{rotulo_bonito(rot)} ({nome})'
            nome = (self.tx.get('nomes_trat') or {}).get(str(t), nome)
            self.T[t] = {
                'nome': nome,
                'dose': ' + '.join(doses) if any(d != '-' for d in doses) else '-',
                'aplic': ' + '.join(cods) if cods else '-',
                'prods': prods,
            }
        self.unids = unids
        self.dose_unid = ' ou '.join(unids) if unids else 'g ou mL'
        self.dose_cab = f'Dose ({self.dose_unid} p.c.ha⁻¹)'
        self.dose_nota = (f'{self.dose_unid} p.c.ha⁻¹: ' + ' ou '.join(UNID_NOME.get(u, u) for u in unids) +
                          ' de produto comercial por hectare') if unids else ''
        # testemunha
        self.t_test = min(self.T) if self.T else 1
        nm = self.T[self.t_test]['nome'].lower() if self.T else ''
        self.test_absoluta = 'testemunha' in nm
        self.termo_t1 = 'testemunha' if self.test_absoluta else 'padrão'
        # manejo base: produtos presentes em todos os tratamentos (com mesma dose)
        conj = None
        for t, d in self.T.items():
            s = {(p['produto'], p['dose']) for p in d['prods']}
            conj = s if conj is None else conj & s
        self.base_prods = [p for p, _ in sorted(conj or [])] if len(self.T) > 1 else []
        # ordena manejo base na ordem em que aparece em T1
        if self.base_prods:
            ordem = [p['produto'] for p in self.T[self.t_test]['prods']]
            self.base_prods = sorted(self.base_prods, key=lambda x: ordem.index(x) if x in ordem else 99)
        # produtos únicos (ordem de aparição)
        self.produtos = []
        for t, d in self.T.items():
            for p in d['prods']:
                if p['produto'] not in [q['produto'] for q in self.produtos] and 'testemunha' not in p['produto'].lower():
                    self.produtos.append(p)
        self.produtos_teste = [p['produto'] for p in self.produtos if p['produto'] not in self.base_prods]

    def nome_trat(self, t, curto=False):
        return self.T[t]['nome'] if t in self.T else f'T{t}'

    def ref_trat(self, t, dose=False):
        s = f'T{t} ({self.nome_trat(t)}'
        if dose and self.T[t]['dose'] != '-':
            s += f' – {self.T[t]["dose"]}'
        return s + ')'

    # ------------------------------------------------------------------
    def _aplicacoes(self):
        ap = []
        letras = 'ABCDEFGH'
        prev = None
        for i, a in enumerate(self.c['aplicacoes']):
            dtt = a.get('Data', '')
            d0 = pdata(dtt)
            item = {
                'letra': letras[i], 'data': dtt[:10], 'd': d0,
                'ini': a.get('Horário Início', '')[:5], 'fim': a.get('Horário Final', '')[:5],
                'temp': self._num(a.get('Temperatura Ar (°C)', '')),
                'ur': self._num(a.get('Umidade Relativa (%)', '')),
                'vento': self._num(a.get('Velocidade do Vento (km/h)', '')),
                'visib': self._num(a.get('Visibilidade (%)', '')),
                'solo': a.get('Condição do Solo', '') or 'XX',
                'tipo': a.get('Tipo de Aplicação', ''),
                'bbch': a.get('Estádio Cultura (BBCH)', ''),
                'propelente': a.get('Propelente', ''),
                'volume': a.get('Volume de calda (L/ha)', '') or a.get('Volume da ponta', ''),
                'npontas': a.get('Número de pontas', ''),
                'espac': a.get('Espaç. entre pontas (cm)', ''),
                'ponta': a.get('Ponta pulverização', ''),
                'pressao': a.get('Pressão', ''),
                'veloc': a.get('Veloc. da aplic.(km/h)', ''),
            }
            item['intervalo'] = (d0 - prev).days if (prev and d0) else None
            prev = d0 or prev
            ap.append(item)
        self.ap = ap

    @staticmethod
    def _num(s):
        m = re.search(r'-?\d+(?:[.,]\d+)?', s or '')
        if not m:
            return None
        v = float(m.group(0).replace(',', '.'))
        return None if v == 0 else v

    # ------------------------------------------------------------------
    def _blocos(self):
        """Agrupa as tabelas do Caderno em tabelas do relatório."""
        # descarta épocas ainda não avaliadas (sem nenhum valor) e variáveis sem dados
        # (só épocas posteriores à última avaliação com dados; vazias antes disso são zeros, como no 169)
        res, self.pendentes = [], []
        def _tem(r, i):
            return any(l['vals'][i] is not None for l in r['linhas'])
        datas_ok = [pdata(p.get('data', '')) for r in self.c['resultados'] for i, p in enumerate(r['periodos']) if _tem(r, i)]
        ult = max([d for d in datas_ok if d] or [None]) if any(datas_ok) else None
        for r in self.c['resultados']:
            keep = [i for i in range(len(r['periodos']))
                    if _tem(r, i) or not ult or not pdata(r['periodos'][i].get('data', '')) or pdata(r['periodos'][i]['data']) <= ult]
            for i in range(len(r['periodos'])):
                if i not in keep:
                    self.pendentes.append((r['variavel'], r['periodos'][i]['rotulo'], r['periodos'][i].get('data', '')))
            if not keep:
                continue
            if len(keep) < len(r['periodos']):
                r = dict(r)
                r['periodos'] = [r['periodos'][i] for i in keep]
                r['media'] = [r['media'][i] for i in keep if i < len(r['media'])]
                r['cv'] = [r['cv'][i] for i in keep if i < len(r['cv'])]
                r['linhas'] = [dict(l, vals=[l['vals'][i] for i in keep],
                                    efic=[l['efic'][i] for i in keep if i < len(l.get('efic', []))]) for l in r['linhas']]
            res.append(r)
        if self.pendentes:
            self.pend('Avaliações ainda sem dados no Caderno (ficaram fora do relatório): ' +
                      '; '.join(f'{v} {p} ({d})' for v, p, d in self.pendentes) + '.')
        self.c['resultados_todos'] = self.c['resultados']
        self.c['resultados'] = res
        por_tipo = OrderedDict()
        for r in res:
            r['tipo'] = classificar_variavel(r['variavel'])
            por_tipo.setdefault(r['tipo'], []).append(r)
        blocos = []

        def col(r, i, grupo, sub=None, ir=False):
            return {'grupo': grupo, 'sub': sub if sub is not None else r['periodos'][i]['rotulo'],
                    'per': r['periodos'][i], 'vals': {l['t']: l['vals'][i] for l in r['linhas']},
                    'media': r['media'][i] if i < len(r['media']) else None,
                    'cv': r['cv'][i] if i < len(r['cv']) else None, 'ir': ir, 'tab': r}

        usados = set()
        calc_e = not self.tx.get('sem_eficiencia')
        T1 = min(self.T) if self.T else 1

        def com_abbott(r, cols_tempo, g):
            """Intercala colunas E (%) de Abbott (calculadas) após cada época com testemunha > 0."""
            out = []
            for c in cols_tempo:
                c['sub3'] = 'm'
                out.append(c)
                v1 = c['vals'].get(T1)
                if calc_e and v1 and v1['v'] > 0 and c['per'].get('dias'):
                    ev = {t: (None if t == T1 or not c['vals'].get(t) else max(0.0, (1 - c['vals'][t]['v'] / v1['v']) * 100))
                          for t in c['vals']}
                    out.append({'grupo': g, 'sub': c['sub'], 'sub3': 'E (%)', 'per': c['per'], 'vals': ev, 'media': None,
                                'cv': None, 'ir': False, 'e': True, 'tab': r})
            return out

        def col_e(r, i, grupo):
            return {'grupo': grupo, 'sub': r['periodos'][i]['rotulo'], 'sub3': 'E (%)', 'per': r['periodos'][i],
                    'vals': {l['t']: l['efic'][i] for l in r['linhas']}, 'media': None, 'cv': None, 'ir': False,
                    'e': True, 'tab': r}

        for tipo in ['falhas', 'perfilhos', 'altura', 'diametro', 'severidade', 'incidencia', 'praga', 'sintomas',
                     'peso', 'tch', 'atr', 'solo', 'foliar', 'outra']:
            for r in por_tipo.get(tipo, []):
                if id(r) in usados:
                    continue
                usados.add(id(r))
                v = VAR[tipo]
                b = {'tipo': tipo, 'secao': v['secao'], 'cols': [], 'tabs': [r]}
                if tipo == 'incidencia':
                    alvo = re.sub(r'(?i)incid[eê]ncia( de)?', '', r['variavel']).strip()
                    b['alvo'] = alvo
                    g = f'Incidência (%) de {alvo}' if alvo else 'Incidência (%)'
                    b['cols'] = com_abbott(r, [col(r, i, g) for i in range(len(r['periodos']))], g)
                    for a in por_tipo.get('aacpd', []):
                        if id(a) not in usados:
                            usados.add(id(a)); b['tabs'].append(a)
                            ca = col(a, 0, g, sub='AACPD')
                            if any(c.get('sub3') for c in b['cols']):
                                ca['sub3'] = 'm'
                            b['cols'].append(ca)
                elif tipo == 'sintomas':
                    subs = ['% Plantas Sadias', '% Plantas Doentes', '% Plantas Mortas']
                    b['cols'] = [col(r, i, subs[i] if i < 3 else r['periodos'][i]['rotulo'],
                                     sub=r['periodos'][i]['rotulo']) for i in range(len(r['periodos']))]
                elif tipo == 'tch':
                    tahs = [a for a in por_tipo.get('tah', []) if id(a) not in usados]
                    cols = []
                    for a in tahs[:1]:
                        usados.add(id(a)); b['tabs'].insert(0, a)
                        cols.append(col(a, 0, 'TAH (ton.ha⁻¹)', sub='m'))
                        cols.append(col(a, 0, 'TAH (ton.ha⁻¹)', sub='IR (%)', ir=True))
                    cols.append(col(r, 0, 'TCH (ton.ha⁻¹)', sub='m'))
                    cols.append(col(r, 0, 'TCH (ton.ha⁻¹)', sub='IR (%)', ir=True))
                    b['cols'] = cols
                    b['ir'] = True
                elif tipo == 'atr':
                    cols = [col(r, 0, 'ATR', sub='(Kg.ton⁻¹)')]
                    for t2, g, s in (('brix', 'ºBRIX', '%'), ('pol', 'POL', '%')):
                        for a in por_tipo.get(t2, []):
                            if id(a) not in usados:
                                usados.add(id(a)); b['tabs'].append(a)
                                cols.append(col(a, 0, g, sub=s))
                    b['cols'] = cols
                    b['qual'] = True
                elif tipo == 'praga' or (r.get('tem_efic') and tipo == 'outra'):
                    b['tipo'] = 'praga'; b['secao'] = 'pragas'
                    g = re.sub(r'\s+', ' ', r['variavel']).strip()
                    g = g[:1].upper() + g[1:]
                    b['nome'] = g[:1].lower() + g[1:]
                    cols = []
                    for i in range(len(r['periodos'])):
                        c = col(r, i, g); c['sub3'] = 'm'
                        cols.append(c)
                        if r.get('tem_efic') and r['periodos'][i]['dias']:
                            cols.append(col_e(r, i, g))
                    b['cols'] = cols
                    b['abbott'] = r.get('tem_efic')
                elif tipo in ('solo', 'foliar'):
                    vals = [x for l in r['linhas'] for x in l['vals'] if x]
                    if vals and all(x['v'] == 0 for x in vals):
                        self.pend(f'Tabela "{r["variavel"]}" do Caderno está zerada (sem dados lançados); '
                                  f'não entrou no relatório.')
                        continue
                    b['cols'] = [col(r, i, r['variavel']) for i in range(len(r['periodos']))]
                elif tipo == 'severidade':
                    g = v['titulo']
                    b['cols'] = com_abbott(r, [col(r, i, g) for i in range(len(r['periodos']))], g)
                else:
                    g = v['titulo'] or r['variavel']
                    b['cols'] = [col(r, i, g) for i in range(len(r['periodos']))]
                blocos.append(b)
        # TAH / Brix / Pol soltos (sem TCH/ATR)
        for tipo in ['tah', 'brix', 'pol', 'aacpd']:
            for r in por_tipo.get(tipo, []):
                if id(r) not in usados:
                    usados.add(id(r))
                    v = VAR[tipo]
                    blocos.append({'tipo': tipo, 'secao': v['secao'], 'tabs': [r],
                                   'cols': [col(r, i, v['titulo']) for i in range(len(r['periodos']))]})
        self.blocos = blocos

    # ------------------------------------------------------------------
    def periodos_avaliacao(self):
        vistos = OrderedDict()
        for r in self.c['resultados']:
            if r.get('tipo') in ('solo', 'foliar'):
                vals = [x for l in r['linhas'] for x in l['vals'] if x]
                if vals and all(x['v'] == 0 for x in vals):
                    continue
            for p in r['periodos']:
                if p['data']:
                    k = (p['data'], p['rotulo'])
                    vistos.setdefault(k, p)
        lst = sorted(vistos.values(), key=lambda p: (pdata(p['data']) or dt.date.max, p['dias'] or 0))
        # remove duplicatas de mesma data (fica o 1º rótulo)
        out, datas = [], set()
        for p in lst:
            if p['data'] in datas:
                continue
            datas.add(p['data']); out.append(p)
        return out

    def sufixos_usados(self, cols=None):
        sfx = []
        src = cols if cols is not None else [{'per': p} for r in self.c['resultados'] for p in r['periodos']]
        for c in src:
            s = c['per'].get('sufixo')
            if s and s not in sfx and c['per'].get('dias'):
                sfx.append(s)
        return sfx


# =====================================================================
# Textos automáticos (discussão)
# =====================================================================
def letras_distintas(col, trats):
    ls = {col['vals'][t]['letra'] for t in trats if col['vals'].get(t) and col['vals'][t]['letra']}
    return len(ls) > 1


def melhor(col, trats, menor):
    vs = [(col['vals'][t]['v'], t) for t in trats if col['vals'].get(t)]
    if not vs:
        return None
    return (min if menor else max)(vs)[1]


def grupo_superior(col, trats, menor):
    """Tratamentos do grupo estatístico de melhor desempenho."""
    b = melhor(col, trats, menor)
    if b is None:
        return []
    L = col['vals'][b]['letra']
    return [t for t in trats if col['vals'].get(t) and col['vals'][t]['letra'] == L]


def faixa(cols, trats):
    vs = [c['vals'][t]['v'] for c in cols for t in trats if c['vals'].get(t)]
    return (min(vs), max(vs)) if vs else (None, None)


def casas(col):
    for v in col['vals'].values():
        if v and ',' in v['txt']:
            return len(v['txt'].split(',')[1])
    return 0 if all(v and ',' not in v['txt'] for v in col['vals'].values() if v) else 1


def nome_no_texto(n):
    """Nome da variável de praga como aparece no meio da frase ('Tocos Atacados (%) de Gorgulho' → 'tocos atacados de Gorgulho')."""
    a, sep, alvo = (n or '').partition(' de ')
    a = re.sub(r'\s*\(%\)', '', a).lower()
    a = re.sub(r'^f[oó]rmulas biol[oó]gicas', 'formas biológicas', a)
    return a + sep + alvo


def variar(E, chave, *opcoes):
    """Escolhe uma redação equivalente conforme o nº do ensaio: o mesmo ensaio sai sempre igual, ensaios vizinhos não."""
    n = int((re.match(r'\s*(\d+)', E.c.get('mapa', '') or '') or [0, '0'])[1])
    return opcoes[(n + sum(map(ord, chave))) % len(opcoes)]


def texto_densidade(E):
    """Perfilhos por hectare: média de todos os tratamentos na 1ª contagem × metros lineares de um hectare (Leandro, 23/12/2026).

    Em cana soca não se informa data de plantio nem distância entre plantas.
    """
    col = next((c for b in E.blocos if b['tipo'] == 'perfilhos' for c in b['cols']), None)
    vs = [round(v['v'], 1) for v in col['vals'].values() if v] if col else []
    if not vs:
        return ''
    media = round(sum(vs) / len(vs) + 1e-9, 1)
    metros = 10000 / num_br(ESPACAMENTO)
    epoca = 'Na avaliação prévia' if col['sub'] == 'Prévia' else f'Aos {col["sub"]}'
    return (f' ({fmt_int_br(int(metros))},{int(metros * 10 + 1e-6) % 10} metros lineares por hectare). {epoca}, a densidade média foi de aproximadamente '
            f'{fmt_int_br(round(media * metros, -2))} perfilhos por hectare, estimada a partir da média de {fmt(media, 1)} perfilhos por metro')


def interpretar(E, b, cols, trats, sig_cols):
    """Parágrafo de interpretação de perfilhos, altura e diâmetro, só com o que as médias do ensaio sustentam."""
    tipo, out = b['tipo'], []
    med = [sum(c['vals'][t]['v'] for t in trats if c['vals'].get(t)) / max(1, sum(1 for t in trats if c['vals'].get(t)))
           for c in cols]
    previa = next((c for c in cols if c['sub'] == 'Prévia'), None)
    primeiro = next((x for x in E.blocos if any(c['sub'] == 'Prévia' for c in x['cols'])), None)
    if previa and previa not in sig_cols and b is primeiro:  # uma vez por laudo
        out.append(variar(E, tipo + 'previa',
                          'A semelhança entre os tratamentos na avaliação prévia indica homogeneidade das parcelas antes do '
                          'início das aplicações, assegurando que eventuais diferenças posteriores decorram dos manejos.',
                          'Anteriormente ao início das aplicações, as plantas estavam submetidas às mesmas condições de '
                          'desenvolvimento, visto que não houve diferença estatística entre as parcelas na avaliação prévia.'))
    if len(med) < 2:
        return out
    if tipo == 'perfilhos':
        pico = med.index(max(med))
        if sig_cols and cols[-1] not in sig_cols:
            out.append(variar(E, 'perf1',
                              'As diferenças foram pontuais e não persistiram até a última avaliação, o que sugere que a variável '
                              'foi pouco influenciada pelos manejos ao longo do ciclo.',
                              'As diferenças entre os tratamentos não se mantiveram até o final das avaliações, sugerindo uniformização da quantidade de '
                              'perfilhos entre as parcelas com o avanço do ciclo.'))
        if pico < len(med) - 1 and med[-1] < 0.9 * med[pico]:
            out.append(variar(E, 'perf2',
                              f'A redução do número de perfilhos após {cols[pico]["sub"]} é atribuída ao processo de '
                              'autodesbaste da cultura (mortalidade natural de perfilhos), que ocorre à medida que o dossel se '
                              'fecha e se intensifica a competição por água, luz e nutrientes.',
                              f'Após o pico de perfilhamento ({cols[pico]["sub"]}), a população tende a convergir para um ponto '
                              'de equilíbrio, em razão da competição intraespecífica por água, luz e nutrientes e da '
                              'mortalidade natural de perfilhos.')
                       if cols[pico]['sub'] != 'Prévia' else
                       'A redução do número de perfilhos ao longo das avaliações é atribuída ao processo de autodesbaste da '
                       'cultura (mortalidade natural de perfilhos), intensificado pela competição por água, luz e nutrientes.')
    elif tipo == 'altura' and all(y > x for x, y in zip(med, med[1:])):
        out.append(variar(E, 'alt',
                          f'Verifica-se um aumento progressivo das médias com o passar do tempo (de {fmt(med[0])} para '
                          f'{fmt(med[-1])} cm), o que evidencia um crescimento vegetativo contínuo da cultura nas parcelas.',
                          f'A cana-de-açúcar manteve seu crescimento vegetativo ao longo do tempo, com a altura média '
                          f'evoluindo de {fmt(med[0])} para {fmt(med[-1])} cm entre a primeira e a última avaliação.'))
    return out


def origem_tah(E):
    """De onde veio a diferença de açúcar por área (TAH = TCH x ATR) do melhor tratamento em relação ao de referência:
    (tratamento, ganho de TAH %, de TCH %, de ATR %) ou None quando faltam dados, o ganho é pequeno ou os números não fecham."""
    T1, achados = E.t_test, {}
    for b in E.blocos:
        if b['tipo'] not in ('tch', 'atr'):
            continue
        for c in b['cols']:
            nome = 'ATR' if b['tipo'] == 'atr' and c['grupo'] == 'ATR' else ('TAH' if 'TAH' in c['grupo'] else 'TCH') if b['tipo'] == 'tch' else None
            if nome and not c['ir'] and not c.get('e'):
                achados.setdefault(nome, []).append(c)
    if set(achados) != {'TAH', 'TCH', 'ATR'} or any(len(v) != 1 for v in achados.values()):
        return None  # várias épocas de colheita: a conta teria de ser feita época a época
    tah, tch, atr = (achados[n][0]['vals'] for n in ('TAH', 'TCH', 'ATR'))
    trats = [t for t in E.T if all(v.get(t) and v[t]['v'] > 0 for v in (tah, tch, atr))]
    if T1 not in trats:
        return None
    m = max(trats, key=lambda t: tah[t]['v'])
    g = [(v[m]['v'] / v[T1]['v'] - 1) * 100 for v in (tah, tch, atr)]
    if m == T1 or g[0] < 2 or abs((1 + g[1] / 100) * (1 + g[2] / 100) - 1 - g[0] / 100) > 0.02:
        return None
    return (m, *g)


def texto_origem_tah(E):
    o = origem_tah(E)
    if not o:
        return None
    t, _, col, atr = o
    tah = next(c for b in E.blocos if b['tipo'] == 'tch' for c in b['cols'] if 'TAH' in c['grupo'] and not c['ir'])
    difere = not set(tah['vals'][t]['letra'] or '') & set(tah['vals'][E.t_test]['letra'] or '') and tah['vals'][t]['letra']
    qual = 'a variação' if difere else 'a variação numérica'
    var = lambda x: f'{"+" if x >= 0 else "−"}{fmt(abs(x), CASAS_IR)}%'  # noqa: E731
    onde = ('principalmente à qualidade da matéria-prima, e não ao aumento da produção de colmos' if atr > 2 * max(col, 0) else
            'principalmente à maior produção de colmos, e não à concentração de açúcar' if col > 2 * max(atr, 0) else
            'tanto à produção de colmos quanto à qualidade da matéria-prima')
    return (f'Como o rendimento de açúcar resulta do produto entre TCH e ATR, {qual} de TAH em T{t} esteve associada {onde} '
            f'(TCH: {var(col)}; ATR: {var(atr)}, em relação a T{E.t_test}).')


def texto_bloco(E, b, ntab):
    """Gera 1-3 parágrafos de discussão para um bloco de resultados."""
    trats = list(E.T.keys())
    T1 = E.t_test
    tipo = b['tipo']
    v = VAR[tipo]
    menor = v['menor_melhor']
    cols = [c for c in b['cols'] if not c['ir'] and not c.get('e')]
    ecols = [c for c in b['cols'] if c.get('e')]
    u = v['unid']
    ref = f'(Tabela {ntab})'
    testem = f'testemunha ({E.ref_trat(T1)[1:-1] if False else "T1 – " + E.nome_trat(T1)})'
    pars = []
    o_t1, ao_t1, do_t1, no_t1 = (('a testemunha', 'à testemunha', 'da testemunha', 'na testemunha') if E.test_absoluta else
                                 ('o padrão', 'ao padrão', 'do padrão', 'no padrão'))

    def fv(x, c):
        return fmt(x, casas(c))

    if tipo in ('tch',):
        # componentes de produtividade
        partes = []
        for c in cols:
            nome = 'TAH' if 'TAH' in c['grupo'] else 'TCH'
            sig = letras_distintas(c, trats)
            b_ = melhor(c, trats, False)
            m = c['media']['txt'] if c['media'] else ''
            vb = c['vals'][b_]['v']; v1 = c['vals'][T1]['v']
            inc = (vb / v1 - 1) * 100 if v1 else 0
            if sig:
                sup = grupo_superior(c, trats, False)
                partes.append(f'Para {nome}, houve diferença significativa entre os tratamentos, com destaque para '
                              f'{lista_pt(["T" + str(t) for t in sup])}, que compuseram o grupo de maior rendimento. '
                              f'O maior valor absoluto foi obtido por {E.ref_trat(b_)}, com {fv(vb, c)} ton.ha⁻¹, '
                              f'{fmt(inc, CASAS_IR)}% acima {do_t1} (T{T1}).')
            else:
                acima = [t for t in trats if t != T1 and c['vals'][t]['v'] > v1]
                quanto = f'{fmt(inc, CASAS_IR)}% ({fv(vb, c)} ton.ha⁻¹)'
                abre = variar(E, nome,
                              f'O rendimento de {"açúcar" if nome == "TAH" else "colmos"} ({nome}) não foi influenciado de '
                              f'forma estatística pelos tratamentos, com média geral de {m} ton.ha⁻¹.',
                              f'Para {nome}, os tratamentos foram estatisticamente semelhantes entre si, com média geral '
                              f'de {m} ton.ha⁻¹.')
                partes.append(abre + ' ' + variar(
                    E, nome + 'n',
                    f'Ainda assim, em termos numéricos, {ext(len(acima))} '
                    f'{"tratamento superou" if len(acima) == 1 else "tratamentos superaram"} {o_t1} (T{T1}), '
                    f'com destaque para {E.ref_trat(b_)}, que proporcionou incremento de {quanto}.',
                    f'Contudo, vale destacar a tendência numérica favorável a {E.ref_trat(b_)}, com incremento de {quanto} '
                    f'em relação {ao_t1} (T{T1}).') if b_ != T1 and inc >= 1 else
                              abre + f' Os valores foram praticamente iguais entre si, com ganho máximo de {quanto} em relação {ao_t1} (T{T1}).'
                              if b_ != T1 else
                              f'Para {nome}, os tratamentos foram estatisticamente semelhantes entre si, com média geral '
                              f'de {m} ton.ha⁻¹, sendo o maior valor absoluto observado {no_t1} (T{T1}).')
        pars.append(' '.join(partes) + f' Os incrementos relativos (IR) em relação {ao_t1} estão apresentados na Tabela {ntab}.')
        if x := texto_origem_tah(E):
            pars.append(x)
        return pars

    if tipo == 'atr':
        sigs = [c for c in cols if letras_distintas(c, trats)]
        desc = []
        for c in cols:
            mn, mx = faixa([c], trats)
            nm = c['grupo']
            un = ' Kg.ton⁻¹' if nm == 'ATR' else ('%' if nm == 'POL' else '')
            desc.append(f'{"ºBrix" if nm == "ºBRIX" else nm} de {fv(mn, c)}{un} a {fv(mx, c)}{un}')
        pars.append(variar(E, 'atr',
                           'Dos parâmetros disponíveis para a avaliação da qualidade da matéria-prima, o açúcar total '
                           'recuperável (ATR) é considerado um dos mais importantes, pois é a partir dele que as unidades '
                           'industriais estimam a qualidade dos colmos e determinam o preço pago aos produtores.',
                           'Os atributos de qualidade da matéria-prima são determinantes para a indústria canavieira, visto que '
                           'definem os rendimentos em açúcar e álcool, com destaque para o açúcar total recuperável (ATR), que '
                           'está diretamente relacionado à remuneração dos colmos colhidos.'))
        if not sigs:
            pars.append(f'Os colmos de cana-de-açúcar apresentaram atributos tecnológicos estatisticamente semelhantes, '
                        f'não havendo diferença entre os tratamentos para os parâmetros de qualidade da matéria-prima {ref}. '
                        f'De acordo com as análises realizadas, obteve-se {lista_pt(desc)}.')
        else:
            frases = []
            for c in sigs:
                sup = grupo_superior(c, trats, False)
                frases.append(f'para {"ºBrix" if c["grupo"] == "ºBRIX" else c["grupo"]}, os maiores valores foram observados em '
                              f'{lista_pt([E.ref_trat(t) for t in sup])}')
            pars.append(f'Houve diferença significativa entre os tratamentos para '
                        f'{lista_pt([("ºBrix" if c["grupo"] == "ºBRIX" else c["grupo"]) for c in sigs])} {ref}: '
                        + '; '.join(frases) + f'. Os valores obtidos variaram de: {lista_pt(desc)}.')
        c0 = cols[0]
        b_ = melhor(c0, trats, False)
        if b_ != T1 and c0['vals'][b_]['v'] == c0['vals'][T1]['v']:
            pars.append(f'O maior valor de ATR ({c0["vals"][T1]["txt"]} Kg.ton⁻¹) foi alcançado tanto por {E.ref_trat(b_)} quanto '
                        f'{"pela testemunha" if E.test_absoluta else "pelo padrão"} (T{T1}).')
        elif b_ != T1:
            pars.append(f'O maior valor absoluto de ATR foi alcançado por {E.ref_trat(b_)}, com '
                        f'{c0["vals"][b_]["txt"]} Kg.ton⁻¹, frente a {c0["vals"][T1]["txt"]} Kg.ton⁻¹ {do_t1} (T{T1}).')
        else:
            pars.append(f'O maior valor absoluto de ATR foi observado {no_t1} (T{T1}), com {c0["vals"][T1]["txt"]} Kg.ton⁻¹.')
        if c0['grupo'] == 'ATR' and faixa([c0], trats)[0] > 145:
            pars[-1] += (' Todos os tratamentos alcançaram teores acima do padrão mínimo exigido pelas indústrias '
                         '(135-145 Kg.ton⁻¹), o que indica bom aproveitamento industrial da matéria-prima.')
        return pars

    if tipo == 'sintomas':
        sad = cols[0]
        mn, mx = faixa([sad], trats)
        sig = letras_distintas(sad, trats)
        if sig:
            sup = grupo_superior(sad, trats, False)
            pars.append(f'Na avaliação de estado sintomático, a maioria das plantas foi classificada como sadia '
                        f'({fv(mn, sad)}% a {fv(mx, sad)}%). Os tratamentos {lista_pt(["T" + str(t) for t in sup])} '
                        f'apresentaram os maiores percentuais de plantas assintomáticas, sendo superiores estatisticamente '
                        f'aos demais {ref}.')
        else:
            pars.append(f'Na avaliação de estado sintomático, o percentual de plantas sadias variou de {fv(mn, sad)}% a '
                        f'{fv(mx, sad)}%, sem diferença significativa entre os tratamentos {ref}.')
        if len(cols) >= 3:
            d_, m_ = cols[1], cols[2]
            a1, a2 = faixa([d_], trats); b1, b2 = faixa([m_], trats)
            s2 = letras_distintas(d_, trats) or letras_distintas(m_, trats)
            pars.append(f'O percentual de plantas doentes variou de {fv(a1, d_)}% a {fv(a2, d_)}% e o de plantas mortas de '
                        f'{fv(b1, m_)}% a {fv(b2, m_)}%, '
                        + ('com diferenças significativas entre os tratamentos.' if s2 else
                           'sendo as quantidades estatisticamente semelhantes entre os tratamentos.'))
        return pars

    # ---- variáveis com várias épocas (perfilhos, altura, diâmetro, severidade, incidência...) ----
    cols_t = [c for c in cols if c['sub'] != 'AACPD']
    aacpd = [c for c in cols if c['sub'] == 'AACPD']
    sig_cols = [c for c in cols_t if letras_distintas(c, trats)]
    mn, mx = faixa(cols_t, trats)
    nome = v['nome'] if tipo != 'incidencia' else f'incidência de {b.get("alvo", "")}'.strip()
    if tipo in ('outra', 'praga'):
        nome = nome_no_texto(b.get('nome') or cols[0]['grupo'])
    uu = f' {u}' if u and u != '%' else ('%' if u == '%' else '')
    if not sig_cols:
        if len(cols_t) > 1:
            ep = f'{cols_t[0]["sub"]} a {cols_t[-1]["sub"]}'
            vals = f'médias variando de {fv(mn, cols_t[0])}{uu} a {fv(mx, cols_t[0])}{uu}'
            pars.append(variar(E, tipo,
                               f'Nas condições em que o experimento foi conduzido, não houve diferença significativa entre os '
                               f'tratamentos para {nome} em nenhuma das avaliações realizadas ({ep}), com {vals} {ref}.',
                               f'Durante todo o período de avaliações ({ep}), os tratamentos foram estatisticamente semelhantes '
                               f'entre si para {nome}, com {vals} {ref}.',
                               f'De acordo com a Tabela {ntab}, não foram detectadas diferenças significativas entre os '
                               f'tratamentos para {nome} ({ep}), com {vals}.'))
        else:
            pars.append(f'Não houve diferença significativa entre os tratamentos para {nome}, com médias variando de '
                        f'{fv(mn, cols_t[0])}{uu} a {fv(mx, cols_t[0])}{uu} {ref}.')
    else:
        epocas = [c['sub'] for c in sig_cols]
        fr = []
        for c in sig_cols:
            sup = grupo_superior(c, trats, menor)
            fr.append(f'aos {c["sub"]}, {"os menores valores foram" if menor else "os melhores desempenhos foram"} '
                      f'observados em {lista_pt(["T" + str(t) for t in sup])}' if c['sub'] != 'Prévia' else
                      f'na prévia, {lista_pt(["T" + str(t) for t in sup])} formaram o grupo de '
                      f'{"menores" if menor else "maiores"} valores')
        pars.append(f'Foram observadas diferenças significativas entre os tratamentos para {nome} '
                    f'{"na avaliação" if len(epocas) == 1 else "nas avaliações"} '
                    f'{lista_pt([("realizada na prévia" if e == "Prévia" else e) for e in epocas])} {ref}. '
                    + (lambda z: z[:1].upper() + z[1:])('; '.join(fr)) + '.'
                    + (f' Nas demais avaliações, os tratamentos foram estatisticamente semelhantes entre si.'
                       if len(sig_cols) < len(cols_t) else ''))
    if tipo in ('perfilhos', 'altura', 'diametro'):
        pars += [' '.join(x)] if (x := interpretar(E, b, cols_t, trats, sig_cols)) else []
    # última avaliação
    ult = cols_t[-1]
    b_ = melhor(ult, trats, menor)
    v1 = ult['vals'][T1]['v'] if ult['vals'].get(T1) else None
    if b_ is not None and v1:
        vb = ult['vals'][b_]['v']
        dif = (vb / v1 - 1) * 100
        if b_ != T1:
            if menor:
                pars.append(f'Ao final das avaliações ({ult["sub"]}), {E.ref_trat(b_)} apresentou o menor valor absoluto '
                            f'({fv(vb, ult)}{uu}), {fmt(abs(dif), CASAS_IR)}% inferior ao observado {no_t1} (T{T1} = {fv(v1, ult)}{uu}).')
            else:
                outros = [t for t in trats if t != T1 and ult['vals'].get(t) and ult['vals'][t]['v'] > v1]
                if outros and round(dif, 1) > 0:
                    pars.append(f'Ao final das avaliações ({ult["sub"]}), {ext(len(outros))} '
                                f'{"tratamento superou" if len(outros) == 1 else "tratamentos superaram"} numericamente '
                                f'{o_t1} (T{T1}), sendo o maior valor absoluto obtido por {E.ref_trat(b_)}, com '
                                f'{fv(vb, ult)}{uu}, incremento de {fmt(dif, CASAS_IR)}% em relação a T{T1}.')
                else:
                    pars.append(f'Ao final das avaliações ({ult["sub"]}), os valores foram praticamente iguais entre os '
                                f'tratamentos, sem superioridade numérica relevante em relação {ao_t1} (T{T1} = '
                                f'{fv(v1, ult)}{uu}).')
        else:
            pars.append(f'Ao final das avaliações ({ult["sub"]}), o {"menor" if menor else "maior"} valor absoluto foi '
                        f'observado {no_t1} (T{T1}), com {fv(v1, ult)}{uu}.')
    ecols_ok = [c for c in ecols if any((c['vals'].get(t) or 0) > 0 for t in trats)]
    if ecols_ok:
        ue = ecols_ok[-1]
        efs = {t: ue['vals'][t] for t in trats if t != T1 and ue['vals'].get(t) is not None}
        if efs:
            bt = max(efs, key=efs.get)
            mx = max(efs.values())
            if mx > 0 and len(efs) > 1 and sorted(efs.values())[-2] <= 0:
                pars.append(f'Considerando a eficiência de controle calculada por Abbott (1925), apenas {E.ref_trat(bt)} '
                            f'apresentou eficiência aos {ue["sub"]} ({fmt(mx)}%) {ref}.')
            elif min(efs.values()) == mx:
                pars.append(f'Considerando a eficiência de controle calculada por Abbott (1925), todos os tratamentos '
                            f'atingiram {fmt(mx)}% aos {ue["sub"]} {ref}.')
            else:
                pars.append(f'Considerando a eficiência de controle calculada por Abbott (1925), {E.ref_trat(bt)} obteve o maior '
                            f'percentual aos {ue["sub"]} ({fmt(mx)}%), enquanto os demais tratamentos variaram de '
                            f'{fmt(min(efs.values()))}% a {fmt(sorted(efs.values())[-2] if len(efs) > 1 else mx)}% {ref}.')
        medias = {t: sum(c['vals'][t] or 0 for c in ecols_ok) / len(ecols_ok) for t in trats if t != T1}
        if medias and max(medias.values()) > 0:
            bt = max(medias, key=medias.get)
            pars.append(f'Na média de todas as avaliações, a maior eficiência foi alcançada por {E.ref_trat(bt)}, '
                        f'com {fmt(medias[bt])}% de controle.')
    for c in aacpd:
        sig = letras_distintas(c, trats)
        v1 = c['vals'][T1]['v']
        efs = {t: (1 - c['vals'][t]['v'] / v1) * 100 for t in trats if t != T1 and c['vals'].get(t)}
        if sig:
            sup = grupo_superior(c, trats, True)
            pars.append(f'Para a AACPD, {lista_pt(["T" + str(t) for t in sup])} apresentaram os menores valores, '
                        f'diferindo significativamente {do_t1} (T{T1} = {c["vals"][T1]["txt"]}), com reduções de '
                        f'{fmt(min(efs[t] for t in sup if t in efs))}% a {fmt(max(efs[t] for t in sup if t in efs))}% {ref}.'
                        if any(t in efs for t in sup) else
                        f'Para a AACPD, houve diferença significativa entre os tratamentos {ref}.')
        else:
            pars.append(f'Para a AACPD, não houve diferença significativa entre os tratamentos {ref}.')
    return pars


# =====================================================================
# Montagem do relatório
# =====================================================================
def carregar_json(nome):
    p = os.path.join(AQUI, nome)
    return json.load(open(p, encoding='utf8')) if os.path.exists(p) else {}


def tipo_ensaio(E):
    txt = (E.c.get('titulo_caderno', '') + ' ' + E.c.get('mapa', '') + ' ' +
           ' '.join(E.c['protocolo'].values())).upper()
    tipos = [b['tipo'] for b in E.blocos]
    if re.search(r'HERBIC|DANINHA|FITOTOX|MATOCOMP', txt + ' '.join(r['variavel'] for r in E.c['resultados']).upper()):
        return 'herbicida'
    if 'praga' in tipos or 'INSETIC' in txt:
        return 'inseticida'
    if 'FUNGIC' in txt or 'severidade' in tipos or 'incidencia' in tipos:
        return 'fungicida'
    if re.search(r'MATURA', txt):
        return 'maturador'
    if 'BIOEST' in txt:
        return 'bioestimulante'
    if 'BIOL' in txt or 'MICROB' in txt:
        return 'biologico'
    if any(re.search(r'\d+-\d+-\d+|KCL|UREIA|FERTIL', p['produto'].upper()) for p in E.produtos) or 'FERTIL' in txt:
        return 'fertilizante'
    return 'bioestimulante'


FINALIDADE = {
    'fungicida': 'o controle de doenças e a melhoria do desempenho produtivo',
    'bioestimulante': 'a melhoria do desenvolvimento, performance produtiva e qualidade tecnológica',
    'biologico': 'a melhoria do desenvolvimento, performance produtiva e qualidade',
    'fertilizante': 'a melhoria do desenvolvimento, performance produtiva e qualidade tecnológica',
    'inseticida': 'o controle de pragas e a manutenção do desempenho produtivo',
    'herbicida': 'o controle de plantas daninhas, a seletividade e a manutenção do desempenho produtivo',
    'maturador': 'a maturação dos colmos e a melhoria da qualidade tecnológica e do desempenho produtivo',
}


PALAVRAS_TIPO = {
    'fungicida': ['FUNGIC', 'DOENÇ'], 'inseticida': ['INSETIC', 'BROCA', 'BICUDO', 'CIGARRINHA', 'SPHENOPH', 'PRAGA'],
    'nematicida': ['NEMAT'], 'bioestimulante': ['BIOESTIM'], 'biologico': ['MICROBIOL', 'BIOLÓG', 'INOCULANTE'],
    'fertilizante': ['ADUBA', 'FERTILIZ', 'NUTRI'], 'organico': ['ORGÂNIC', 'ORGANIC', 'COMPOSTO'],
    'maturador': ['MATURA'], 'herbicida': ['HERBIC', 'DANINHA', 'TIRIRICA', 'MUCUNA', 'MAMONA'], 'azospirillum': ['AZOSPIRILLUM', 'NITROGENAD'],
}


def escolher_texto_base(E, tipo):
    """Escolhe, na biblioteca de relatórios anteriores, o ensaio mais parecido (produtos em comum e tema)."""
    bib = carregar_json('biblioteca_textos.json') or []
    if not bib:
        return None
    meus = {re.sub(r'[^A-Z0-9]', '', p['produto'].upper()) for p in E.produtos}
    meus_teste = {re.sub(r'[^A-Z0-9]', '', p.upper()) for p in E.produtos_teste}
    txt = (E.c.get('titulo_caderno', '') + ' ' + E.c.get('mapa', '') + ' ' +
           ' '.join(r['variavel'] for r in E.c['resultados'])).upper()
    foco = txt + ' ' + ' '.join(f'{p["produto"]} {p.get("ia", "")}' for p in E.produtos).upper()
    temas = {k for k, ws in PALAVRAS_TIPO.items() if any(w in txt for w in ws)} | {tipo}
    melhor, best = None, 0
    for r in bib:
        if not r.get('introducao'):
            continue
        ch = set(r.get('chaves', []))
        sc = 3 * len(ch & meus_teste) + len(ch & meus)
        rt = r['titulo'].upper()
        # introdução sobre bactéria fixadora só serve a ensaio com esse tipo de produto, não a qualquer adubação
        if 'AZOSPIRILLUM' in rt and not re.search(r'AZOSPIRILLUM|AZOKOP|INOCULANTE|DIAZOTR', foco):
            continue
        sc += 2 * sum(1 for k in temas if any(w in rt for w in PALAVRAS_TIPO.get(k, [])))
        if sc > best:
            melhor, best = r, sc
    return melhor if best >= 2 else None


def referencias_recentes(E, tipo, n=6):
    """Artigos recentes conferidos (referencias_recentes.json) para o ensaio: primeiro os do tema, com preferência aos que
    tratam do mesmo alvo ou insumo ('exige'), aos feitos no Brasil e aos mais novos. Os do tema 'geral' (irrigação, solo,
    variedades etc.) entram depois, e só quando o assunto está no título ou nos tratamentos."""
    lib = carregar_json('referencias_recentes.json') or []
    foco = ' '.join([E.c.get('titulo_caderno', ''), E.c.get('mapa', ''),
                     *(f'{p["produto"]} {p.get("ia", "")}' for p in E.produtos)]).upper()
    txt = ' '.join([foco, *E.c['protocolo'].values(), *(r['variavel'] for r in E.c['resultados'])]).upper()
    # fórmula NPK com potássio (16-16-16, mas não 07-36-00) conta como adubação potássica
    if any(int(k) for k in re.findall(r'(?<![\d-])\d{1,2}-\d{1,2}-(\d{1,2})(?![\d-])', foco)):
        txt += ' POTASSIO'
    ok = []
    for r in lib:
        if tipo in r['temas']:
            if not r['exige'] or any(w in txt for w in r['exige']):
                ok.append((0, r))
        elif 'geral' in r['temas'] and tipo != 'fenotipagem' and any(w in foco for w in r['exige']):
            ok.append((1, r))
    # os lidos por inteiro vêm antes: resumo às vezes afirma mais do que as tabelas do artigo mostram
    ok.sort(key=lambda x: (x[0], 'íntegra' not in x[1]['estudo'], not x[1]['exige'], not x[1].get('brasil', True),
                           -int(re.search(r'\d{4}', x[1]['citacao'])[0])))
    sel = [dict(r) for _, r in ok[:n]]
    for r in sel:  # 2026a/2026b só quando os dois artigos podem aparecer no mesmo laudo
        c = r['citacao']
        if c[-1].isalpha() and not any(o is not r and o['citacao'][:len(c) - 1] == c[:-1] for o in sel):
            r['frase'] = r['frase'].replace(c, c[:-1])
            r['abnt'] = r['abnt'].replace(f', {c[-5:]}. DOI', f', {c[-5:-1]}. DOI')
            r['citacao'] = c[:-1]
    return sel


def produto_ficha(E, p, lib):
    key = re.sub(r'[^A-Z0-9]', '', p['produto'].upper())
    cand = [k for k in lib if k == key or k.startswith(key) or key.startswith(k)]
    if cand:
        f = dict(lib[cand[0]]['campos'])
        return lib[cand[0]]['nome'], f
    form = {'WG': 'Grânulos Dispersíveis em Água (WG)', 'SC': 'Suspensão Concentrada (SC)', 'EC': 'Concentrado Emulsionável (EC)',
            'SL': 'Concentrado Solúvel (SL)', 'WP': 'Pó Molhável (WP)', 'SE': 'Suspoemulsão (SE)', 'GR': 'Granulado (GR)'}
    ia = p.get('ia', '')
    f = OrderedDict([
        ('Ingrediente ativo', ia if ia and ia != '-' else 'XX'),
        ('Grupo químico', 'XX'),
        ('Classe de uso', 'XX'),
        ('Tipo de Formulação', form.get(p.get('form', ''), p.get('form') if p.get('form') not in ('', '-') else 'XX')),
        ('Concentração', p['conc'] if p.get('conc') not in ('', '-', None) else 'XX'),
        ('Registro MAPA', 'XX'),
        ('Fonte', 'Fonte: XX.'),
    ])
    E.pend(f'Ficha do produto {p["produto"]} incompleta (grupo químico, classe, registro, fonte): marcada com XX.')
    return p['produto'].upper(), f


def gerar(caderno_path, saida, textos=None, data_emissao=None, modelo=None):
    cad = ler_caderno(caderno_path)
    tx = textos or {}
    E = Ensaio(cad, tx)
    leg = ' '.join(r['legenda'] for r in cad['resultados'])
    m_t = re.search(r'teste de ([A-Z][\w-]+(?:-[A-Z]\w+)?) a (\d+)%', leg)
    if tx.get('teste'):
        teste, nivel = tx['teste']
    elif m_t:
        teste, nivel = m_t.group(1), m_t.group(2)
    else:
        teste, nivel = 'XX', 'XX'
        E.pend('O Caderno não informa o teste de médias nem o nível de significância (Scott-Knott 10%? Tukey 5%?): '
               'ficou XX. Informe com --teste "Scott-Knott:10" ou "Tukey:5".')
    E.teste, E.nivel = teste, nivel
    lib = carregar_json('produtos.json')
    lib.update(tx.get('produtos', {}))
    base_txt = carregar_json('textos_base.json')
    empresas = carregar_json('empresas.json')
    tipo = tx.get('tipo') or tipo_ensaio(E)
    D = Doc(modelo or os.path.join(AQUI, 'modelo_base.docx'))
    hoje = data_emissao or dt.date.today()

    # ---------------- dados gerais ----------------
    mun = cad['municipio'] or 'Campo Florido'
    local_cap = f'{mun}, MG'
    ano = hoje.year
    cultura = cad['cultura']
    ciclo = 'cana planta' if 'planta' in cultura.lower() else ('cana soca' if 'soca' in cultura.lower() else 'XX')
    cultivar = cad['cultivar'] or 'XX'
    plantio = cad['data_plantio'] or 'XX/XX/XX'
    nrep = int(cad['n_rep']) if str(cad['n_rep']).isdigit() else None
    ntrat = len(E.T)
    comp = cad['comprimento'] or (cad['tamanho_parcela'].split('X')[0].strip() + ' m' if 'X' in cad['tamanho_parcela'] else 'XX')
    larg = cad['largura'] or (cad['tamanho_parcela'].split('X')[1].strip() if 'X' in cad['tamanho_parcela'] else 'XX')
    cv_ = lambda s: num_br(re.sub(r'[^\d,.]', '', s)) if re.search(r'\d', s or '') else None
    c_m, l_m = cv_(comp), cv_(larg)
    area = c_m * l_m if c_m and l_m else None
    alt = cv_(cad['alt'])
    alt_txt = f'{fmt_int_br(alt)} metros de altitude' if alt else 'XX metros de altitude'
    lat = cad['lat'].replace('S', '').strip() if cad['lat'] else 'XX'
    lon = cad['long'].replace('O', '').replace('W', '').strip() if cad['long'] else 'XX'
    periodos = E.periodos_avaliacao()
    d_ini = E.ap[0]['d'] if E.ap else pdata(cad['data_inicio'])
    d_fim = max((pdata(p['data']) for p in periodos if pdata(p['data'])), default=None)
    if ciclo == 'cana soca' and d_ini and pdata(plantio) and pdata(plantio) >= d_ini:
        # em soqueira o plantio é de safra anterior: o sistema repete aqui a data da instalação do ensaio
        plantio = 'XX/XX/XX'
    T1 = E.t_test
    nome_teste = lista_pt(E.produtos_teste) or 'XX'
    tit_prod = tx.get('produto_destaque') or (E.produtos_teste[0] if len(E.produtos_teste) == 1 else None)

    titulo = tx.get('titulo')
    if not titulo:
        if tipo == 'fungicida':
            titulo = (f'EFICIÊNCIA AGRONÔMICA DA APLICAÇÃO DE {(tit_prod or "DIFERENTES FUNGICIDAS").upper()} PARA O CONTROLE DE '
                      f'DOENÇAS E MELHORIA DO DESEMPENHO PRODUTIVO DA CULTURA DA CANA-DE-AÇÚCAR (Saccharum officinarum L.)')
        elif tipo == 'inseticida':
            alvos = lista_pt([b['nome'] for b in E.blocos if b['tipo'] == 'praga'][:2])
            titulo = (f'EFICIÊNCIA E PRATICABILIDADE AGRONÔMICA DE {(tit_prod or "DIFERENTES INSETICIDAS").upper()} NO CONTROLE '
                      f'DE PRAGAS ({alvos}) NA CULTURA DA CANA-DE-AÇÚCAR (Saccharum officinarum L.)')
        elif tipo == 'herbicida':
            titulo = (f'EFICIÊNCIA AGRONÔMICA DE {(tit_prod or "DIFERENTES HERBICIDAS").upper()} NO CONTROLE DE PLANTAS '
                      f'DANINHAS NA CULTURA DA CANA-DE-AÇÚCAR (Saccharum officinarum L.)')
        elif tipo == 'maturador':
            titulo = (f'EFICIÊNCIA E PRATICABILIDADE AGRONÔMICA DE {(tit_prod or "DIFERENTES PRODUTOS").upper()} NA MATURAÇÃO '
                      f'E MELHORIA DA PERFORMANCE PRODUTIVA DA CULTURA DA CANA-DE-AÇÚCAR (Saccharum officinarum L.)')
        elif tipo == 'fertilizante':
            titulo = (f'EFICIÊNCIA AGRONÔMICA DE {(tit_prod or nome_teste).upper()} NO MANEJO NUTRICIONAL E SEUS EFEITOS '
                      f'SOBRE O DESENVOLVIMENTO, PRODUTIVIDADE E QUALIDADE TECNOLÓGICA DA CULTURA DA CANA-DE-AÇÚCAR '
                      f'(Saccharum officinarum L.)')
        else:
            titulo = (f'EFEITO DA APLICAÇÃO DE {(tit_prod or "PRODUTOS " + tipo.upper() + "S").upper()} SOBRE A MELHORIA DO '
                      f'DESENVOLVIMENTO, PERFORMANCE PRODUTIVA E QUALIDADE TECNOLÓGICA DA CULTURA DA CANA-DE-AÇÚCAR '
                      f'(Saccharum officinarum L.)')
    # empresa
    emp = tx.get('empresa')
    emp_key = tx.get('empresa_chave')
    if not emp:
        alvo = (cad['mapa'] + ' ' + cad['protocolo'].get('Nº DO PROTOCOLO', '')).upper()
        for k, v in empresas.items():
            if k in alvo:
                emp, emp_key = v, k
                break
    if not emp:
        emp = ['XX – NOME DA EMPRESA', 'Endereço: XX', 'CEP: XX – CIDADE/UF', 'Tel.: XX']
        E.pend('Empresa requerente não identificada no Caderno: preencher nome e endereço na capa.')

    # ================= CAPA =================
    import glob
    logo_emp = tx.get('logo_empresa')
    if not logo_emp and emp_key:
        achados = glob.glob(os.path.join(AQUI, 'logos', emp_key + '.*'))
        logo_emp = achados[0] if achados else None
    if not (logo_emp and os.path.exists(logo_emp)):
        E.pend('Logo da empresa requerente não cadastrado (pasta logos/): inserir na capa.')
    n_ens = re.sub(r'\D.*', '', (cad.get('mapa') or '').strip()) or 'XX'
    safra = cad.get('safra') or ano
    if VIS['on']:
        import visual
        visual.aplicar_fonte(D.d)
        visual.numeracao_verde(D.d, cor=VIS['verde'])
        visual.aplicar_cabecalho_rodape(D.d, f'InovaAgro Consultoria e Experimentação Agrícola  |  Ensaio {n_ens}  |  '
                                              f'Safra {safra}  |  {mun}/MG  |  inovaagro@yahoo.com')
        p0 = D.par('RELATÓRIO TÉCNICO DE EFICIÊNCIA E PRATICABILIDADE AGRONÔMICA', estilo='livre', negrito=True, tam=9.5,
                   alin=WD_ALIGN_PARAGRAPH.CENTER, antes=255, depois=14)
        for r in p0.runs:
            r.font.color.rgb = RGBColor(0x8C, 0xC6, 0x3F)
        visual.ancorar(p0.add_run(), visual.fundo_capa(logo_emp), 21.0, 29.7, 0, 0)
        pt = D.par(titulo, estilo='livre', negrito=True, tam=14, alin=WD_ALIGN_PARAGRAPH.CENTER, depois=16)
        pt.paragraph_format.left_indent = Cm(0.8); pt.paragraph_format.right_indent = Cm(0.8)
        pt.paragraph_format.line_spacing = 1.15
        ps = D.par(f'ENSAIO Nº {n_ens}  •  SAFRA {safra}', estilo='livre', negrito=True, tam=12, alin=WD_ALIGN_PARAGRAPH.CENTER)
        for p_ in (pt, ps):
            for r in p_.runs:
                r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        D.quebra_pagina()
        # ficha de identificação (página 2)
        D.par('IDENTIFICAÇÃO DO ESTUDO', estilo='livre', negrito=True, tam=13, depois=14).runs[0].font.color.rgb = \
            RGBColor.from_string(VIS['verde'])
        blocos_id = [
            ('TÍTULO', [titulo]),
            ('INSTITUIÇÃO EXECUTORA', ['**INOVAAGRO CONSULTORIA E EXPERIMENTAÇÃO AGRÍCOLA LTDA.**',
                                       'Rua Agostinho José da Costa, nº 52 – Nainor Alcebíades Ferreira',
                                       'CEP: 38130-000 – Campo Florido/MG',
                                       'Contatos: (34) 99961-9424 – e-mail: inovaagro@yahoo.com']),
            ('EMPRESA REQUERENTE', [f'**{emp[0]}**'] + emp[1:]),
            ('RESPONSÁVEL TÉCNICO', [f'{nome_responsavel(cad.get("responsavel"))}']),
            ('LOCAL E PERÍODO', [f'{mun}/MG – Ensaio nº {n_ens} – Safra {safra}']),
        ]
        for rot_, linhas_ in blocos_id:
            pr = D.par(rot_, estilo='livre', negrito=True, tam=9, antes=10, depois=0)
            pr.runs[0].font.color.rgb = RGBColor.from_string(VIS['verde'])
            for k_, l_ in enumerate(linhas_):
                q = D.par(l_, estilo='livre', tam=10.5, depois=0)
                D.caixa(q)
        D.par(f'Relatório emitido em {mun}, MG em {data_extenso(hoje)}.', estilo='livre', antes=40, tam=10.5,
              alin=WD_ALIGN_PARAGRAPH.CENTER)
        D.quebra_pagina()
    if not VIS['on']:  # capa simples (visual antigo)
        D.par('TÍTULO:', estilo='livre', negrito=True, tam=12, depois=6)
        D.par(titulo, estilo='livre', alin=WD_ALIGN_PARAGRAPH.CENTER, tam=12, depois=18)
        if logo_emp and os.path.exists(logo_emp):
            D.imagem(open(logo_emp, 'rb').read(), largura_cm=6, altura_max_cm=4)
        else:
            D.par('[XX – inserir logo da empresa requerente]', estilo='livre', alin=WD_ALIGN_PARAGRAPH.CENTER, tam=10, depois=10)
        logo = os.path.join(AQUI, 'logos', '_inovaagro_capa.png')
        if os.path.exists(logo):
            D.imagem(open(logo, 'rb').read(), largura_cm=7, altura_max_cm=4)
        D.par('INSTITUIÇÃO:', estilo='livre', negrito=True, antes=18, depois=4)
        D.par('INOVAAGRO CONSULTORIA E EXPERIMENTAÇÃO AGRÍCOLA LTDA.', estilo='livre', negrito=True, depois=6)
        for l in ['Rua Agostinho José da Costa, nº 52 – Nainor Alcebíades Ferreira', 'CEP: 38130-000 – Campo Florido/MG',
                  'Contatos: (34) 99961-9424 – e-mail: inovaagro@yahoo.com']:
            D.par(l, estilo='livre', tam=11, depois=0)
        D.par('EMPRESA REQUERENTE:', estilo='livre', negrito=True, antes=14, depois=4)
        D.par(emp[0], estilo='livre', negrito=True, depois=6)
        for l in emp[1:]:
            D.par(l, estilo='livre', tam=11, depois=0)
        D.par(f'Relatório emitido em {mun}, MG em {data_extenso(hoje)}.', estilo='livre', antes=30,
              alin=WD_ALIGN_PARAGRAPH.CENTER)
        D.quebra_pagina()

    # ================= ÍNDICE =================
    secs_presentes = [s for s in SECOES if any(b['secao'] == s for b in E.blocos)]
    D.par('ÍNDICE', estilo='livre', negrito=True, alin=WD_ALIGN_PARAGRAPH.CENTER, depois=18)
    itens = [(0, '1. INTRODUÇÃO'), (0, '2. OBJETIVOS'), (0, '3. MATERIAL E MÉTODOS')]
    mm = ['Localização do experimento', 'Cultivar, tratos culturais e manutenções fitossanitárias',
          'Área do ensaio e delineamento experimental', 'Descrição dos produtos utilizados', 'Tratamentos utilizados',
          'Aplicação dos produtos', 'Dados climáticos ao longo do estudo', 'Metodologia de avaliação', 'Análise estatística']
    for i, s in enumerate(mm):
        itens.append((1, f'3.{i + 1} {s}'))
    itens.append((0, '4. RESULTADOS E DISCUSSÃO'))
    for i, s in enumerate(secs_presentes):
        itens.append((1, f'4.{i + 1} {SECOES[s]}'))
    fen = tx.get('fenotipagem')  # seção de fenotipagem digital (app Fenotipagem Digital), opcional
    if fen:
        import fenotipagem
        itens.append((1, f'4.{len(secs_presentes) + 1} {fenotipagem.TITULO_SECAO}'))
    for k, sx in enumerate(tx.get('secoes_extra', [])):  # subseções extras de resultados (ex.: análises complementares)
        itens.append((1, f'4.{len(secs_presentes) + (2 if fen else 1) + k} {sx["titulo"]}'))
    itens += [(0, '5. CONCLUSÕES'), (0, '6. REFERÊNCIAS BIBLIOGRÁFICAS'), (1, TITULO_ANEXO_1), (1, TITULO_ANEXO_2)]
    D.sumario(itens)
    D.iniciar_corpo()

    # ================= RESUMO =================
    trats_txt = '; '.join(
        f'T{t}- {E.nome_trat(t)}' + (f' ({d["dose"]})' if d['dose'] != '-' else '') for t, d in E.T.items())
    trats_txt = re.sub(r'; (T\d+- [^;]*)$', r' e \1', trats_txt)
    aval = lista_pt([VAR[b['tipo']]['nome'] or b['cols'][0]['grupo'].lower() for b in E.blocos
                     if b['tipo'] not in ('aacpd',)] +
                    (['ºBrix'] if any(c['grupo'] == 'ºBRIX' for b in E.blocos for c in b['cols']) else []) +
                    (['POL'] if any(c['grupo'] == 'POL' for b in E.blocos for c in b['cols']) else []) +
                    (['TAH'] if any('TAH' in c['grupo'] for b in E.blocos for c in b['cols']) else []))
    objetivo = tx.get('objetivo') or (
        f'Avaliar a eficiência e praticabilidade de {nome_teste}, quando {"aplicados" if len(E.produtos_teste) > 1 else "aplicado"} no manejo da {SC}, visando '
        f'{FINALIDADE[tipo]} das plantas cultivadas.')
    conclusoes = tx.get('conclusoes') or conclusoes_auto(E)
    if fen and (not tx.get('conclusoes') or tx.get('textos_ia')) and conclusoes:
        conclusoes[-1] = re.sub(r'\.$', ';', conclusoes[-1])
        conclusoes.append(f'{"abcdefghij"[len(conclusoes)]}) ' + fenotipagem.conclusao(fen, E) + '.')
    resumo = tx.get('resumo') or (
        f'**RESUMO:** O presente experimento teve como objetivo avaliar a eficiência e praticabilidade de {nome_teste}, '
        f'quando {"aplicados" if len(E.produtos_teste) > 1 else "aplicado"} no manejo da {SC}, visando {FINALIDADE[tipo]} das plantas cultivadas. O experimento foi '
        f'realizado em condições de campo no município de {mun}/MG, durante o período de '
        f'{d_ini.strftime("%d/%m/%Y") if d_ini else "XX"} a {d_fim.strftime("%d/%m/%Y") if d_fim else "XX"}. O ensaio foi '
        f'conduzido na cultura da cana-de-açúcar, variedade {cultivar}, em área de {ciclo}'
        + (f', no espaçamento de {ESPACAMENTO} m entre linhas. ' if ciclo == 'cana soca' else
           f'. O plantio foi realizado no dia {plantio}, no espaçamento de {ESPACAMENTO} m entre linhas. ') +
        f'O ensaio foi composto por {ext(ntrat)} tratamentos e '
        f'{ext(nrep) if nrep else "XX"} repetições, totalizando {ntrat * nrep if nrep else "XX"} parcelas. Cada unidade '
        f'experimental foi constituída por uma área de {fmt(area) if area else "XX"} m² ({fmt(l_m) if l_m else "XX"} m de '
        f'largura x {fmt(c_m) if c_m else "XX"} m de comprimento), empregando-se o delineamento em blocos casualizados. '
        f'Os tratamentos foram: {trats_txt}. {texto_aplicacoes_resumo(E)} Os efeitos dos tratamentos foram estimados '
        f'avaliando-se: {aval}. Os dados brutos das avaliações foram submetidos à análise de variância e as médias '
        f'comparadas pelo teste de {teste} (p≤{nivel if nivel == "XX" else fmt(int(nivel) / 100, 2)}). Com base nos resultados obtidos, conclui-se que: '
        + ' '.join(re.sub(r'^[a-z]\)\s*', '', c) for c in conclusoes))
    D.caixa(D.par(resumo, recuo=False, tam=10.5, entrelinhas=1.15, depois=10))
    D.par(f'**Responsável Técnico:** {nome_responsavel(cad.get("responsavel"))}', recuo=False, tam=11, depois=6)

    # ================= 1. INTRODUÇÃO =================
    D.titulo('INTRODUÇÃO', 0)
    ref_txt = escolher_texto_base(E, tipo)
    intro = tx.get('introducao') or (ref_txt or {}).get('introducao') or base_txt.get(tipo, {}).get('introducao') or ['XX']
    if not tx.get('introducao'):
        if ref_txt:
            E.pend(f'Introdução: reaproveitada do Relatório {ref_txt["relatorio"]} (ensaio mais parecido). Revisar/adaptar.')
        else:
            E.pend(f'Introdução: usado o texto-base de ensaios do tipo "{tipo}". Revisar/adaptar aos produtos deste ensaio.')
    recentes = []
    if not tx.get('introducao'):  # introdução automática: acrescenta o que há de mais novo na literatura do tema
        refs_base = (ref_txt or {}).get('referencias') or base_txt.get(tipo, {}).get('referencias') or []
        # mesma chamada na introdução só serve se for o mesmo artigo (há autores com dois artigos no mesmo ano)
        recentes = [r for r in referencias_recentes(E, tipo, 4)
                    if r['citacao'] not in ' '.join(intro) or r['abnt'] in refs_base][:2]
        # resumo só entra quando não há artigo lido por inteiro para o ensaio
        recentes = [r for r in recentes if 'íntegra' in r['estudo']] or recentes
        if recentes:
            intro = intro[:-1] + ['Estudos recentes contribuem para esse entendimento. ' + ' '.join(r['frase'] for r in recentes)] + intro[-1:]
    for p in intro:
        D.par(p)

    # ================= 2. OBJETIVOS =================
    D.titulo('OBJETIVOS', 0)
    D.par(objetivo)

    # ================= 3. MATERIAL E MÉTODOS =================
    D.titulo('MATERIAL E MÉTODOS', 0)
    D.titulo('Localização do experimento', 1)
    D.par(f'O ensaio foi conduzido em condições de campo, na área experimental da InovaAgro Consultoria Agrícola, '
          f'localizada no município de {mun}, no estado de Minas Gerais, com coordenadas geográficas de {lat} Latitude Sul, '
          f'{lon} Longitude Oeste e {alt_txt}.')
    D.par(f'O experimento teve início no dia {data_extenso(d_ini) if d_ini else "XX"} com a aplicação dos tratamentos, '
          f'e foi finalizado na data de {data_extenso(d_fim) if d_fim else "XX"} com as últimas avaliações.')

    D.titulo('Cultivar, tratos culturais e manutenções fitossanitárias', 1)
    D.par(f'O experimento foi conduzido na cultura da cana-de-açúcar, variedade {cultivar}, sendo esta recomendada '
          f'para a região e amplamente utilizada pelos produtores.')
    D.par(f'A área utilizada era destinada ao cultivo de “{ciclo}”'
          + (', onde esta se encontrava em seu primeiro ciclo de produção' if ciclo == 'cana planta' else
             ', cujas plantas se encontravam em seu XX corte, com a colheita anterior realizada em XX') +
          (f'. O espaçamento da área é de {ESPACAMENTO} m entre linhas{texto_densidade(E)}.' if ciclo == 'cana soca' else
           f'. O plantio foi realizado no dia {plantio}, no espaçamento de {ESPACAMENTO} m entre linhas e com uma densidade '
           f'média de XX plantas por hectare.'))
    D.par('Os tratos culturais realizados foram os mesmos sugeridos a uma lavoura comercial. As manutenções '
          'fitossanitárias foram realizadas quando pertinente, evitando-se o uso de qualquer substância que '
          f'pudesse afetar ou interferir nos resultados obtidos.{texto_manutencoes(cad["manutencoes"])} '
          'O registro fotográfico do ensaio está apresentado no **Anexo I**.')

    D.titulo('Área do ensaio e delineamento experimental', 1)
    D.par(f'O ensaio foi composto por {ntrat:02d} ({ext(ntrat)}) tratamentos e '
          f'{f"{nrep:02d} ({ext(nrep)})" if nrep else "XX"} repetições, totalizando {ntrat * nrep if nrep else "XX"} '
          f'parcelas. Cada unidade experimental foi constituída por uma área de {fmt(area) if area else "XX"} m² '
          f'({fmt(l_m) if l_m else "XX"} m de largura x {fmt(c_m) if c_m else "XX"} m de comprimento), empregando-se o '
          f'delineamento estatístico de blocos casualizados - DBC.')

    D.titulo('Descrição dos produtos utilizados', 1)
    D.par('A seguir, estão descritos os nomes dos produtos utilizados, ingredientes ativos, formulação, concentração, '
          'grupo químico e classificação toxicológica.')
    for p in E.produtos:
        nome, f = produto_ficha(E, p, lib)
        pn = D.par(f'**{nome.upper()}**', estilo='livre', antes=10, depois=2, tam=10)
        pn.paragraph_format.keep_with_next = True
        linhas = [[k, v] for k, v in f.items() if k != 'Fonte']
        D.tabela(linhas, larguras=[4, 9], cab=0, tam=9, sombra_cab=False)
        D.par(f.get('Fonte', 'Fonte: XX.'), estilo='nota', tam=8, depois=4)

    D.titulo('Tratamentos utilizados', 1)
    D.par('Os tratamentos e as doses utilizadas no ensaio estão descritos na **Tabela 1**.')
    D.par(f'**Tabela 1.** Tratamentos, produtos e doses dos produtos aplicados na cultura da {SC}. {local_cap}. {ano}.',
          estilo='legenda')
    linhas = [['Tratamentos', 'Produtos', self_dose(E), 'Aplicação']]
    for t, d in E.T.items():
        linhas.append([str(t), d['nome'], d['dose'], d['aplic']])
    D.tabela(linhas, larguras=[2.2, 8, 3.8, 2.5], cab=1, tam=9, alin_primeira='center')
    nota = [E.dose_nota] if E.dose_nota else []
    for a in E.ap:
        nota.append(f'{a["letra"]}: aplicação realizada em {a["data"]}' + (' (adubo granulado aplicado no sulco de plantio)' if E.granulado
                    else f' ({a["tipo"].lower()})' if a['tipo'] else ''))
    D.par('; '.join(nota) + '.', estilo='nota', depois=4)
    if E.base_prods:
        D.par(f'Obs.: {"Os produtos" if len(E.base_prods) > 1 else "O produto"} {lista_pt(E.base_prods)} '
              f'{"fizeram" if len(E.base_prods) > 1 else "fez"} parte do manejo base da cultura, sendo '
              f'{"aplicados" if len(E.base_prods) > 1 else "aplicado"} em todos os tratamentos, inclusive no tratamento {E.termo_t1} – T{T1}.',
              estilo='nota', depois=2)
    D.par(f'O tratamento T{T1} foi considerado como {"a testemunha" if E.test_absoluta else "o padrão de comparação"}.', estilo='nota')

    D.titulo('Aplicação dos produtos', 1)
    D.titulo('Tecnologia de aplicação', 2)
    D.par(texto_aplicacoes(E))
    if E.granulado:
        D.par('A descrição da forma de aplicação dos tratamentos encontra-se exposta na **Tabela 2**.')
        D.par(f'**Tabela 2.** Descrição da forma de aplicação dos tratamentos no ensaio. {local_cap}. {ano}.', estilo='legenda')
        eq = [['DADOS GERAIS', 'DESCRIÇÃO'],
              ['Forma de aplicação:', 'Manual, distribuído no sulco de plantio'],
              ['Formulação dos produtos:', 'Granulado (GR)'],
              ['Momento da aplicação:', f'Plantio ({E.ap[0]["data"]})' if E.ap else 'Plantio'],
              ['Profundidade do sulco:', tx.get('profundidade_sulco') or 'XX cm'],
              ['Incorporação:', 'Cobertura do sulco após a distribuição dos toletes [XX – confirmar]']]
        D.tabela(eq, larguras=[6, 8], cab=1, tam=9)
        D.par('GR: granulado.', estilo='nota')
    if not E.granulado:
        D.par('A descrição do equipamento utilizado no momento das aplicações encontra-se exposta na **Tabela 2**.')
        D.par(f'**Tabela 2.** Descrição do equipamento utilizado no momento das aplicações do ensaio. {local_cap}. {ano}.',
              estilo='legenda')
    a0 = E.ap[0] if E.ap else {}
    vol = next((a['volume'] for a in E.ap if a.get('volume')), cad.get('volume_calda'))
    esp = next((a['espac'] for a in E.ap if a.get('espac') and a['espac'] != '-'), None)
    pontas = next((a['npontas'] for a in E.ap if a.get('npontas')), 'XX')
    barra = f'{fmt(float(esp) / 100)} m' if esp and esp.replace(",", "").isdigit() else 'XX'
    if pontas.strip() == '1':
        barra = 'N/A (aplicação com um único bico)'  # com uma ponta só não há barra
    eq = [['DADOS GERAIS', 'DESCRIÇÃO'],
          ['Equipamento:', 'Pulverizador pressurizado a CO₂' if any('CO2' in a.get('propelente', '') for a in E.ap) else 'XX'],
          ['Pressão de trabalho:', next((a['pressao'] for a in E.ap if a.get('pressao')), 'XX')],
          ['Volume de calda por hectare:', f'{re.sub("[^0-9,.]", "", vol)} L.ha⁻¹' if vol else 'XX'],
          ['Número de pontas:', pontas],
          ['Tipo de ponta:', 'XX'],
          ['Comprimento da barra:', barra]]
    if not E.granulado:
        D.tabela(eq, larguras=[6, 8], cab=1, tam=9)
        D.par('L.ha⁻¹: litros de volume de calda por hectare.', estilo='nota')

    D.titulo('Dados climáticos relativos à aplicação', 2)
    D.par('Os dados climáticos durante a aplicação dos tratamentos estão descritos na **Tabela 3**.')
    D.par(f'**Tabela 3.** Dados gerais das aplicações dos tratamentos e BBCH da cultura segundo escala fenológica de '
          f'Weber et al. (2001). {local_cap}. {ano}.', estilo='legenda')
    ap_l = [['Data', 'Hora Início', 'Hora Fim', 'T média (ºC)', 'UR média (%)', 'Vel. Vento (km/h)', 'Visib. (%)',
             'Condição Solo', 'BBCH (*)']]
    for a in E.ap:
        ap_l.append([f'{a["letra"]}.{a["data"]}', a['ini'] or 'XX', a['fim'] or 'XX',
                     fmt(a['temp']) if a['temp'] else 'XX', fmt(a['ur']) if a['ur'] else 'XX',
                     fmt(a['vento']) if a['vento'] else 'XX', fmt(a['visib']) if a['visib'] else 'XX', a['solo'], 'XX'])
    if any(x == 'XX' for l in ap_l[1:] for x in l[3:7]):
        E.pend('Condições climáticas de alguma aplicação estão zeradas no Caderno: ficaram como XX na Tabela 3.')
    D.tabela(ap_l, larguras=[2.6, 1.6, 1.6, 1.6, 1.6, 1.8, 1.4, 1.6, 1.4], cab=1, tam=8.5)
    bb = '; '.join(f'{a["letra"]}: {a["bbch"]}' for a in E.ap if a['bbch'])
    D.par('T °C: temperatura em graus Celsius; UR (%): umidade relativa do ar em percentual; km/h: quilômetros por hora; '
          'Visib. (%): visibilidade em percentual. (*) BBCH: escala fenológica (fase de desenvolvimento da cultura) – XX.'
          + (f' Estádio registrado no Caderno: {bb}.' if bb else ''), estilo='nota')

    D.titulo('Dados climáticos ao longo do estudo', 1)
    clima = cad['clima']
    if clima:
        c0, c1 = clima[0]['data'], clima[-1]['data']
        D.par(f'Os dados climáticos ao longo do estudo (temperatura média, precipitação pluviométrica e umidade relativa '
              f'do ar) foram coletados através da Estação Meteorológica Automática da Cana Campo, localizada no município '
              f'de Campo Florido, MG. Os dados estão ilustrados na **Figura 1** e dispostos no **Anexo II** deste relatório.')
        D.imagem(grafico_clima(clima), largura_cm=15)
        D.par(f'**Figura 1.** Elementos meteorológicos registrados ao longo do período experimental. {local_cap}. {ano}. '
              f'[XX – O Caderno traz dados de {c0} a {c1}; completar até o fim do ensaio se necessário.]',
              estilo='nota', tam=TAM_LEGENDA)
        if d_fim and pdata(c1) and pdata(c1) < d_fim:
            E.pend(f'Clima: o Caderno só tem dados de {c0} a {c1}; o ensaio foi até {d_fim.strftime("%d/%m/%Y")}. '
                   f'Figura 1 e Anexo II cobrem só esse período.')
    else:
        D.par('Os dados climáticos ao longo do estudo estão dispostos na Figura 1 e no Anexo II. XX')
        E.pend('Caderno sem dados climáticos: Figura 1 e Anexo II ficaram vazios.')

    D.titulo('Metodologia de avaliação', 1)
    for p in metodologia(E):
        D.par(p)
    if fen:
        for p in fenotipagem.metodologia(fen, E):
            D.par(p)
    D.par('As datas e os estádios fenológicos da cultura em cada avaliação encontram-se sumarizadas na **Tabela 4**.')
    D.par(f'**Tabela 4.** Datas e estádios fenológicos da cultura de acordo com escala de Weber et al. (2001), no momento '
          f'das avaliações. {local_cap}. {ano}.', estilo='legenda')
    t4 = [['Data', 'Período de avaliação', 'BBCH (*)']] + [[p['data'], p['rotulo'], 'XX'] for p in periodos]
    D.tabela(t4, larguras=[4, 5, 4], cab=1, tam=9, alin_primeira='center')
    sfx = E.sufixos_usados()
    D.par('; '.join(f'{s}: {desc_sufixo(s)}' for s in sfx) +
          '. (*) BBCH: escala fenológica (fase de desenvolvimento da cultura) – XX.', estilo='nota')

    D.titulo('Análise estatística', 1)
    est = (f'Os dados brutos das avaliações foram submetidos à análise de variância pelo teste de F e as médias foram '
           f'comparadas pelo teste de {teste}{" (1974)" if teste == "Scott-Knott" else ""} ao nível de {nivel}% de probabilidade.')
    if any(r['nota'] for r in cad['resultados'] if r.get('tipo') not in ('solo', 'foliar')):
        est += ' As variáveis cujos dados não atenderam ao pressuposto de normalidade estão indicadas nas respectivas tabelas.'
    D.par(est)

    # ================= 4. RESULTADOS =================
    D.titulo('RESULTADOS E DISCUSSÃO', 0)
    ntab = 5
    nfig = 2 if cad['clima'] else 1
    E.teste_txt = f'{teste} ({nivel}%)'
    disc = tx.get('discussao', {})
    for s in secs_presentes:
        D.titulo(SECOES[s], 1)
        if s == 'fito' and not disc.get(s):
            D.par('As condições experimentais foram favoráveis à ocorrência de doenças na cana-de-açúcar, tendo em vista '
                  'que foram identificadas plantas sintomáticas nas parcelas do ensaio. [XX – revisar]')
        disc_b = tx.get('discussao_blocos', {})  # textos escritos por tipo de bloco (ex.: 'perfilhos'), antes da tabela
        for b in [b for b in E.blocos if b['secao'] == s]:
            chave = b['tipo'] if b['tipo'] in disc_b else (b.get('nome') if b.get('nome') in disc_b else None)
            if chave:
                for p in disc_b[chave]:
                    D.par(p.replace('{TAB}', str(ntab)).replace('{FIG}', str(nfig)))
            elif disc.get(s) is None:
                for p in texto_bloco(E, b, ntab):
                    D.par(p)
            tabela_resultado(D, E, b, ntab, local_cap, ano)
            ntab += 1
            if not tx.get('sem_graficos'):
                alvo_b = _alvo_cientifico(b) if any(c.get('e') for c in b['cols']) else None
                ultimo = not alvo_b or not any(_alvo_cientifico(o) == alvo_b and any(c.get('e') for c in o['cols'])
                                               for o in E.blocos[E.blocos.index(b) + 1:])
                for png, leg in figuras_bloco(E, b, ultimo):
                    D.imagem(png, largura_cm=15, altura_max_cm=9)
                    D.par(f'**Figura {nfig}.** {leg}. {local_cap}. {ano}.', estilo='nota', tam=TAM_LEGENDA)
                    nfig += 1
        for p in disc.get(s, []) or []:
            D.par(p)
    if fen:
        ntab, nfig = fenotipagem.secao_resultados(D, E, fen, ntab, local_cap, ano, nfig=nfig)
        rec_fen = referencias_recentes(E, 'fenotipagem', 2)
        if rec_fen:
            D.par(' '.join(r['frase'] for r in rec_fen))
            recentes = recentes + rec_fen
    ntab, nfig = secoes_extra(D, tx.get('secoes_extra', []), ntab, nfig, local_cap, ano)
    if tx.get('fechamento'):
        for p in tx['fechamento']:
            D.par(p)

    # ================= 5. CONCLUSÕES =================
    D.titulo('CONCLUSÕES', 0)
    D.par(f'Considerando o presente estudo no que diz respeito à eficiência e praticabilidade de {nome_teste} no manejo da '
          f'{SC}, conclui-se que:')
    for c in conclusoes:
        D.par(c)

    # ================= 6. REFERÊNCIAS =================
    D.titulo('REFERÊNCIAS BIBLIOGRÁFICAS', 0)
    refs = tx.get('referencias') or (ref_txt or {}).get('referencias') or base_txt.get(tipo, {}).get('referencias') or []
    refs = refs + [r for r in tx.get('referencias_extra', []) if r not in refs]  # citadas na discussão escrita
    if not any('WEBER' in r for r in refs):
        refs = refs + ['WEBER, H. B. F. E. et al. Estadios de las plantas mono-y dicotyledóneas: BBCH Monografia. Ed. 2, 2001.']
    if not any('SCOTT' in r.upper() for r in refs) and teste == 'Scott-Knott':
        refs = refs + ['SCOTT, A. J.; KNOTT, M. A cluster analysis method for grouping means in the analysis of variance. '
                       'Biometrics, v. 30, n. 3, p. 507-512, 1974.']
    if any(c.get('e') for b in E.blocos for c in b['cols']) and not any('ABBOTT' in r.upper() for r in refs):
        refs = refs + ['ABBOTT, W. S. A method of computing the effectiveness of an insecticide. Journal of Economic '
                       'Entomology, v. 18, n. 2, p. 265-267, 1925.']
    if fen:
        refs = refs + [r for r in fenotipagem.referencias(fen) if r not in refs]
    refs = refs + [r['abnt'] for r in recentes if r['abnt'] not in refs]
    for r in sorted(refs, key=lambda x: unicodedata.normalize('NFD', x.upper())):
        D.par(r, recuo=False, alin=WD_ALIGN_PARAGRAPH.LEFT, entrelinhas=1.0, depois=10)

    # ================= ANEXOS =================
    D.quebra_pagina()
    titulo_anexo(D, TITULO_ANEXO_1)
    grade_fotos(D)
    E.pend('Anexo I: inserir as fotos do ensaio e completar as legendas.')
    D.quebra_pagina()
    titulo_anexo(D, TITULO_ANEXO_2)
    anexo_clima(D, clima)

    # ================= ASSINATURA =================
    D.quebra_pagina()
    D.par('**ASSINATURA DE CONCLUSÃO DE ESTUDO**', estilo='livre', alin=WD_ALIGN_PARAGRAPH.CENTER, depois=30)
    D.par(titulo, estilo='livre', alin=WD_ALIGN_PARAGRAPH.CENTER, depois=80)
    D.par('___________________________________________', estilo='livre', alin=WD_ALIGN_PARAGRAPH.CENTER, depois=0)
    D.par(f'{nome_responsavel(cad.get("responsavel"))}', estilo='livre', alin=WD_ALIGN_PARAGRAPH.CENTER, depois=0)
    D.par('Responsável Técnico', estilo='livre', alin=WD_ALIGN_PARAGRAPH.CENTER, depois=30)
    D.par(f'{mun}, {data_extenso(hoje)}.', estilo='livre', alin=WD_ALIGN_PARAGRAPH.CENTER)

    D.salvar(saida)
    return E


def self_dose(E):
    return E.dose_cab


def texto_mistos(E):
    """Ensaio com granulado e líquido: diz o que foi distribuído e o que foi pulverizado (Leandro, 23/12/2026)."""
    if not E.mistos:
        return ''
    gr, liq = E.mistos
    pg, pl = len(gr) > 1, len(liq) > 1
    na_linha = any('linha' in (a.get('tipo') or '').lower() for a in E.ap)
    if not na_linha:
        E.pend('Há adubo granulado e produto líquido no ensaio: informar como o granulado foi distribuído (na linha ou a lanço).')
    return (f' {"Os fertilizantes granulados" if pg else "O fertilizante granulado"} ({lista_pt(gr)}) '
            f'{"foram distribuídos" if pg else "foi distribuído"} {"na linha da cultura" if na_linha else "[XX – na linha ou a lanço]"}, e '
            f'{lista_pt(liq)} {"foram aplicados" if pl else "foi aplicado"} com o equipamento descrito na Tabela 2.')


def texto_aplicacoes(E):
    if not E.ap:
        return 'XX'
    if E.granulado and len(E.ap) == 1:
        return (f'Os tratamentos foram aplicados uma única vez, no momento do plantio, na data de {E.ap[0]["data"]} (A). '
                'Os fertilizantes granulados foram pesados por parcela e distribuídos manualmente no sulco de plantio, '
                'de forma uniforme ao longo das linhas.')
    if len(E.ap) == 1:
        a = E.ap[0]
        return (f'Foi realizada uma única aplicação, na data de {a["data"]} (A)'
                + (f', via {a["tipo"].lower()}' if a['tipo'] else '') + '.' + texto_mistos(E))
    fr = []
    for i, a in enumerate(E.ap):
        s = f'{a["data"]} ({a["letra"]}'
        if a['intervalo'] is not None:
            s += f' – {a["intervalo"]} DA{E.ap[i - 1]["letra"]}'
        s += ')'
        fr.append(s)
    return (f'Foram realizadas {ext(len(E.ap))} aplicações, nas datas de {lista_pt(fr)}, respectivamente. '
            + ' '.join(f'A aplicação {a["letra"]} foi realizada via {a["tipo"].lower()}.' for a in E.ap if a['tipo'])
            + texto_mistos(E))


def texto_aplicacoes_resumo(E):
    if not E.ap:
        return ''
    if len(E.ap) == 1:
        return f'A aplicação foi realizada na data de {E.ap[0]["data"]}.'
    return f'As aplicações foram realizadas nas datas de {lista_pt([a["data"] for a in E.ap])}.'


def metodologia(E):
    pars = []
    tipos = {b['tipo'] for b in E.blocos}
    nomes = []
    for b in E.blocos:
        n = VAR[b['tipo']]['nome'] or b['cols'][0]['grupo'].lower()
        if b['tipo'] == 'tch' and any('TAH' in c['grupo'] for c in b['cols']):
            n = 'produtividade (TCH e TAH)'
        if b['tipo'] == 'atr':
            extras = [c['grupo'] for c in b['cols'][1:]]
            n = 'qualidade tecnológica (' + lista_pt(['ATR'] + [('Brix' if x == 'ºBRIX' else x) for x in extras]) + ')'
        nomes.append(n)
    pars.append(f'A eficiência dos tratamentos foi estimada por meio das variáveis: {lista_pt(nomes)}.')

    def epocas(tipo):
        for r in E.c['resultados']:
            if r.get('tipo') == tipo:
                ps = r['periodos']
                prev = any(p['rotulo'] == 'Prévia' for p in ps)
                dias = [str(p['dias']) for p in ps if p['dias']]
                sfx = next((p['sufixo'] for p in ps if p['dias']), None)
                s = ('na prévia e ' if prev else '') + ('aos ' + lista_pt(dias) + f' {desc_sufixo(sfx)} ({sfx})' if dias else '')
                return s.strip()
        return 'XX'
    if 'perfilhos' in tipos:
        pars.append(f'Para o **número de perfilhos**, foram amostrados {METROS_AMOSTRA} metros de linha por repetição e contabilizado o '
                    f'número de perfilhos presentes. As avaliações foram feitas {epocas("perfilhos")}, sendo os resultados '
                    f'expressos em número de perfilhos por metro.')
    if tipos & {'perfilhos', 'tch', 'tah'}:
        E.pend(f'Amostragem: o laudo usa o padrão de {METROS_AMOSTRA} metros de linha por parcela para perfilhos e TCH. '
               'Se este ensaio foi avaliado em 5 metros, trocar na metodologia.')
    if 'altura' in tipos:
        pars.append(f'Para a **altura de plantas**, as avaliações ocorreram {epocas("altura")}, onde foram amostradas '
                    f'{PLANTAS_AMOSTRA} plantas em cada parcela e efetuadas medições (cm) da base até a inserção/colar da última folha '
                    f'totalmente expandida.')
    if 'diametro' in tipos:
        pars.append(f'Para o **diâmetro de colmo**, levou-se em consideração o diâmetro médio (cm) de {PLANTAS_AMOSTRA} colmos por '
                    f'parcela, medidos na região mediana, sendo as avaliações realizadas {epocas("diametro")}.')
    if 'severidade' in tipos:
        pars.append(f'O aspecto sanitário da cultura foi analisado com base na **severidade de doenças**, utilizando-se da '
                    f'atribuição de notas visuais em porcentagem, de acordo com o nível dos sintomas observados nas plantas '
                    f'das parcelas. As avaliações foram feitas {epocas("severidade")}.')
    if 'incidencia' in tipos:
        b = next(b for b in E.blocos if b['tipo'] == 'incidencia')
        pars.append(f'Estimou-se também a **incidência (%) de {b.get("alvo", "XX")}**, sendo amostradas XX plantas por '
                    f'repetição e contabilizado quantas apresentavam sintomas característicos. As avaliações foram '
                    f'realizadas {epocas("incidencia")}.')
        if any(c['sub'] == 'AACPD' for c in b['cols']):
            pars.append('Para representar de forma mais objetiva a progressão do alvo ao longo das avaliações, os dados de '
                        'incidência foram utilizados para calcular a AACPD (área abaixo da curva de progressão da doença), '
                        'seguindo a fórmula de Campbell e Madden (1990): AACPD = Σ [((y1 + y2)/2) × (t2 − t1)], onde y1 e y2 '
                        'são duas avaliações consecutivas realizadas nos tempos t1 e t2, respectivamente.')
    if 'sintomas' in tipos:
        pars.append(f'Em pré-colheita ({epocas("sintomas")}), estimou-se o percentual de plantas sadias, doentes e/ou '
                    f'mortas na área útil de cada parcela, por meio da inspeção visual dos sintomas de doenças.')
    if 'peso' in tipos:
        pars.append(f'Na colheita ({epocas("peso")}), foi estimado o **peso unitário** de colmos (Kg).')
    if 'tch' in tipos or 'tah' in tipos:
        pars.append(f'A **produtividade** foi estimada em tonelada de colmo por hectare (TCH - ton.ha⁻¹), '
                    f'{epocas("tch")}, através da colheita de {METROS_AMOSTRA} metros lineares por parcela e posterior pesagem. Também foi '
                    f'estimada a produtividade de açúcar, expressa em tonelada de açúcar por hectare (TAH - ton.ha⁻¹).')
    if 'atr' in tipos:
        b = next(b for b in E.blocos if b['tipo'] == 'atr')
        ex = [c['grupo'] for c in b['cols'][1:]]
        pars.append('Com os colmos colhidos, foram realizadas pré-análises dos **parâmetros de qualidade** da matéria-prima, '
                    'com o objetivo de quantificar os açúcares totais recuperáveis (ATR)'
                    + (', os sólidos solúveis totais (ºBRIX)' if 'ºBRIX' in ex else '')
                    + (' e o teor de sacarose aparente (POL)' if 'POL' in ex else '') + '.')
    for b in E.blocos:
        if b['tipo'] in ('outra', 'solo', 'foliar'):
            pars.append(f'Avaliou-se ainda: {b["cols"][0]["grupo"].lower()} ({lista_pt([c["sub"] for c in b["cols"]])}). [XX – descrever metodologia]')
    return pars


def tabela_resultado(D, E, b, ntab, local_cap, ano):
    trats = list(E.T.keys())
    v = VAR[b['tipo']]
    tipo = b['tipo']
    leg = {
        'perfilhos': f'Número de perfilhos da cultura da {SC} em função dos tratamentos avaliados',
        'altura': f'Altura de plantas de {SC} em função dos tratamentos avaliados',
        'diametro': f'Diâmetro de colmos de {SC} em função dos tratamentos avaliados',
        'peso': f'Peso unitário de colmos de {SC} em função dos tratamentos avaliados',
        'severidade': f'Severidade geral de doenças na cultura da {SC} em função dos tratamentos avaliados',
        'incidencia': f'Incidência de {b.get("alvo", "")} na cultura da {SC} em função dos tratamentos avaliados',
        'sintomas': f'Estado sintomático de plantas de {SC} em função dos tratamentos avaliados',
        'tch': f'Produtividade de colmos (TCH) e produtividade de açúcar (TAH) da cultura da {SC} em função dos tratamentos avaliados',
        'atr': f'Análises de qualidade tecnológica de colmos de {SC} em função dos tratamentos avaliados',
        'falhas': f'Falhas de plantio (%) na cultura da {SC} em função dos tratamentos avaliados',
    }.get(tipo, f'{b["cols"][0]["grupo"]} na cultura da {SC} em função dos tratamentos avaliados')
    D.par(f'**Tabela {ntab}.** {leg}. {local_cap}. {ano}.', estilo='legenda')
    cols = b['cols']
    T1 = E.t_test
    # cabeçalho em 3 linhas: grupo / sub / m
    r1 = ['Tratamentos', E.dose_cab] + [c['grupo'] for c in cols]
    aplic_col = len({d['aplic'] for t, d in E.T.items() if t != E.t_test}) > 1
    r2 = ['', ''] + [c['sub'] if not (tipo == 'tch' and not c['ir'] and False) else '' for c in cols]
    multi_ep = len({c['grupo'] for c in cols}) < len(cols)
    if tipo == 'tch':
        r2 = ['', ''] + [c['sub'] for c in cols]
        linhas_cab = [r1, r2]
    elif tipo == 'atr':
        linhas_cab = [r1, ['', ''] + [c['sub'] for c in cols]]
    elif any(c.get('sub3') for c in cols):
        linhas_cab = [r1, ['', ''] + [c['sub'] for c in cols], ['', ''] + [c.get('sub3', 'm') for c in cols]]
    elif tipo == 'sintomas':
        linhas_cab = [r1, ['', ''] + [c['sub'] for c in cols], ['', ''] + ['m'] * len(cols)]
    else:
        linhas_cab = [r1, ['', ''] + [c['sub'] for c in cols], ['', ''] + ['m'] * len(cols)]
    corpo = []
    for t in trats:
        row = [f'{t}. {E.nome_trat(t)}', E.T[t]['dose']]
        for c in cols:
            val = c['vals'].get(t)
            if c.get('e'):
                row.append('-' if (t == T1 or val is None) else fmt(val))
            elif c['ir']:
                v1 = c['vals'][T1]['v'] if c['vals'].get(T1) else None
                row.append('-' if (t == T1 or not val or not v1) else fmt(max(0.0, (val['v'] / v1 - 1) * 100), CASAS_IR))
            else:
                zerada = all((x and x['v'] == 0) for x in c['vals'].values() if x is not None)
                row.append('-' if not val else (val['txt'] if zerada else
                           f'{val["txt"]} {val["letra"]}{"*" if val["nao_normal"] else ""}'.strip()))
        corpo.append(row)
    cvr = ['CV (%)', ''] + ['-' if (c['ir'] or c.get('e')) else (c['cv']['txt'] if c['cv'] else '-') for c in cols]
    mdr = ['Médias', ''] + ['-' if (c['ir'] or c.get('e')) else (c['media']['txt'] if c['media'] else '-') for c in cols]
    linhas = linhas_cab + corpo + [cvr, mdr]
    if aplic_col:
        for k, l in enumerate(linhas):
            if k == 0:
                l.insert(1, 'Aplic.')
            elif len(linhas_cab) <= k < len(linhas_cab) + len(corpo):
                l.insert(1, E.T[trats[k - len(linhas_cab)]]['aplic'])
            else:
                l.insert(1, '')
        r1 = linhas[0]
    nc = len(r1)
    ncab = len(linhas_cab)
    fx = 3 if aplic_col else 2
    mesclar = [(0, k, ncab - 1, k) for k in range(fx)]
    # mescla grupos iguais consecutivos na linha 0
    j = fx
    while j < nc:
        k = j
        while k + 1 < nc and r1[k + 1] == r1[j]:
            k += 1
        if k > j:
            mesclar.append((0, j, 0, k))
        j = k + 1
    if any(c.get('sub3') for c in cols):
        r2l = linhas_cab[1]
        j = fx
        while j < nc:
            k = j
            while k + 1 < nc and r2l[k + 1] == r2l[j]:
                k += 1
            if k > j:
                mesclar.append((1, j, 1, k))
            j = k + 1
    # 'm' mesclado na última linha de cabeçalho
    elif ncab == 3 and nc - 2 > 1:
        mesclar.append((2, fx, 2, nc - 1))
    # CV/Médias: mescla 2 primeiras colunas
    nl = len(linhas)
    mesclar += [(nl - 2, 0, nl - 2, fx - 1), (nl - 1, 0, nl - 1, fx - 1)]
    # limpa textos duplicados antes de mesclar
    for (r0, c0, r1_, c1) in mesclar:
        for rr in range(r0, r1_ + 1):
            for cc in range(c0, c1 + 1):
                if (rr, cc) != (r0, c0):
                    linhas[rr][cc] = ''
    larg = [6.0 if len(cols) <= 8 else 4.2] + ([1.4] if aplic_col else []) + [2.6 if len(cols) <= 8 else 2.0] + \
        [(1.25 if c.get('e') else 1.4) if len(cols) > 8 else 1.5 for c in cols]
    D.tabela(linhas, larguras=larg, cab=ncab, tam=9 if len(cols) <= 5 else (8.5 if len(cols) <= 8 else 7.5), mesclar=mesclar,
             linhas_negrito=())
    # rodapé
    nrep = E.c['n_rep']
    nrep_t = ext(int(nrep)) if str(nrep).isdigit() else 'XX'
    sfx = E.sufixos_usados(cols)
    partes = [f'Médias seguidas pela mesma letra na coluna não diferem entre si pelo teste de {getattr(E, "teste", "Scott-Knott")} '
              f'({getattr(E, "nivel", "10")}%)']
    if any(c['vals'][t]['nao_normal'] for c in cols if not c.get('e') for t in trats if c['vals'].get(t)):
        partes.append('*dados que não atenderam ao pressuposto de normalidade')
    else:
        partes.append('dados não transformados')
    if E.dose_nota:
        partes.append(E.dose_nota)
    partes.append(f'm: {v["m"] or "valores"} (média de {nrep_t} repetições)')
    for s in sfx:
        partes.append(f'{s}: {desc_sufixo(s)}')
    if tipo == 'tch':
        partes.append('ton.ha⁻¹: tonelada por hectare; TAH: tonelada de açúcar por hectare; TCH: tonelada de colmo por hectare')
    if tipo == 'atr':
        partes.append('Kg.ton⁻¹: quilogramas de ATR por tonelada de colmo')
    if any(c['sub'] == 'AACPD' for c in cols):
        partes.append('AACPD: área abaixo da curva de progressão da doença')
    partes.append('CV: coeficiente de variação')
    if any(c.get('e') for c in cols):
        partes.append('E (%): eficiência calculada por Abbott (1925)')
    if b.get('ir'):
        partes.append(f'IR (%): incremento de rendimento em relação ao tratamento T{T1} ({E.termo_t1})')
    txt = '; '.join(partes) + '.'
    if E.base_prods:
        txt += (f' Obs.: {lista_pt(E.base_prods)} {"fizeram" if len(E.base_prods) > 1 else "fez"} parte do manejo base, '
                f'aplicado(s) em todos os tratamentos, inclusive no tratamento {E.termo_t1} – T{T1}.')
    else:
        txt += f' Obs.: O tratamento T{T1} foi considerado como {"testemunha" if E.test_absoluta else "padrão de comparação"}.'
    D.par(txt, estilo='nota')


def conclusoes_auto(E):
    """Conclusões objetivas a partir das tabelas (devem ser revisadas)."""
    trats = list(E.T.keys())
    T1 = E.t_test
    cs = []
    sig_any, best_count = [], {}
    for b in E.blocos:
        tipo = b['tipo']
        menor = VAR[tipo]['menor_melhor']
        for c in b['cols']:
            if c['ir'] or c.get('e'):
                continue
            if letras_distintas(c, trats):
                sig_any.append((b, c))
            if c is b['cols'][-1] or tipo in ('tch', 'atr'):
                m = melhor(c, trats, menor)
                if m is not None:
                    best_count[m] = best_count.get(m, 0) + 1
    letras = iter('abcdefghij')
    if not sig_any:
        cs.append(f'{next(letras)}) Nas condições do ensaio, os tratamentos não diferiram estatisticamente entre si para as '
                  f'variáveis avaliadas, sendo as diferenças observadas apenas numéricas;')
    else:
        vs = []
        for b, c in sig_any:
            nm = VAR[b['tipo']]['nome'] or c['grupo']
            if b['tipo'] == 'atr' and c['grupo'] in ('ºBRIX', 'POL'):
                nm = 'ºBrix' if c['grupo'] == 'ºBRIX' else 'POL'
            if b['tipo'] == 'tch':
                nm = 'TAH' if 'TAH' in c['grupo'] else 'TCH'
            if b['tipo'] == 'incidencia':
                nm = 'AACPD' if c['sub'] == 'AACPD' else f'incidência de {b.get("alvo", "")}'
            if b['tipo'] in ('praga', 'outra'):
                nm = nome_no_texto(b.get('nome') or c['grupo'])
            if nm not in vs:
                vs.append(nm)
        cs.append(f'{next(letras)}) Houve diferença estatística entre os tratamentos para {lista_pt(vs)}; para as demais '
                  f'variáveis, as diferenças foram apenas numéricas;')
    # produtividade
    for b in E.blocos:
        if b['tipo'] == 'tch':
            for c in b['cols']:
                if c['ir'] or 'TCH' not in c['grupo']:
                    continue
                m = melhor(c, trats, False)
                v1 = c['vals'][T1]['v']; vm = c['vals'][m]['v']
                if m != T1:
                    cs.append(f'{next(letras)}) O maior rendimento de colmos (TCH) foi obtido por {E.ref_trat(m, True)}, com '
                              f'incremento{"" if letras_distintas(c, trats) else " numérico"} de {fmt((vm / v1 - 1) * 100, CASAS_IR)}% em '
                              f'relação {"à testemunha" if E.test_absoluta else "ao padrão"} (T{T1});')
    if best_count:
        top = max(best_count, key=best_count.get)
        if top != T1:
            cs.append(f'{next(letras)}) No conjunto das avaliações, {E.ref_trat(top, True)} apresentou os melhores '
                      f'desempenhos absolutos com maior frequência. [XX – revisar e complementar a conclusão]')
    cs[-1] = cs[-1].rstrip(';') + ('.' if not cs[-1].endswith(']') else '')
    E.pend('Conclusões geradas automaticamente a partir das tabelas: revisar.')
    return cs


def _num_val(x):
    if x is None:
        return None
    if isinstance(x, dict):
        return x.get('v')
    return float(x)


def _fonte_graficos():
    try:
        import visual
        visual.fonte_graficos()
    except Exception:  # noqa: BLE001 — sem a fonte, fica a padrão do matplotlib
        pass


def grafico_barras(rotulos, valores, textos, titulo, ylabel=''):
    """Gráfico de colunas no estilo dos relatórios InovaAgro (azul, valor sobre a barra, rótulo dose/produto)."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    _fonte_graficos()
    import textwrap
    n = len(valores)
    fig, ax = plt.subplots(figsize=(max(6.5, 1.35 * n + 2), 3.9), dpi=150)
    xs = list(range(n))
    ax.bar(xs, valores, color=COR_BARRA if VIS['on'] else '#4472C4', width=0.55, zorder=2)
    top = max([v for v in valores if v is not None] + [1])
    for x, v, t in zip(xs, valores, textos):
        ax.text(x, v + top * 0.02, t, ha='center', va='bottom', fontsize=10, fontweight='bold', color='#404040')
    ax.set_xticks(xs)
    ax.set_xticklabels(['\n'.join(textwrap.wrap(r, 18)) for r in rotulos], fontsize=9, color='#404040')
    ax.set_ylim(0, top * 1.18)
    ax.yaxis.grid(True, color='#D9D9D9', lw=0.8, zorder=0)
    ax.tick_params(axis='y', labelsize=8, colors='#595959')
    ax.tick_params(axis='x', length=0)
    for sp in ('top', 'right', 'left'):
        ax.spines[sp].set_visible(False)
    ax.spines['bottom'].set_color('#BFBFBF')
    if ylabel:
        ax.set_ylabel(ylabel.replace('⁻¹', '$^{-1}$'), fontsize=8.5, color='#595959')  # a fonte não tem o expoente
    ax.set_title(titulo, fontsize=11, color='#595959')
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format='png')
    plt.close(fig)
    return buf.getvalue()


def _alvo_cientifico(b):
    txt = ' '.join([b['tabs'][0]['variavel'] if b.get('tabs') else '', b.get('nome', ''), b.get('alvo', ''),
                    b['cols'][0]['grupo'] if b['cols'] else ''])
    for n in sorted(NOMES_CIENTIFICOS, key=len, reverse=True):
        if n.lower() in txt.lower() and '.' not in n.split()[0]:
            return n
    return b.get('alvo') or b.get('nome') or ('doenças' if b['tipo'] in ('severidade', 'incidencia') else 'pragas')


def figuras_bloco(E, b, ultimo_do_alvo=True):
    """Lista de (png, legenda_sem_numero) para o bloco. Pragas: eficiência média (Abbott) ao longo das avaliações
    (como nos relatórios 138/181); demais variáveis: médias da última avaliação com as letras do teste."""
    T1 = E.t_test
    rot = lambda t: (f"{E.T[t]['dose']} – " if E.T[t]['dose'] != '-' else '') + E.nome_trat(t)
    ecols = [c for c in b['cols'] if c.get('e')]
    if ecols:
        if not ultimo_do_alvo:
            return []
        ts = [t for t in E.T if t != T1]
        # Abbott só é definido quando a testemunha tem infestação: ignora épocas com testemunha = 0 (como no 181)
        def _test_pos(ec):
            mc = next((c for c in b['cols'] if not c.get('e') and not c['ir'] and c['per'] is ec['per']), None)
            v = _num_val(mc['vals'].get(T1)) if mc else None
            return v is None or v > 0
        ecols = [c for c in ecols if _test_pos(c)] or ecols
        vals = []
        for t in ts:
            xs = [_num_val(c['vals'].get(t)) for c in ecols]
            xs = [x for x in xs if x is not None]
            vals.append(sum(xs) / len(xs) if xs else 0.0)
        if not any(vals):
            return []
        alvo = _alvo_cientifico(b)
        png = grafico_barras([rot(t) for t in ts], vals, [fmt(v) for v in vals],
                             f'Eficiência (%) média no controle de {alvo}', 'Eficiência (%)')
        return [(png, f'Média da eficiência dos tratamentos ao longo das avaliações para o controle de {alvo} '
                      f'na cultura da {SC}')]
    if b['tipo'] in ('solo', 'foliar', 'sintomas', 'outra', 'aacpd'):
        return []
    cand = [c for c in b['cols'] if not c['ir'] and not c.get('e')]
    if b['tipo'] == 'tch':
        cand = [c for c in cand if 'TAH' not in c['grupo']] or cand
    if b['tipo'] == 'atr':
        cand = [c for c in cand if c['grupo'] not in ('ºBRIX', 'POL')] or cand
    cand = [c for c in cand if any(_num_val(c['vals'].get(t)) is not None for t in E.T)]
    if not cand:
        return []
    c = cand[-1]
    ts = list(E.T)
    vals = [_num_val(c['vals'].get(t)) or 0.0 for t in ts]
    if not any(vals):
        return []
    txts = []
    for t in ts:
        x = c['vals'].get(t)
        txts.append((x.get('txt', fmt(_num_val(x))) + (' ' + x['letra'] if x.get('letra') else '')) if isinstance(x, dict) else fmt(_num_val(x) or 0))
    nome = VAR[b['tipo']]['nome'] or c['grupo'].lower()
    if b['tipo'] == 'tch':
        nome = 'produtividade de colmos (TCH)'
    if b['tipo'] == 'incidencia':
        nome = f'incidência de {b.get("alvo", "")}'
    quando = '' if b['tipo'] in ('tch', 'atr') else f' aos {c["sub"]}'
    tit = nome[:1].upper() + nome[1:] + quando
    png = grafico_barras([rot(t) if t != E.t_test or E.T[t]['dose'] != '-' else E.nome_trat(t) for t in ts], vals, txts, tit)
    return [(png, f'{nome[:1].upper() + nome[1:]}{quando} em função dos tratamentos avaliados na cultura da {SC}. '
                  f'Médias seguidas pela mesma letra não diferem entre si pelo teste de {E.teste_txt}')]


def grafico_clima(clima):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    _fonte_graficos()
    import matplotlib.dates as mdates
    xs = [pdata(c['data']) for c in clima]
    prec = [c['prec'] for c in clima]
    tmed = [(c['tmin'] + c['tmax']) / 2 for c in clima]
    ur = [c['ur'] for c in clima]
    fig, ax = plt.subplots(figsize=(9, 4.2), dpi=150)
    ax.bar(xs, prec, color=COR_BARRA if VIS['on'] else '#2E5B9A', width=0.8, label='Precipitação (mm)')
    ax.plot(xs, tmed, color='#C00000', lw=1.4, label='Temp. Média (ºC)')
    ax.set_ylabel('Precipitação (mm) e Temperatura (ºC)')
    ax2 = ax.twinx()
    ax2.plot(xs, ur, color='#A6A6A6', lw=1.2, label='Umidade Média (%)')
    ax2.set_ylabel('Umidade do Ar (%)')
    ax.set_ylim(0, max(max(prec), max(tmed)) * 1.25)
    ax2.set_ylim(0, 105)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%d/%m/%y'))
    ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=14))
    plt.setp(ax.get_xticklabels(), rotation=45, ha='right', fontsize=7)
    ax.set_title('Dados Climáticos', fontsize=11, color='#595959')
    h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc='upper center', bbox_to_anchor=(0.5, -0.22), ncol=3, frameon=False, fontsize=8)
    for a in (ax, ax2):
        a.spines['top'].set_visible(False)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format='png')
    plt.close(fig)
    return buf.getvalue()


TITULO_ANEXO_1 = 'ANEXO I – Registro Fotográfico do Ensaio'
TITULO_ANEXO_2 = 'ANEXO II – Condições Climáticas na Área Experimental'


def titulo_anexo(D, titulo):
    p = D.par(f'**{titulo}**', estilo='livre', alin=WD_ALIGN_PARAGRAPH.CENTER, depois=10)
    nivel = OxmlElement('w:outlineLvl')  # sem isso o Word tira o anexo do sumário ao atualizar o campo
    nivel.set(qn('w:val'), '1')
    p._p.get_or_add_pPr().append(nivel)
    return p


def texto_manutencoes(man):
    """Manutenções registradas no Caderno: ficam no texto, porque o Anexo I é de fotos (Leandro, 23/12/2026)."""
    itens = []
    for m in man or []:
        nome = ' '.join(x for x in (m['produto'], f'({m["dose"]})' if m['dose'] else '') if x) or m['tipo']
        if nome:
            itens.append(nome + (f' em {m["data"]}' if m['data'] else ''))
    return f' Foram realizadas: {lista_pt(itens)}.' if itens else ''


def grade_fotos(D, linhas=3):
    """Espaço para as fotos do ensaio, duas por linha, com a legenda embaixo de cada uma."""
    t = D.tabela([['', ''] for _ in range(2 * linhas)], larguras=[1, 1], cab=0, tam=9, sombra_cab=False, borda_todas=True)
    for i, row in enumerate(t.rows):
        foto = i % 2 == 0
        row.height = Cm(5.9 if foto else 0.7)
        for j, c in enumerate(row.cells):
            p = c.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            partes = [('Inserir foto', True)] if foto else [(f'Foto {i // 2 * 2 + j + 1}. ', False), ('descrição e data', True)]
            for txt, marcar in partes:
                run = p.add_run(txt)
                run.font.size = Pt(9)
                if marcar:
                    run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    return t


def anexo_clima(D, clima):
    if not clima:
        D.par('XX – Dados climáticos não disponíveis no Caderno.', estilo='livre')
        return
    meses = OrderedDict()
    for c in clima:
        d = pdata(c['data'])
        meses.setdefault((d.year, d.month), []).append(c)
    for (y, m), lst in meses.items():
        linhas = [[f'{MESES[m - 1].upper()}/{y}', '', '', ''],
                  ['Dia', 'Precipitação (mm)', 'Temperatura Média (ºC)', 'Umidade Relativa Média (%)']]
        for c in lst:
            linhas.append([c['data'], fmt(c['prec']), fmt((c['tmin'] + c['tmax']) / 2), fmt(c['ur'])])
        D.tabela(linhas, larguras=[3, 3, 3.5, 4], cab=2, tam=8, mesclar=[(0, 0, 0, 3)], alin_primeira='center')
        D.par('Base de dados da Estação Meteorológica da Cana Campo. Campo Florido/MG.', estilo='nota', depois=12)


# =====================================================================
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('caderno')
    ap.add_argument('-o', '--saida')
    ap.add_argument('--textos', help='JSON com textos que substituem os automáticos')
    ap.add_argument('--data-emissao', help='DD/MM/AAAA (padrão: hoje)')
    ap.add_argument('--sem-eficiencia', action='store_true', help='não calcular E (%%) de Abbott para doenças')
    ap.add_argument('--teste', help='teste de médias e nível, ex.: "Scott-Knott:10" ou "Tukey:5" (quando o Caderno não informa)')
    a = ap.parse_args()
    tx = json.load(open(a.textos, encoding='utf8')) if a.textos else {}
    if a.teste:
        tx['teste'] = a.teste.split(':')
    if a.sem_eficiencia:
        tx['sem_eficiencia'] = True
    de = dt.datetime.strptime(a.data_emissao, '%d/%m/%Y').date() if a.data_emissao else None
    saida = a.saida or re.sub(r'(?i)\.docx$', '', os.path.basename(a.caderno)).replace('Caderno', 'Relatorio') + '_RASCUNHO.docx'
    E = gerar(a.caderno, saida, tx, de)
    print(f'Relatório gerado: {saida}')
    if E.pendencias:
        print('\nPendências (itens marcados com XX em amarelo):')
        for p in E.pendencias:
            print(' -', p)
    import conferir
    conf = conferir.pontos_do_laudo(E, saida)
    if conf:
        print('\nPontos a conferir no texto (os dados podem não sustentar):')
        for p in conf:
            print(' -', p)


if __name__ == '__main__':
    main()
