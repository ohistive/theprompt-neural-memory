# Revisão cruzada — Personalized PageRank (`src/pagerank.py`)

- Autor: Gemini via Antigravity (`agy --sandbox --mode plan --effort medium`,
  somente leitura, sem editar arquivos)
- Data: 31/12/2026
- Pacote revisado: cópia isolada só com `src/pagerank.py`, `src/schema.py` e
  `tests/test_pagerank.py` (dados sintéticos, sem dado pessoal)
- Nota: a primeira tentativa falhou por permissão de ferramenta no modo
  headless; a segunda, pedindo leitura sem terminal, respondeu abaixo.

## Resposta do Gemini (íntegra)

### Achados (bugs reais e riscos concretos)

#### 1. [Alto] Teste do hub não prova que o hub não domina vizinhos — no PPR não-direcionado, hubs *amplificam* o próprio score
- **Onde:** `tests/test_pagerank.py`, `src/pagerank.py` (docstring)
- **Cenário reproduzível:**
  - No grafo de `test_hub_de_grau_alto_nao_domina_vizinho_forte` (`semente` ligada a `vizinho_forte` com peso `1.0` e a `hub` que possui 30 folhas com peso `1.0`), basta mudar o peso `(semente, hub)` de `0.2` para `1.0` (pesos iguais) — ou mesmo para `0.35` (quase 3× mais fraco que `vizinho_forte`).
  - **Comportamento errado:** `hub` vence `vizinho_forte`. Como o grafo é não-direcionado, toda massa que sai do `hub` para as 30 folhas volta 100% para o `hub` no passo seguinte, amplificando seu score por $\frac{1}{1 - \frac{30}{30 + w}\alpha^2} \approx 3{,}5\times$ (com $\alpha = 0{,}85$):
    - Para `weight(semente, hub) = 0.35`: $r(\text{hub}) \approx 0{,}907\,\alpha r(\text{semente}) > r(\text{vizinho\_forte}) \approx 0{,}741\,\alpha r(\text{semente})$.
    - Para pesos iguais (`1.0` e `1.0`): $r(\text{hub}) \approx 1{,}662\,\alpha r(\text{semente})$ vs. $r(\text{vizinho\_forte}) = 0{,}500\,\alpha r(\text{semente})$ (mais de 3,3× maior).
  - O teste atual só passa pelo peso 5:1 (`1.0` vs `0.2`); mesmo assim, as 30 folhas *aumentam* o score do hub de $0{,}167\,\alpha r(\text{semente})$ para $0{,}590\,\alpha r(\text{semente})$. A normalização da transição dilui apenas a *saída* do hub (as folhas), não o próprio hub.
- **Correção sugerida:**
  - Se o objetivo for manter PPR puro, corrigir o teste e sua descrição para validar o que a normalização realmente garante: que o hub dilui a propagação para nós *através* dele (folhas/vizinhos de 2 saltos via hub recebem menos do que via nó de grau baixo).
  - Se o requisito de produto for que o próprio hub não domine vizinhos de mesmo peso, aplicar amortecimento de grau no score final ou na transição (documentando o desvio do PPR padrão).

---

#### 2. [Alto] Vazamento temporal de fatos futuros por validação frouxa de `at_date`
- **Onde:** `src/schema.py` (`_check_date`, chamado por `asserted_edges`)
- **Cenário reproduzível:**
  - Aresta `(produto, preco_futuro)` com `valid_from = "2026-10-01"` e `confidence = 0.95`.
  - Entrada: `personalized_pagerank(db, ["produto"], "2026-2-5")` (sem zero à esquerda).
  - **Comportamento errado:** `datetime.strptime("2026-2-5", "%Y-%m-%d")` aceita a data sem erro, e o SQL compara texto lexicograficamente: `'2026-10-01' <= '2026-2-5'` é **verdadeiro** (`'1' < '2'`). O fato futuro de outubro vaza na consulta de fevereiro. (Além disso, `at_date` não-string, como `None`, levanta `TypeError` em vez de `ValueError`.)
- **Correção sugerida:** Em `schema._check_date` (e/ou na validação de `personalized_pagerank`), exigir string no formato estrito `YYYY-MM-DD`:
  ```python
  if not isinstance(value, str):
      raise ValueError("data deve ser string YYYY-MM-DD")
  parsed = datetime.strptime(value, "%Y-%m-%d")
  if parsed.strftime("%Y-%m-%d") != value:
      raise ValueError(f"data fora do formato YYYY-MM-DD: {value!r}")
  ```

---

#### 3. [Médio] Overflow silencioso na normalização de pesos de `seeds` retorna `[]`
- **Onde:** `_personalization` em `src/pagerank.py`
- **Cenário reproduzível:**
  - Banco com nós `"a"` e `"b"`.
  - Entrada: `personalized_pagerank(db, {"a": 1e308, "b": 1e308}, "2026-01-15")`.
  - **Comportamento errado:** Cada peso passa em `_is_number`, `math.isfinite` e `> 0`, mas `total = sum(weights.values())` transborda para `inf`. Todos os `weight / total` viram `0.0`, `rank` permanece zerado e a função retorna `[]` silenciosamente (soma `0.0`, omitindo as sementes). Caso correlato: `{"a": 10**400}` levanta `OverflowError` em `math.isfinite` em vez de `ValueError`.
- **Correção sugerida:** Escalar pelo maior peso antes de somar (`m = max(weights.values())`; `w / m`) ou validar `math.isfinite(total) and total > 0`, e tratar `OverflowError` na conversão para `float` levantando `ValueError`.

---

#### 4. [Baixo] Determinismo dependente da ordem de iteração de `seeds` e de empates no SQL
- **Onde:** `src/pagerank.py`, `src/schema.py` (`asserted_edges`)
- **Cenário reproduzível:**
  - Entrada: `seeds = {"s1", "s2", "s3"}` (um `set`, aceito pelo contrato "iterável de ids") ligados a um nó comum com diferentes pesos de saída, rodando em processos com `PYTHONHASHSEED` distintos (ou quando duas arestas têm o mesmo `weight` e `ORDER BY weight DESC` não tem critério de desempate).
  - **Comportamento errado:** A ordem de chaves em `adjacency` muda; como a soma em ponto flutuante (`new_rank[neighbor] += share * weight`) não é associativa, o score pode divergir em 1 ULP entre execuções, podendo inverter empates exatos no critério `(-kv[1], kv[0])`.
- **Correção sugerida:** Ordenar os nós e vizinhos de `adjacency` por `id` antes do loop de potência (e incluir `edge_id ASC` no `ORDER BY` de `asserted_edges`).

---

### Pontos verificados e corretos
- **Equação do PPR:** reinício `(1 - damping) + damping * dangling`, redirecionamento de nós dangling para o vetor de personalização, conservação de massa ($\sum r = 1$ a cada iteração), convergência em norma L1 (`delta < tol`) e exclusão de componentes desconexos (`score > 0`).
- **Validação de parâmetros numéricos:** `damping`, `tol`, `max_iter`, `top_k` (incluindo rejeição de `bool`, `NaN`, `inf` e limites) e recusa de `str`/`bytes` ou sementes ausentes em `nodes`.
- **Gate epistêmico e `learning_state`:** `asserted_edges` filtra `confidence >= 0.8` e `[valid_from, valid_to)`; `learning_state` só sobrescreve pesos de arestas já retornadas por `asserted_edges` (sem vazamento de fatos de baixa confiança ou expirados), com clamp em `[0, 1]` e descarte seguro de valores `<= 0` ou não-finitos.
- **Demais testes:** os testes de troca de semente, baixa confiança, expiração (com datas `YYYY-MM-DD` válidas), `effective_weight`, sementes múltiplas/ponderadas, semente pendente e `top_k`/validações básicas cobrem corretamente o que afirmam.

## Disposição dos achados (Muse, mesma branch)

1. **Hub — aceito como limite honesto, sem desviar do PPR puro.** O
   teste mantém vizinho forte (1.0) acima do hub fracamente ligado
   (0.2, 30 folhas) e ganhou a asserção do que a normalização garante:
   folha via hub recebe >5× menos que alvo via ponte de grau baixo com
   os mesmos pesos de caminho. Docstring e `docs/pagerank-ativacao.md`
   agora dizem explicitamente que PPR puro não pune o hub em si e que
   o damping de `activate()` é mais forte contra dominância do hub.
   Amortecimento de grau no score fica como decisão de produto futura,
   não como desvio silencioso do algoritmo.
2. **Data frouxa — corrigido na raiz.** `schema._check_date` exige
   string `YYYY-MM-DD` estrita (round-trip), o que fecha o vazamento
   para todos os consumidores de `asserted_edges`/`add_edge`, não só
   para o PPR. Regressão em `test_regressoes_da_revisao_gemini`.
3. **Overflow de pesos — corrigido.** Normalização escala pelo maior
   peso antes de somar; conversão numérica passa por `_finite_float`,
   que recusa int gigante com `ValueError` (também em `damping`/`tol`).
4. **Determinismo — corrigido.** Arestas agregadas em ordem de
   `edge_id`, adjacência com nós/vizinhos ordenados por id e vetor de
   personalização somado em ordem de id; `set` e lista invertida de
   sementes produzem resultado idêntico (regressão no mesmo teste).
   Não foi alterado o `ORDER BY` de `asserted_edges` para não mudar
   comportamento dos outros consumidores; a ordem fixa é aplicada
   dentro de `pagerank.py`.

Suíte após as correções: 73 testes, todos verdes
(`python3 -m unittest discover -s tests -p 'test_*.py'`).
