# Chat em tabela — todos respondem ao mesmo tempo

Ideia de Steven Robert (30/12/2026): o chat linear tem uma limitação
"física" — um texto embaixo do outro, uma mente esperando a fila da outra,
o pensamento se formando na ordem em que é escrito. A tabela escapa disso.

## Desenho

- **Colunas = mentes** (nome + `ModelAdapter`: Muse, GPT, Gemini, template).
- **Linhas = rodadas.** Em cada rodada, todas as mentes recebem a mesma
  pergunta + a linha anterior como contexto mínimo e respondem **em
  paralelo** (`ThreadPoolExecutor`). Ninguém espera ninguém dentro da rodada;
  a rodada seguinte enxerga a linha inteira e reage a ela.
- **Célula = resposta candidata** com procedência (mente, rodada, modelo),
  sanitizada e limitada. Nunca vira fato, sinapse ou comando.
- **Convergência**: termo que aparece em células de mentes diferentes na
  mesma rodada vira hipótese candidata aguardando aprovação humana
  (`chat_convergences`, confiança < 0,8). Concordância entre mentes é sinal,
  não prova.
- Mente que falha ou estoura o timeout vira célula de erro registrada e não
  derruba a rodada. Tetos de mentes/rodadas/caracteres; rodada idempotente.

## Ligação com os pensamentos que falam

Nos pensamentos que falam, um pensamento pergunta ao vizinho e o vizinho
reflete — diálogo em fila, um par por vez. A tabela é o mesmo diálogo em
grade: vários pensamentos falando ao mesmo tempo sobre a mesma pergunta, e
a convergência entre eles alimentando a mesma fila de hipóteses candidatas.
O prompt efetivo decide *o que perguntar*; a tabela decide *quantos pensam
juntos*.

## Exemplo (sintético)

Pergunta: por que a clínica silencia?

| rodada | gemini | gpt | muse |
|---|---|---|---|
| 1 | silêncio é invisibilidade, não desinteresse | invisibilidade e preço pesam juntos | invisibilidade na busca por IA explica o silêncio |

Convergência candidata: `invisibilidade` (3 mentes) — aguardando aprovação
humana. Prova de paralelismo no teste: 4 mentes × 0,3 s respondem a rodada
em ~0,3 s, não 1,2 s.

## Juiz não-votante

Sobre uma rodada respondida, `judge_round` chama um juiz que **não vota**:
mede convergência (a mesma de `chat_convergences`) e discordância lexical
determinística (`1 − Jaccard médio par a par` dos termos, sem eco da
pergunta) e grava síntese candidata em tabela separada
(`chat_judgements`), sem entrar como mente/coluna/convergência. Desenho
inspirado em ReConcile/CVP (MIT), reimplementação própria — fórmula,
casos de borda e limites em `docs/juiz-tabela.md`.
