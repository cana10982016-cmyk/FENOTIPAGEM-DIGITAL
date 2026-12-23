"""Textos do laudo (título, objetivo, introdução, discussão por tabela e conclusões) escritos pela IA (Claude)
a partir do Caderno e dos resultados, no estilo dos textos já escritos em textos_ensaios/<nº>.json.

Uso (dentro do gerador):
    E = Ensaio(ler_caderno(caderno), {})
    tx = escrever(E, teste='Scott-Knott', nivel='10')     # precisa de ANTHROPIC_API_KEY no ambiente

O resultado tem as mesmas chaves dos textos_ensaios/<nº>.json e entra direto em gerar(..., textos=tx).
Os números saem só dos dados enviados; o que o Caderno não traz fica como [XX – ...] para revisar.
"""
import json
import os
import re
from collections import OrderedDict

import conferir
import gerar_relatorio as g

AQUI = os.path.dirname(os.path.abspath(__file__))
MODELO = os.environ.get('LAUDO_IA_MODELO', '').strip() or 'claude-opus-5-5'
VERSAO_PROMPT = '10'  # mude quando o prompt mudar (invalida o cache dos textos já gerados)

SCHEMA = {
    'type': 'object',
    'properties': {
        'titulo': {'type': 'string'},
        'objetivo': {'type': 'string'},
        'introducao': {'type': 'array', 'items': {'type': 'string'}},
        'discussao': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {'chave': {'type': 'string'}, 'paragrafos': {'type': 'array', 'items': {'type': 'string'}}},
                'required': ['chave', 'paragrafos'],
                'additionalProperties': False,
            },
        },
        'conclusoes': {'type': 'array', 'items': {'type': 'string'}},
        'referencias_extra': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['titulo', 'objetivo', 'introducao', 'discussao', 'conclusoes', 'referencias_extra'],
    'additionalProperties': False,
}

SISTEMA = """Você é o engenheiro agrônomo que redige os laudos de experimentação agrícola da InovaAgro Consultoria Agrícola \
(ensaios de campo em cana-de-açúcar, em Campo Florido/MG). Escreva em português do Brasil, no registro técnico-científico \
dos laudos de exemplo: frases completas, terceira pessoa, sem marcadores, sem negrito, sem markdown.

Regras de conteúdo:
- Use SOMENTE os números dos dados do ensaio (médias, letras, CV, IR, E%, clima, datas). Não invente valores, \
tratamentos, doses, épocas nem observações de campo. Números com vírgula decimal, como nos dados.
- Diferença estatística só existe quando as letras do teste de médias diferem. Sem letras diferentes, diga que os \
tratamentos foram estatisticamente semelhantes e trate as diferenças como numéricas.
- A discussão deve interpretar, como nos exemplos: por que o resultado aconteceu (fisiologia da cultura, modo de ação \
dos produtos, clima do período, época/estádio da aplicação, pressão da praga ou doença), o que ele implica na prática, \
e quando não houver diferença, o que o CV permite detectar. Comportamentos sem explicação biológica (ex.: altura que \
diminui) devem ser apontados com cautela, com [XX – conferir ...].
- O espaçamento entre linhas é sempre 1,5 m. O que os dados não trazem e o texto precisar (histórico da área, nota de campo) fica como \
[XX – descrição curta] para o responsável revisar. Prefira omitir a especular.
- Cite literatura só quando tiver certeza de que a obra existe e diz aquilo (autores consagrados da área). Cada obra \
citada no texto como (AUTOR, ano) entra em referencias_extra, no formato ABNT dos exemplos. Na dúvida, não cite.
- Se houver <literatura_recente>, use de 2 a 5 desses artigos, na introdução e na discussão, com a chamada exatamente como \
em "citacao". Afirme só o que está em "frase" e "estudo", com suas palavras, e compare com o resultado deste ensaio \
(concorda, difere e por quê). Não use o artigo como prova de que o produto testado funciona, nem cite o que não se aplica. \
Prefira esses artigos aos textos antigos quando tratarem do mesmo assunto. Só quando "estudo" diz "Lido na íntegra" as \
tabelas do artigo foram conferidas; nos demais, só o resumo foi lido: cite com mais cautela.
- Siga o padrão dos artigos científicos atuais: tamanho do efeito (unidade e %) junto da significância, CV quando ajudar a \
interpretar, separação entre o que foi medido e o que é hipótese ("possivelmente", "pode estar relacionado a"), e a \
ressalva de que o resultado vale para as condições avaliadas (local, safra, variedade).
- Discuta como um bom artigo científico, sem alongar o texto: cada variável tem um resultado que importa. Siga a ordem \
afirmação, número que a sustenta, explicação, comparação com a literatura (quando houver) e implicação prática. A tabela já \
mostra os valores: não os repita tratamento por tratamento.
- Ligue as variáveis entre si. Na colheita, diga qual componente acompanhou a produtividade (perfilhos, altura, diâmetro) e, \
como TAH = TCH x ATR, se o açúcar por hectare veio mais dos colmos ou da qualidade. Mostre também as contrapartidas \
(ex.: maturador com mais ATR e menos crescimento) e o que NÃO mudou.
- A explicação fisiológica precisa passar por algo que o ensaio mediu ou registrou (perfilhos, altura, ATR, chuva, pressão \
da praga). Mecanismo que não foi medido é hipótese e deve ser escrito como tal. Antes de atribuir o efeito ao produto, \
considere outras causas visíveis nos dados: chuva ou seca perto da aplicação, manejo comum a todos, diferença já na prévia.
- Compare com a literatura pelo tamanho do efeito e explique a diferença (dose, ciclo, variedade, solo, clima). Resultado \
contrário também deve ser citado.
- A ressalva deve ser específica deste ensaio (ex.: um único corte, sem análise foliar, pressão baixa da praga) e, quando \
útil, dizer qual avaliação responderia à dúvida. Evite a frase genérica "mais estudos são necessários".
- Antes de escrever que um tratamento "aumentou", "reduziu" ou "favoreceu" algo, confira as letras dos dois tratamentos \
comparados. Se o resultado contrariou o esperado, diga isso e aponte a causa mais provável.
- Falta de diferença estatística é evidência limitada, e não prova de que o produto não funciona. Em cana, efeito de adubação \
pode aparecer só depois de alguns cortes: se o ensaio tem um corte, diga isso quando ajudar a interpretar.
- Um indicador pode melhorar pelo motivo errado: ATR maior com TCH menor pode refletir seca ou crescimento restrito, e não \
ganho do manejo. Verifique isso antes de chamar de benefício.
- Quando a tabela trouxer "diferença mínima aproximada" e não houver diferença estatística, use-a para dizer o que o ensaio \
consegue enxergar (ex.: com esse CV, só diferenças acima de cerca de 15% seriam detectadas). É aproximação: escreva "cerca de".
- "Semelhante ao padrão com dose menor" só indica economia de adubo se a área respondeu à adubação, isto é, se o padrão superou \
a testemunha sem adubo. Se nem o padrão diferiu, a área já supria o nutriente e a comparação não separa os produtos.
- Em adubação e bioestimulante, relacione o resultado à chuva das semanas seguintes à aplicação e à época da avaliação: até \
cerca de 135 dias após o corte a soca acumula pouca biomassa, e avaliações iniciais mostram pouco do efeito.
- Ao citar resultado da literatura que variou entre locais ou anos, dê a faixa ou diga onde não houve resposta, e não só o \
maior valor ("até 28%"). Estudo em vaso, viveiro ou simulação é identificado como tal e não prova efeito em campo.
- Evite: definição de livro no lugar de interpretação, tendência sem diferença estatística tratada como efeito, e conclusão \
mais forte que os dados. As conclusões respondem ao objetivo.
- Refira-se aos tratamentos como T1, T2... com o nome do produto e a dose quando ajudar a leitura. T1 é a \
testemunha (ou o padrão, se o nome disser).

Modo de escrever do Leandro (responsável técnico), visto nos laudos assinados:
- Abra cada variável indo direto ao resultado ("De acordo com a Tabela {TAB}, ...", "Verifica-se que ...", \
"O rendimento de colmos por área variou de X a Y ton.ha⁻¹ e não foi influenciado de forma estatística ...") e feche com o \
significado agronômico ("Esse comportamento pode ser atribuído a ...", "Esse fato sugere ...").
- Avaliação prévia sem diferença: diga que as parcelas eram homogêneas e que as diferenças posteriores decorrem dos manejos.
- Sem diferença estatística: diga isso primeiro e só depois aponte a tendência numérica ("Ainda assim, ...", "Contudo, vale \
destacar que ...", "tendeu a", "numericamente"), com o tratamento, o valor e o incremento. Nunca apresente ganho só numérico \
como superioridade comprovada, nem nas conclusões, mesmo que algum exemplo antigo o faça.
- Efeito que aparece numa época e some depois: chame de pontual ou não persistente e explique (compensação da cultura, \
autodesbaste, perda de ação residual).
- Pragas, doenças e daninhas: comente a pressão do alvo, o período de maior eficácia (%), a duração do residual e ligue a \
queda da população à redução dos danos.
- Qualidade: compare o ATR com o mínimo exigido pelas indústrias (135-145 Kg.ton⁻¹) quando fizer sentido. Quando houver esses dados, \
use também as referências do CONSECANA (POL acima de 14%, ºBrix acima de 18%, pureza acima de 85%, açúcares redutores \
abaixo de 0,8%).
- No último parágrafo da última variável, sintetize o ensaio ("Diante dos resultados discutidos, ...") e registre a ressalva \
cabível (posicionamento, dose, espécie-alvo, condições do ambiente).
- Conclusões: a) efeito geral; b) resultado principal com números; c) posicionamento ou manejo que mais se destacou.
- Antes de concluir, confira se os tratamentos permitem a afirmação, mesmo que algum exemplo antigo não o faça:
  - "sinergia" só quando houver tratamento com cada produto isolado e a mistura superar os isolados com letras diferentes; \
sem isso, diga no máximo que os produtos foram compatíveis com o manejo;
  - dose maior só é "vantajosa" ou recomendada com diferença estatística entre as doses; sem isso, é tendência numérica a \
ser confirmada em novos ensaios;
  - se a testemunha absoluta for semelhante aos demais, diga isso na conclusão e não atribua produtividade ou qualidade aos produtos;
  - se o padrão de mercado ou outro concorrente for estatisticamente superior em alguma variável, a conclusão registra isso;
  - teor de nutriente que também sobe na testemunha não é efeito só do produto.
- Varie a abertura dos parágrafos; não repita "Na Tabela X estão dispostos os dados" em todas as variáveis. Corrija a \
gramática: imite o raciocínio e o tom dos exemplos, não os erros de concordância ou digitação.

Formato de cada campo:
- titulo: em MAIÚSCULAS, no padrão dos títulos dos exemplos, terminando com o nome científico da cultura \
"(Saccharum officinarum L.)" (este trecho fica como está).
- objetivo: uma frase que começa com "Avaliar a eficiência e praticabilidade".
- introducao: 3 a 5 parágrafos (cultura, problema/alvo ou demanda nutricional, produtos avaliados e modo de ação, \
justificativa do ensaio). Pode adaptar o texto de introdução de referência, sem copiar trechos que não se apliquem.
- discussao: um item para CADA chave listada em "Tabelas do relatório", na mesma ordem, com 1 a 4 parágrafos. \
O texto vem antes da tabela: no 1º parágrafo cite a tabela como "Tabela {TAB}" e, no fim do último, a figura \
como "(Figura {FIG})" — escreva {TAB} e {FIG} literalmente, que o gerador troca pelos números.
- conclusoes: 3 a 5 itens "a) ...;", "b) ...;", o último terminando em ponto. Diretas, com os números principais.
- referencias_extra: as obras citadas na introdução e na discussão, menos as de <literatura_recente>, que o gerador \
inclui sozinho (pode ficar vazia)."""


def _f(x, casas=1):
    return g.fmt(x, casas) if x is not None else '-'


def _ir(v, v1):
    return max(0.0, (v / v1 - 1) * 100) if v is not None and v1 else None


def chaves_blocos(E):
    """Chave de cada tabela de resultados como o gerador procura em discussao_blocos (tipo; nome quando o tipo se repete)."""
    tipos = [b['tipo'] for b in E.blocos]
    out = []
    for b in E.blocos:
        k = b['tipo']
        if (tipos.count(k) > 1 or k in ('praga', 'outra')) and b.get('nome'):
            k = b['nome']
        out.append((k, b))
    return out


def _nome_bloco(b):
    v = g.VAR[b['tipo']]
    return b.get('nome') or v.get('titulo') or v.get('nome') or b['cols'][0]['grupo']


def _tabela(E, b, nivel=5):
    trats = list(E.T)
    T1 = E.t_test
    linhas = []
    for c in b['cols']:
        if c['ir']:
            continue
        rot = f'{c["grupo"]} – {c["sub"]}'
        if c.get('e'):
            vals = '; '.join(f'T{t}: {_f(c["vals"].get(t))}' for t in trats if t != T1 and c['vals'].get(t) is not None)
            linhas.append(f'  {rot} – Eficiência de controle E (%) Abbott: {vals}')
            continue
        v1 = (c['vals'].get(T1) or {}).get('v')
        partes = []
        for t in trats:
            x = c['vals'].get(t)
            if not x:
                continue
            s = f'T{t}: {x["txt"]} {x["letra"]}'.strip() + ('*' if x.get('nao_normal') else '')
            if t != T1 and v1:
                s += f' (IR {_f(_ir(x["v"], v1), 1)}%)'
            partes.append(s)
        per = c['per'] or {}
        quando = f' [{per.get("data")}]' if per.get('data') else ''
        extra = []
        if c['media']:
            extra.append(f'média {c["media"]["txt"]}')
        if c['cv']:
            extra.append(f'CV {c["cv"]["txt"]}%')
            letras = [set(x['letra'].lower()) for x in c['vals'].values() if x and x.get('letra')]
            dm = conferir.dif_minima(c['cv'].get('v'), E.c.get('n_rep'), len(E.T), float(nivel))
            if dm and not any(not a & b for a in letras for b in letras):
                extra.append(f'diferença mínima aproximada {_f(dm)}% da média')
        linhas.append(f'  {rot}{quando}: ' + '; '.join(partes) + (f' | {", ".join(extra)}' if extra else ''))
    return '\n'.join(linhas)


def _clima_mensal(clima):
    meses = OrderedDict()
    for d in clima or []:
        dd = g.pdata(d.get('data', ''))
        if not dd:
            continue
        m = meses.setdefault((dd.year, dd.month), {'prec': 0.0, 'tmin': [], 'tmax': [], 'ur': [], 'dias': 0})
        m['prec'] += d.get('prec') or 0
        m['dias'] += 1
        for k in ('tmin', 'tmax', 'ur'):
            if d.get(k) is not None:
                m[k].append(d[k])
    nomes = 'jan fev mar abr mai jun jul ago set out nov dez'.split()
    out = []
    for (a, mm), m in meses.items():
        med = lambda xs: _f(sum(xs) / len(xs)) if xs else '-'  # noqa: E731
        out.append(f'  {nomes[mm - 1]}/{a} ({m["dias"]} dias com dados): chuva {_f(m["prec"])} mm; Tmín média {med(m["tmin"])} °C; '
                   f'Tmáx média {med(m["tmax"])} °C; UR média {med(m["ur"])}%')
    return '\n'.join(out)


def contexto(E, tipo, teste, nivel):
    """Tudo o que a IA precisa saber do ensaio, em texto."""
    c = E.c
    lib = g.carregar_json('produtos.json')
    L = [f'Ensaio: {c.get("mapa", "")} – {c.get("titulo_caderno", "")}',
         f'Tipo de ensaio (estimado pelo gerador): {tipo}',
         f'Cultura: {c.get("cultura", "")}; variedade {c.get("cultivar") or "XX"}; plantio/corte {c.get("data_plantio") or "XX"}; '
         f'safra {c.get("safra", "")}',
         f'Local: {c.get("local", "")}, {c.get("municipio", "")}/MG; altitude {c.get("alt", "")}',
         f'Delineamento: {c.get("delineamento", "")}; {len(E.T)} tratamentos; {c.get("n_rep", "")} repetições; parcela {c.get("tamanho_parcela", "")}',
         f'Teste de médias: {teste} a {nivel}% (médias seguidas da mesma letra não diferem; sem letras = sem diferença)',
         'Épocas: DA1A = dias após a 1ª aplicação; DAI = dias após a instalação; DAP = dias após o plantio; Prévia = antes da aplicação.',
         'IR (%) = incremento relativo à testemunha T1 (negativo aparece como 0,0 nas tabelas). '
         '"*" = dados que não atenderam à normalidade.',
         f'T{E.t_test} é ' + ('a testemunha.' if E.test_absoluta else 'o tratamento padrão de referência (não é uma testemunha sem aplicação).'),
         '', 'Tratamentos:']
    for t, d in E.T.items():
        prods = '; '.join(p['produto'] + (f' {p["dose"]}' if p.get('dose') not in (None, '', '-') else '') +
                          (f' (época {p["timing"]}, modo {p.get("modo", "-")})' if p.get('timing') not in (None, '', '-') else '')
                          for p in d['prods'])
        L.append(f'  T{t}: {d["nome"]} | produtos e doses p.c./ha: {prods} | aplicação: {d["aplic"]}')
    if E.base_prods:
        L.append(f'  Manejo comum a todos os tratamentos: {g.lista_pt(E.base_prods)}')
    if E.granulado:
        L.append('  Produtos granulados aplicados no sulco de plantio.')
    fichas = []
    for p in E.produtos:
        key = re.sub(r'[^A-Z0-9]', '', p['produto'].upper())
        k = next((k for k in lib if k == key or k.startswith(key) or key.startswith(k)), None)
        if k:
            fichas.append(f'  {lib[k]["nome"]}: ' + '; '.join(f'{a}: {b}' for a, b in lib[k]['campos'].items() if b and 'XX' not in b))
        elif p.get('ia') not in (None, '', '-'):
            fichas.append(f'  {p["produto"]}: ingrediente ativo {p["ia"]}; formulação {p.get("form", "-")}; concentração {p.get("conc", "-")}')
    if fichas:
        L += ['', 'Fichas dos produtos:'] + fichas
    if E.ap:
        L += ['', 'Aplicações:']
        for a in E.ap:
            L.append(f'  {a["letra"]}: {a["data"]} – estádio {a["bbch"] or "XX"}; {a["tipo"]}; temperatura {_f(a["temp"])} °C; '
                     f'UR {_f(a["ur"], 0)}%; vento {_f(a["vento"])} km/h; solo {a["solo"]}; calda {a["volume"] or "XX"} L/ha')
    cl = _clima_mensal(c.get('clima'))
    if cl:
        L += ['', 'Clima no período (estação da área):', cl]
    L += ['', 'Tabelas do relatório (chave: dados por época; valores por tratamento com letras do teste):']
    for k, b in chaves_blocos(E):
        L.append(f'- chave "{k}" – {_nome_bloco(b)}')
        L.append(_tabela(E, b, nivel))
    if getattr(E, 'pendentes', None):
        L += ['', 'Avaliações ainda sem dados (o ensaio está em andamento; não discutir como concluídas): ' +
              '; '.join(f'{v} {p}' for v, p, _ in E.pendentes)]
    return '\n'.join(L)


PARENTES = {'maturador': ['bioestimulante'], 'biologico': ['fertilizante', 'bioestimulante'],
            'fertilizante': ['biologico', 'bioestimulante'], 'bioestimulante': ['fertilizante', 'biologico'],
            'inseticida': ['fungicida'], 'fungicida': ['inseticida'], 'herbicida': ['inseticida']}


def exemplos_assinados(tipo, n=3, exs=None):
    """Discussões e conclusões de laudos assinados: mesmo tipo primeiro, depois tipos parecidos, e os mais recentes antes.
    exs é a lista guardada no banco do app; sem ela, vale o arquivo exemplos_escrita.json (que não vai para o repositório).
    Sem nenhum dos dois, devolve lista vazia e ficam só os textos_ensaios."""
    if not exs:
        try:
            with open(os.path.join(AQUI, 'exemplos_escrita.json'), encoding='utf8') as f:
                exs = json.load(f)
        except (OSError, ValueError):
            return []
    ordem = [tipo] + PARENTES.get(tipo, [])
    pos = lambda e: ordem.index(e['tipo']) if e['tipo'] in ordem else len(ordem)  # noqa: E731
    return sorted(exs, key=lambda e: (pos(e), -e['ano']))[:n]


def exemplos(E, tipo, n=2):
    """Textos já escritos de outros ensaios, os de mesmo tipo primeiro (o próprio ensaio fica de fora)."""
    pasta = os.path.join(AQUI, 'textos_ensaios')
    if not os.path.isdir(pasta):
        return []
    m = re.match(r'\s*(\d+)', E.c.get('mapa', ''))
    proprio = m.group(1) if m else None
    cands = []
    for f in sorted(os.listdir(pasta)):
        if not f.endswith('.json') or f[:-5] == proprio:
            continue
        try:
            d = json.load(open(os.path.join(pasta, f), encoding='utf8'))
        except (OSError, ValueError):
            continue
        if not d.get('discussao_blocos'):
            continue
        cands.append((0 if d.get('tipo') == tipo else 1, -len(d['discussao_blocos']), f, d))
    cands.sort(key=lambda x: x[:3])
    out = []
    for _, _, f, d in cands[:n]:
        ex = {k: d[k] for k in ('titulo', 'objetivo', 'discussao_blocos', 'conclusoes') if k in d}
        # os avisos ao revisor ([XX – ...]) são daquele ensaio e não fazem parte do texto
        out.append({'ensaio': f[:-5], **json.loads(re.sub(r' ?\[XX[^\]"]*\]', '', json.dumps(ex, ensure_ascii=False)))})
    return out


def _literatura(E, tipo):
    """Artigos recentes do ensaio, menos os que têm a mesma chamada (AUTOR, ano) de outra obra da introdução de referência."""
    ref = g.escolher_texto_base(E, tipo) or {}
    intro, refs = ' '.join(ref.get('introducao') or []), ref.get('referencias') or []
    return [r for r in g.referencias_recentes(E, tipo, 10) if r['citacao'] not in intro or r['abnt'] in refs]


def mensagem(E, tipo, teste, nivel, assinados=None):
    """Texto do pedido: exemplos de estilo, introdução de referência e os dados do ensaio."""
    partes = []
    ass = exemplos_assinados(tipo, exs=assinados)
    if ass:
        partes.append('<laudos_assinados>\nDiscussões e conclusões de laudos assinados pelo Leandro, com os produtos '
                      'trocados por nomes genéricos. São a referência de escrita; os números, produtos e resultados deles '
                      'NÃO valem para este ensaio:\n' + json.dumps(ass, ensure_ascii=False, indent=1) + '\n</laudos_assinados>')
    exs = exemplos(E, tipo, 1 if ass else 2)
    if exs:
        partes.append('<exemplos_de_estilo>\nTexto de outro ensaio no formato pedido, com {TAB} e {FIG} (os números '
                      'dele NÃO valem para este ensaio):\n' + json.dumps(exs, ensure_ascii=False, indent=1) +
                      '\n</exemplos_de_estilo>')
    ref = g.escolher_texto_base(E, tipo)
    if ref:
        refs = ref.get('referencias') or []
        partes.append(f'<introducao_de_referencia relatorio="{ref["relatorio"]}">\n' + '\n\n'.join(ref['introducao']) +
                      ('\n\nReferências desse texto (se mantiver a chamada, copie a referência daqui):\n' + '\n'.join(refs) if refs else '') +
                      '\n</introducao_de_referencia>')
    rec = _literatura(E, tipo)
    if rec:
        partes.append('<literatura_recente>\n' + json.dumps(
            [{k: r[k] for k in ('citacao', 'frase', 'estudo')} for r in rec], ensure_ascii=False, indent=1) +
            '\n</literatura_recente>')
    partes.append('<dados_do_ensaio>\n' + contexto(E, tipo, teste, nivel) + '\n</dados_do_ensaio>')
    chaves = [k for k, _ in chaves_blocos(E)]
    partes.append('Escreva título, objetivo, introdução, discussão (um item para cada chave, nesta ordem: '
                  + ', '.join(f'"{k}"' for k in chaves) + ') e conclusões deste ensaio.')
    return '\n\n'.join(partes)


def _cliente():
    import anthropic  # noqa: PLC0415 — só quando a IA é usada
    return anthropic.Anthropic()


def escrever(E, teste, nivel, tipo=None, client=None, modelo=None, assinados=None):
    """Chama o Claude e devolve os textos no formato de textos_ensaios/<nº>.json (com 'textos_ia': True)."""
    tipo = tipo or g.tipo_ensaio(E)
    client = client or _cliente()
    with client.beta.messages.stream(
        model=modelo or MODELO,
        max_tokens=32000,
        betas=['server-side-fallback-2026-07-01'],
        fallbacks='default',
        thinking={'type': 'adaptive'},
        output_config={'effort': 'high', 'format': {'type': 'json_schema', 'schema': SCHEMA}},
        system=SISTEMA,
        messages=[{'role': 'user', 'content': mensagem(E, tipo, teste, nivel, assinados)}],
    ) as stream:
        resp = stream.get_final_message()
    if resp.stop_reason == 'refusal':
        raise RuntimeError('a IA recusou o pedido')
    if resp.stop_reason == 'max_tokens':
        raise RuntimeError('o texto da IA ficou incompleto (limite de tamanho)')
    texto = next((b.text for b in resp.content if b.type == 'text'), '')
    d = json.loads(texto)
    return converter(E, d)


def converter(E, d):
    """Resposta da IA → chaves que o gerador usa; descarta chaves de discussão que não existem no ensaio."""
    validas = {k for k, _ in chaves_blocos(E)}
    disc = OrderedDict()
    for item in d.get('discussao', []):
        k = item.get('chave', '')
        ps = [p.strip() for p in item.get('paragrafos', []) if p.strip()]
        if k in validas and ps:
            disc[k] = ps
    out = {'textos_ia': True, 'discussao_blocos': disc}
    for k in ('titulo', 'objetivo'):
        if (d.get(k) or '').strip():
            out[k] = d[k].strip()
    for k in ('introducao', 'conclusoes', 'referencias_extra'):
        xs = [x.strip() for x in d.get(k, []) if x.strip()]
        if xs:
            out[k] = xs
    # artigos da biblioteca citados no texto: a referência completa sai sempre da biblioteca, não da memória da IA
    corpo = ' '.join(out.get('introducao', []) + [p for ps in disc.values() for p in ps] + out.get('conclusoes', []))
    citados = [r for r in _literatura(E, g.tipo_ensaio(E)) if r['citacao'] in corpo]
    if citados:
        dois = {r['abnt'].split('DOI: ')[-1].rstrip('.') for r in citados}
        out['referencias_extra'] = ([x for x in out.get('referencias_extra', []) if not any(doi in x for doi in dois)]
                                    + [r['abnt'] for r in citados])
    return out
