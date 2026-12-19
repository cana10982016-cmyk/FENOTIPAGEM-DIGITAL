"""Identidade visual InovaAgro para o Relatório (capa verde, cabeçalho com faixa, rodapé com linha curva).

Inspirado no layout de relatórios técnicos modernos (capa em cor sólida, faixa no cabeçalho, rodapé discreto),
usando as cores do logo da InovaAgro. Tudo é gerado por imagens PNG ancoradas atrás do texto, então o texto do
Word continua editável.
"""
import io
import os
import copy

from PIL import Image, ImageDraw, ImageFont, ImageFilter
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

AQUI = os.path.dirname(os.path.abspath(__file__))

VERDE_ESC = (36, 72, 12)      # fundo da capa / faixa do cabeçalho
VERDE_FOLHA = (41, 80, 15)    # marca d'água
VERDE = (78, 122, 11)         # #4E7A0B títulos
LIMA = (140, 198, 63)         # #8CC63F detalhes
DPI = 150


def _cm(px_cm, dpi=DPI):
    return int(round(px_cm / 2.54 * dpi))


def _fonte(tam, negrito=False):
    nomes = (['DejaVuSans-Bold.ttf', 'LiberationSans-Bold.ttf', 'Arial Bold.ttf', 'arialbd.ttf'] if negrito else
             ['DejaVuSans.ttf', 'LiberationSans-Regular.ttf', 'Arial.ttf', 'arial.ttf'])
    for base in ['/Library/Fonts', '/System/Library/Fonts/Supplemental', 'C:/Windows/Fonts',
                 '/usr/share/fonts/truetype/liberation', '/usr/share/fonts/truetype/liberation2',
                 '/usr/share/fonts/truetype/msttcorefonts', '/usr/share/fonts/truetype/dejavu']:
        for n in nomes[::-1]:
            p = os.path.join(base, n)
            if os.path.exists(p):
                return ImageFont.truetype(p, tam)
    return ImageFont.load_default()


def _logo_inovaagro():
    return Image.open(os.path.join(AQUI, 'logos', '_inovaagro_capa.png')).convert('RGBA')


def _logo_branco(im):
    """Converte logo com fundo branco em logo branco com fundo transparente."""
    im = im.convert('RGBA')
    px = im.load()
    w, h = im.size
    out = Image.new('RGBA', (w, h), (255, 255, 255, 0))
    po = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            lum = (r + g + b) / 3
            alpha = int(max(0, min(255, (250 - lum) * 255 / 140)))
            po[x, y] = (255, 255, 255, alpha if a > 0 else 0)
    bbox = out.getbbox()
    return out.crop(bbox) if bbox else out


def _png(im):
    b = io.BytesIO()
    im.save(b, format='PNG')
    return b.getvalue()


def _folha(d, cx, cy, comp, larg, ang, cor):
    """Desenha uma folha estilizada (elipse pontuda) rotacionada."""
    import math
    pts = []
    for i in range(0, 361, 4):
        t = math.radians(i)
        x = comp / 2 * math.cos(t)
        y = larg / 2 * math.sin(t) * (abs(math.cos(t / 2)) ** 0.2 if i <= 180 else abs(math.sin(t / 2)) ** 0.2)
        ca, sa = math.cos(ang), math.sin(ang)
        pts.append((cx + x * ca - y * sa, cy + x * sa + y * ca))
    d.polygon(pts, fill=cor)


def fundo_capa(logo_parceiro=None):
    W, H = _cm(21.0), _cm(29.7)
    # fundo em degradê vertical (verde escuro -> verde do logo), limpo e sem desenhos
    im = Image.new('RGB', (W, H), VERDE_ESC)
    d = ImageDraw.Draw(im)
    topo, base = VERDE_ESC, (52, 92, 14)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(topo[k] + (base[k] - topo[k]) * t) for k in range(3)))
    # linha fina lima separando logo e título
    d.rectangle([(W - _cm(4)) // 2, _cm(11.3), (W + _cm(4)) // 2, _cm(11.3) + max(2, _cm(0.06))], fill=LIMA)
    d.rectangle([0, H - _cm(0.35), W, H], fill=LIMA)
    logo = _logo_branco(_logo_inovaagro())
    lw = _cm(11)
    logo = logo.resize((lw, int(logo.size[1] * lw / logo.size[0])), Image.LANCZOS)
    im.paste(logo, ((W - lw) // 2, _cm(3.2)), logo)
    # cartão branco para o logo da empresa parceira
    cw, ch = _cm(9.5), _cm(4.2)
    x0, y0 = (W - cw) // 2, _cm(21.6)
    d.rounded_rectangle([x0, y0, x0 + cw, y0 + ch], radius=_cm(0.5), fill=(255, 255, 255))
    f = _fonte(_cm(0.32), True)
    rot = 'EMPRESA REQUERENTE'
    tw = d.textlength(rot, font=f)
    d.text(((W - tw) / 2, y0 - _cm(0.7)), rot, font=f, fill=LIMA)
    if logo_parceiro and os.path.exists(logo_parceiro):
        lp = Image.open(logo_parceiro).convert('RGBA')
        esc = min((cw - _cm(1.2)) / lp.size[0], (ch - _cm(0.8)) / lp.size[1])
        lp = lp.resize((max(1, int(lp.size[0] * esc)), max(1, int(lp.size[1] * esc))), Image.LANCZOS)
        im.paste(lp, (x0 + (cw - lp.size[0]) // 2, y0 + (ch - lp.size[1]) // 2), lp)
    else:
        f2 = _fonte(_cm(0.38))
        t = '[ inserir logo da empresa ]'
        d.text((x0 + (cw - d.textlength(t, font=f2)) / 2, y0 + ch / 2 - _cm(0.25)), t, font=f2, fill=(150, 150, 150))
    return _png(im)


def faixa_cabecalho(larg_cm=21.0):
    W, H = _cm(larg_cm), _cm(2.3)
    im = Image.new('RGBA', (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(im)
    xb = int(W * 0.56)
    r = _cm(0.6)
    d.rounded_rectangle([-r, -r, xb, H - _cm(0.35)], radius=r, fill=VERDE_ESC)
    d.rectangle([0, H - _cm(0.35) - _cm(0.08), xb - r, H - _cm(0.35)], fill=VERDE_ESC)
    logo = _logo_inovaagro()
    bbox = Image.eval(logo.convert('L'), lambda v: 255 - v).getbbox()
    if bbox:
        logo = logo.crop(bbox)
    lh = _cm(1.05)
    logo = logo.resize((int(logo.size[0] * lh / logo.size[1]), lh), Image.LANCZOS)
    x = W - _cm(2.0) - logo.size[0]
    im.paste(logo, (x, (H - _cm(0.35) - lh) // 2))
    return _png(im)


def linha_rodape(larg_cm=21.0):
    W, H = _cm(larg_cm), _cm(1.3)
    im = Image.new('RGBA', (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(im)
    x0, y0, r = _cm(1.6), _cm(0.25), _cm(0.7)
    larg = max(2, _cm(0.06))
    d.arc([x0, y0, x0 + 2 * r, y0 + 2 * r], 180, 270, fill=VERDE + (200,), width=larg)
    d.line([x0 + r, y0, W - _cm(1.6), y0], fill=VERDE + (200,), width=larg)
    d.line([x0, y0 + r, x0, H], fill=VERDE + (200,), width=larg)
    return _png(im)


# ---------------------------------------------------------------------------
# imagem ancorada atrás do texto
# ---------------------------------------------------------------------------
def ancorar(run, png, larg_cm, alt_cm=None, x_cm=0.0, y_cm=0.0, rel_v='page'):
    """Insere a imagem no run como objeto flutuante atrás do texto, posicionado na página."""
    shape = run.add_picture(io.BytesIO(png), width=Cm(larg_cm), height=Cm(alt_cm) if alt_cm else None)
    inline = shape._inline
    cx, cy = inline.extent.cx, inline.extent.cy
    graphic = inline.find(qn('a:graphic'))
    docPr = inline.find(qn('wp:docPr'))
    anchor = OxmlElement('wp:anchor')
    for k, v in {'distT': '0', 'distB': '0', 'distL': '0', 'distR': '0', 'simplePos': '0', 'relativeHeight': '0',
                 'behindDoc': '1', 'locked': '1', 'layoutInCell': '1', 'allowOverlap': '1'}.items():
        anchor.set(k, v)
    sp = OxmlElement('wp:simplePos'); sp.set('x', '0'); sp.set('y', '0'); anchor.append(sp)
    ph = OxmlElement('wp:positionH'); ph.set('relativeFrom', 'page')
    po = OxmlElement('wp:posOffset'); po.text = str(int(Cm(x_cm))); ph.append(po); anchor.append(ph)
    pv = OxmlElement('wp:positionV'); pv.set('relativeFrom', rel_v)
    po = OxmlElement('wp:posOffset'); po.text = str(int(Cm(y_cm))); pv.append(po); anchor.append(pv)
    ext = OxmlElement('wp:extent'); ext.set('cx', str(cx)); ext.set('cy', str(cy)); anchor.append(ext)
    ee = OxmlElement('wp:effectExtent')
    for k in ('l', 't', 'r', 'b'):
        ee.set(k, '0')
    anchor.append(ee)
    anchor.append(OxmlElement('wp:wrapNone'))
    anchor.append(docPr)
    cnv = OxmlElement('wp:cNvGraphicFramePr'); anchor.append(cnv)
    anchor.append(graphic)
    inline.getparent().replace(inline, anchor)
    return anchor


def _limpar(hf):
    el = hf._element
    ps = el.findall(qn('w:p'))
    for ch in list(el):
        if ps and ch is ps[0]:
            continue
        el.remove(ch)
    if not ps:
        hf.add_paragraph()
    p = hf.paragraphs[0]
    for el in list(p._p):
        if el.tag != qn('w:pPr'):
            p._p.remove(el)
    return p


def _campo_pagina(p, cor, tam=10):
    for tipo, txt in (('begin', None), (None, ' PAGE '), ('separate', None), (None, '1'), ('end', None)):
        r = p.add_run()
        r.font.size = Pt(tam); r.font.bold = True; r.font.color.rgb = RGBColor(*cor)
        if tipo:
            fc = OxmlElement('w:fldChar'); fc.set(qn('w:fldCharType'), tipo); r._r.append(fc)
        elif txt.strip() == 'PAGE':
            it = OxmlElement('w:instrText'); it.set(qn('xml:space'), 'preserve'); it.text = txt; r._r.append(it)
        else:
            r.add_text(txt)


def aplicar_cabecalho_rodape(doc, texto_rodape, ajustar_margens=True):
    """Faixa verde + logo no cabeçalho; linha curva, texto e nº de página no rodapé (todas as seções).
    A 1ª página (capa) fica sem cabeçalho/rodapé."""
    cab, rod = faixa_cabecalho(), linha_rodape()
    for i, s in enumerate(doc.sections):
        s.header_distance = Cm(0.6)
        s.footer_distance = Cm(0.4)
        if ajustar_margens:
            s.top_margin = Cm(3.0)
            s.bottom_margin = Cm(2.4)
            s.left_margin = Cm(2.0)
            s.right_margin = Cm(2.0)
        else:
            s.top_margin = max(s.top_margin, Cm(2.8))
            s.bottom_margin = max(s.bottom_margin, Cm(1.8))
        if i > 0:
            s.header.is_linked_to_previous = False
            s.footer.is_linked_to_previous = False
        hp = _limpar(s.header)
        larg = round(s.page_width.cm, 2) if s.page_width else 21.0
        if abs(larg - 21.0) < 0.2:
            ancorar(hp.add_run(), cab, 21.0, None, 0, 0)
        else:  # seção paisagem: faixa e linha desenhadas na largura da página
            ancorar(hp.add_run(), faixa_cabecalho(larg), larg, None, 0, 0)
        fp = _limpar(s.footer)
        fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        fp.paragraph_format.space_after = Pt(2)
        _campo_pagina(fp, VERDE, 10)
        ft = s.footer.add_paragraph()
        ft.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = ft.add_run(texto_rodape)
        r.font.size = Pt(7.5); r.font.color.rgb = RGBColor(110, 140, 90)
        alt_pg = round(s.page_height.cm, 2) if s.page_height else 29.7
        if abs(larg - 21.0) < 0.2:
            ancorar(fp.add_run(), rod, 21.0, None, 0, alt_pg - 1.75)
        else:
            ancorar(fp.add_run(), linha_rodape(larg), larg, None, 0, alt_pg - 1.75)
        if i == 0:
            s.different_first_page_header_footer = True
            _limpar(s.first_page_header)
            _limpar(s.first_page_footer)


def aplicar_fonte(doc, nome='Arial'):
    for st_name in ('Normal',):
        st = doc.styles[st_name]
        st.font.name = nome
        rpr = st.element.get_or_add_rPr()
        rf = rpr.find(qn('w:rFonts'))
        if rf is None:
            rf = OxmlElement('w:rFonts'); rpr.append(rf)
        for k in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'):
            rf.set(qn(k), nome)
    # remove fontes fixas (Times) de estilos de título herdados do modelo
    for st in doc.styles:
        try:
            rpr = st.element.rPr
        except AttributeError:
            continue
        if rpr is not None:
            rf = rpr.find(qn('w:rFonts'))
            if rf is not None and st.name != 'Normal':
                for k in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'):
                    if rf.get(qn(k)):
                        rf.set(qn(k), nome)
    _fonte_partes(doc, nome)


def _fixar_rfonts(el, nome):
    """Troca toda fonte fixa (Times, Arial MT, fonte do tema) por uma só."""
    for rf in el.iter(qn('w:rFonts')):
        for k in list(rf.attrib):
            if k.lower().endswith('theme') or k.endswith('}hint'):
                del rf.attrib[k]
        for k in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'):
            rf.set(qn(k), nome)


def _fonte_partes(doc, nome):
    """Padrão do documento, números automáticos dos títulos, cabeçalhos e rodapés na mesma fonte do texto."""
    st = doc.styles.element
    dd = st.find(qn('w:docDefaults'))
    if dd is not None:
        rpd = dd.find(qn('w:rPrDefault'))
        if rpd is None:
            rpd = OxmlElement('w:rPrDefault'); dd.insert(0, rpd)
        rpr = rpd.find(qn('w:rPr'))
        if rpr is None:
            rpr = OxmlElement('w:rPr'); rpd.append(rpr)
        if rpr.find(qn('w:rFonts')) is None:
            rpr.insert(0, OxmlElement('w:rFonts'))
        _fixar_rfonts(rpr, nome)
    try:
        _fixar_rfonts(doc.part.numbering_part.element, nome)
    except Exception:
        pass
    for part in doc.part.package.iter_parts():  # cabeçalhos e rodapés, inclusive os herdados do modelo
        if 'header' in str(part.partname) or 'footer' in str(part.partname):
            try:
                _fixar_rfonts(part.element, nome)
            except Exception:
                pass


def fonte_graficos():
    """Gráficos (matplotlib) na mesma família do texto: Arial, ou a Liberation Sans (mesmas medidas) no servidor."""
    import matplotlib
    from matplotlib import font_manager
    tem = {f.name for f in font_manager.fontManager.ttflist}
    fam = [n for n in ('Arial', 'Liberation Sans', 'Arimo', 'Helvetica') if n in tem] + ['DejaVu Sans']
    matplotlib.rcParams['font.family'] = 'sans-serif'
    matplotlib.rcParams['font.sans-serif'] = fam


def numeracao_verde(doc, num_id='3', cor='4E7A0B'):
    """Pinta de verde os números automáticos dos títulos (lista numId 3 do modelo)."""
    try:
        numbering = doc.part.numbering_part.element
    except Exception:
        return
    W_ = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    absid = None
    for n in numbering.findall(W_ + 'num'):
        if n.get(W_ + 'numId') == num_id:
            a = n.find(W_ + 'abstractNumId')
            absid = a.get(W_ + 'val') if a is not None else None
    for an in numbering.findall(W_ + 'abstractNum'):
        if an.get(W_ + 'abstractNumId') != absid:
            continue
        for lvl in an.findall(W_ + 'lvl'):
            if lvl.get(W_ + 'ilvl') not in ('0', '1'):
                continue
            rpr = lvl.find(W_ + 'rPr')
            if rpr is None:
                rpr = OxmlElement('w:rPr'); lvl.append(rpr)
            for old in rpr.findall(W_ + 'color'):
                rpr.remove(old)
            c = OxmlElement('w:color'); c.set(qn('w:val'), cor)
            rpr.append(c)
            ordem = ['rStyle', 'rFonts', 'b', 'bCs', 'i', 'iCs', 'caps', 'smallCaps', 'strike', 'dstrike', 'outline',
                     'shadow', 'emboss', 'imprint', 'noProof', 'snapToGrid', 'vanish', 'webHidden', 'color', 'spacing',
                     'w', 'kern', 'position', 'sz', 'szCs']
            filhos = list(rpr)
            filhos.sort(key=lambda e: ordem.index(e.tag.replace(W_, '')) if e.tag.replace(W_, '') in ordem else 99)
            for e in list(rpr):
                rpr.remove(e)
            for e in filhos:
                rpr.append(e)
