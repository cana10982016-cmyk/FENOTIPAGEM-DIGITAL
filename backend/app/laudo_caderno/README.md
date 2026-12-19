# Gerador de Relatórios InovaAgro

Entrada: **somente o Caderno de Campo (.docx)**. Saída: Relatório Técnico (.docx) no modelo InovaAgro
(cabeçalho e rodapé com logo, capa, índice, resumo, introdução, material e métodos, resultados, conclusões,
referências, Anexo I, Anexo II e assinatura).

## Uso
    python3 gerar_relatorio.py "Caderno - 177 - EUROFORTE.docx" -o "Relatorio 177.docx"

Opções:
- `--teste "Scott-Knott:10"` ou `--teste "Tukey:5"` quando o Caderno não informa o teste de médias.
- `--textos textos.json` substitui os textos automáticos (titulo, empresa, introducao, objetivo, discussao,
  conclusoes, referencias). Exemplo: `textos_ensaios/177.json`.
- `--sem-eficiencia` (via textos: `"sem_eficiencia": true`) não calcula E (%) de Abbott para doenças.
- `--data-emissao DD/MM/AAAA`.

## O que sai pronto do Caderno
Dados do ensaio, tratamentos e doses, aplicações (datas, horários, clima), delineamento, cronograma, tabelas de
médias com letras, CV e médias, IR (%) de TCH/TAH, eficiência de Abbott (pragas e doenças), coluna de época de
aplicação quando difere entre tratamentos, gráfico e Anexo II de clima, e texto de resultados a partir da estatística.

## O que fica em amarelo (XX)
O que o Caderno não traz (espaçamento é sempre 1,5 m, já fixo no gerador): densidade, tipo de ponta, BBCH, nº de plantas/metros amostrados, empresa
requerente (se não estiver em `empresas.json`), fichas de produtos novos (`produtos.json`) e, em alguns Cadernos,
o teste de médias. O programa lista essas pendências ao terminar.

## Arquivos
- `gerar_relatorio.py`, `caderno.py`: programa.
- `modelo_base.docx`, `logo_inovaagro.png`: modelo visual.
- `produtos.json` (46 fichas), `empresas.json`, `biblioteca_textos.json` (introduções de 12 relatórios; o gerador
  reaproveita a do ensaio mais parecido), `textos_base.json`.
- `validar.py`, `validar_todos.sh`: comparam as tabelas geradas com relatórios prontos.
- `extrair_produtos.py`, `extrair_biblioteca.py`: alimentam a biblioteca a partir de novos relatórios finalizados.
