# Personalized PageRank como ativação complementar

`src/pagerank.py` adiciona `personalized_pagerank(db, seeds, at_date, ...)`
como segundo motor de ativação, ao lado do `schema.activate()`.

## Crédito

A ideia de usar Personalized PageRank (PPR) ponderado sobre o grafo de
memória para recuperar nós associados às sementes da consulta foi
inspirada no **HippoRAG** (licença MIT). Foi absorvido só o algoritmo:
esta é uma reimplementação própria, em Python stdlib, sem código copiado
do HippoRAG e sem o embedder deles — as sementes aqui são ids de nós já
resolvidos, não vetores de texto.

## Como funciona aqui

- Só fatos afirmáveis propagam: confiança >= 0,8 e vigentes em
  `at_date` (via `schema.asserted_edges`). Fato de baixa confiança ou
  expirado não cria caminho; o nó só ligado por ele fica ausente.
- Grafo não-direcionado ponderado: a sinapse propaga nos dois sentidos,
  como em `activate()`. Arestas paralelas entre o mesmo par somam.
- Peso da aresta é o `effective_weight` de `learning_state` quando
  existe (limitado a [0, 1]; peso final <= 0 não propaga), senão o
  `weight` da aresta. Peso continua sendo saliência, nunca verdade.
- Sementes múltiplas (ids com peso igual, repetição acumula, ou
  mapeamento `id -> peso`) viram vetor de personalização normalizado.
  Semente inexistente é recusada com `ValueError`.
- `damping` (default 0,85, validado em (0, 1)) é a probabilidade de
  seguir uma sinapse em vez de reiniciar numa semente. Iteração de
  potência até a variação L1 ficar abaixo de `tol` (default 1e-6) ou
  bater `max_iter` (default 100) — sem convergência, devolve a última
  distribuição, sem fingir que convergiu.
- Nó pendente (dangling) não vaza massa: a massa dele volta às
  sementes na proporção da personalização.
- Resultado determinístico: lista de `(node_id, score)` por score
  decrescente, desempate por id; `top_k` opcional corta a lista.

## Diferença para `activate()`

`activate()` propaga por saltos com hub damping explícito
(`1/log(2+grau)`), poda top-K por salto e ganho máximo por nó: local e
rápido, mas depende do número de saltos e não acumula evidência de
caminhos múltiplos. O PPR é a distribuição estacionária de um passeio
aleatório com reinício nas sementes: a massa recircula até convergir,
caminhos múltiplos acumulam, e a normalização da transição dilui a
propagação *através* do hub (cada folha dele recebe pouco). Mas PPR
puro não pune o hub em si: no grafo não-direcionado a massa das folhas
volta para ele, então hub ligado tão forte quanto um vizinho comum
pode vencê-lo — contra dominância do hub, o damping explícito de
`activate()` é mais forte (achado da revisão Gemini registrada em
`docs/revisao-gemini-pagerank.md`). Os dois coexistem; nenhum substitui
o outro sem medição.

## Limites honestos

- Sem benchmark comparando PPR × `activate()` em recuperação real:
  os testes provam propriedades do algoritmo em grafos sintéticos
  rotulados, não qualidade de lembrança. Número de qualidade só entra
  com benchmark sem vazamento de gabarito (item 5 do ROADMAP).
- O grafo inteiro afirmável é carregado em memória a cada chamada;
  para grafos grandes falta recorte por ego-network/índices (item 2
  do ROADMAP continua aberto nesse ponto).
- Direção e tipo da relação são ignorados na propagação (sinapse
  simétrica), como em `activate()`; relação assimétrica forte pode
  vazar ativação no sentido "errado".
- Score é saliência relativa às sementes, não probabilidade de o fato
  ser verdade nem confiança: a confiança já foi aplicada como gate.
- Leitura pura: nada é escrito, reforçado ou apagado por esta função.
