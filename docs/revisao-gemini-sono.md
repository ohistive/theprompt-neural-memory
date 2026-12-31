Revisão de [sono.py](file:///tmp/rev-sono/sono.py) e [test_sono.py](file:///tmp/rev-sono/test_sono.py), organizada por severidade e tema.

---

### 1. Bugs reais (corretude)

1. **`evidence` inverte as relações e fabrica direção falsa** — [sono.py](file:///tmp/rev-sono/sono.py#L123-L138)
   - `key = (min(a, b), max(a, b), bridge)` ordena `a` e `b`, mas salva `(score, ea, eb)` sem inverter `ea`/`eb` quando `a > b`. Quando `a > b`, `ea['rel']` (aresta do antigo `a`) é atribuído ao novo `node_a` (antigo `b`). Isso inclusive acontece no próprio `test_sono.py` (`busca_ia` e `clinica`).
   - `adjacency` é não-direcionada, mas a string sempre imprime `f"{a} -{ea['rel']}-> {bridge} <-{eb['rel']}- {b}"`, mesmo quando a aresta real no grafo sai de `bridge`. Como a evidência vai para aprovação humana, isso induz o revisor ao erro.

2. **`prune()` decai sinapses que o `replay()` acabou de fortalecer** — [sono.py](file:///tmp/rev-sono/sono.py#L84-L99)
   - A docstring promete decair sinapses *"sem uso recente"*, mas `prune()` ignora `last_used` e `uses` e aplica `DECAY_PER_SLEEP` em **todas** as arestas afirmáveis.
   - No `sleep_cycle()` (`replay` -> `prune` -> `dream`), uma aresta com peso `0.95` coativada **toda noite** ganha `0.05 * (1 - w)` e perde `2%` logo em seguida — convergindo para ~`0.71` em vez de se manter alta.

3. **`top_n` congela o `dream()` para sempre** — [sono.py](file:///tmp/rev-sono/sono.py#L128-L141)
   - `ranked = sorted(...)[:top_n]` corta os `top_n` globais **antes** de excluir hipóteses já existentes na tabela `hypotheses`.
   - Assim que os 5 melhores pares entram na tabela (mesmo rejeitados ou aguardando revisão), todas as noites seguintes selecionam os mesmos 5, batem em `INSERT OR IGNORE` e retornam `[]`. O candidato #6 em diante nunca é proposto.

4. **`replay()` processa episódios futuros e fora de ordem** — [sono.py](file:///tmp/rev-sono/sono.py#L62-L81)
   - `SELECT * FROM episodes WHERE processed=0` não filtra `happened_at <= at_date` nem ordena por `happened_at`.
   - Episódios posteriores a `at_date` são marcados `processed=1` usando o grafo de uma data anterior (perdendo arestas criadas depois).
   - Sem `ORDER BY happened_at`, um episódio mais antigo pode sobrescrever `last_used` com uma data anterior à de um episódio mais recente.

5. **`dream()` ignora o `learning_state` (`effective_weight`)** — [sono.py](file:///tmp/rev-sono/sono.py#L124)
   - O score usa `ea["weight"] * eb["weight"]` direto de `schema.asserted_edges`. Todo o efeito de `replay` e `prune` sobre saliência não influencia os sonhos (a menos que `asserted_edges` já devolva `effective_weight` no campo `weight`, caso em que `_learning_row` estaria corrompendo `base_weight` ao inicializar).

---

### 2. Explosão combinatória e Hubs

- **Custo $O(d^2)$ em CPU e RAM antes de penalizar hubs** — [sono.py](file:///tmp/rev-sono/sono.py#L117-L127)
  - `dream()` gera todos os $\binom{d}{2}$ pares de vizinhos de cada `bridge` e guarda tudo no dict `candidates` em memória. Um único hub com grau 5.000 gera ~12,5 milhões de iterações/chaves por noite (risco de OOM/timeout).
  - O damping `1 / math.log(2 + degree)` é aplicado só no score, não evita o loop quadrático, e é fraco (grau 100 ainda mantém ~`0.22` de fator; grau 1000 mantém ~`0.15`). Falta teto de grau para pontes (`max_bridge_degree`), limiar mínimo de score, ou `heapq.nlargest` / corte de vizinhos top-$k$ por ponte.
- **Self-loops e multiarestas inflam `degree` e multiplicam iterações** — [sono.py](file:///tmp/rev-sono/sono.py#L110-L116)
  - Se `src == dst`, a aresta entra duas vezes em `adjacency[src]` e soma `+2` em `degree`.
  - Múltiplas arestas entre o mesmo par `(u, v)` entram todas em `neighbours` e inflam `degree[bridge]`, penalizando nós que têm muitas relações com poucos vizinhos e multiplicando o custo do loop duplo.
- **`replay()` também é $O(|nodes|^2)$ sem deduplicação** — [sono.py](file:///tmp/rev-sono/sono.py#L68-L71)
  - Episódios com `node_ids` contendo nós repetidos (ex.: `["a", "a", "b"]`) fortalecem e incrementam `uses` múltiplas vezes no mesmo episódio.

---

### 3. Duplicatas e Governança (confiança >= 0.8 e humano no comando)

- **Mesmo par `(node_a, node_b)` ocupa todos os slots via pontes diferentes** — [sono.py](file:///tmp/rev-sono/sono.py#L27-L37)
  - A restrição é `UNIQUE(node_a, node_b, bridge)`. Se `A` e `B` compartilham 5 pontes, o mesmo par consome todo o `top_n=5` e volta a ser sugerido por outra ponte mesmo depois de um humano rejeitar `(A, B)`.
- **Contrato de governança só existe no comentário** — [sono.py](file:///tmp/rev-sono/sono.py#L27-L37)
  - A docstring diz que *"hipótese nasce com confiança baixa"*, mas `hypotheses` não tem coluna `confidence`, nem `CHECK` em `status`, nem trava contra promoção automática.
  - O filtro `confidence >= 0.8` depende 100% de `schema.asserted_edges(db, at_date)` sem nenhuma guarda local em `sono.py` (se `asserted_edges` retornar alguma aresta `< 0.8` ou mudar de contrato, entra direto em `replay`, `prune` e `dream`).

---

### 4. Idempotência e Transações

- **`ensure(db)` quebra transações externas** — [sono.py](file:///tmp/rev-sono/sono.py#L41-L42)
  - `db.executescript(DDL)` em `sqlite3` executa um **`COMMIT` implícito** antes de rodar o DDL. Qualquer transação aberta pelo chamador é commitada no meio.
- **`sleep_cycle()` não é atômico** — [sono.py](file:///tmp/rev-sono/sono.py#L145-L150)
  - São 3 transações separadas (`replay`, `prune`, `dream`) + 2 chamadas a `ensure(db)`. Se `dream()` falhar (ex.: `SQLITE_BUSY` ou erro de FK), `replay` e `prune` já foram commitados.
- **`prune()` não é idempotente** — [sono.py](file:///tmp/rev-sono/sono.py#L84-L99)
  - Rodar `sleep_cycle` ou `prune` duas vezes na mesma data (retry após erro parcial ou cron duplicado) aplica o decaimento duas vezes. Não existe registro de execução por ciclo/data (`last_pruned_at` ou tabela de `sleep_runs`).
- **TOCTOU / condição de corrida em `replay()` e `dream()`** — [sono.py](file:///tmp/rev-sono/sono.py#L58-L65), [sono.py](file:///tmp/rev-sono/sono.py#L109-L132)
  - Ambos leem `asserted_edges` e `episodes` **fora** da transação de escrita (`with db:`). Duas execuções simultâneas de `replay` leem os mesmos episódios `processed=0` e fortalecem as sinapses em dobro. Sem `BEGIN IMMEDIATE`, há risco de `SQLITE_BUSY` no upgrade de lock e leitura inconsistente entre as 3 fases.
- **`with db:` não aninha com `SAVEPOINT`** — se o chamador envolver `sono.*` em `with db:`, o `with db:` interno faz `COMMIT` antecipado da transação externa.
- **`base_weight` congelado em `learning_state`** — [sono.py](file:///tmp/rev-sono/sono.py#L45-L54): se o peso-base da aresta mudar no grafo depois, `learning_state.base_weight` e o piso `0.25 * base_weight` ficam defasados.

---

### 5. Lacunas críticas em [test_sono.py](file:///tmp/rev-sono/test_sono.py)

Os 5 testes atuais cobrem apenas o caminho feliz mínimo e deixam passar quase todos os bugs acima:
- Não valida `evidence`, `score` nem `bridge` (por isso o bug de inversão de `ea`/`eb` passou despercebido).
- Não testa `sleep_cycle()` de ponta a ponta (não detecta `prune` corroendo sinapse recém-reforçada pelo `replay`).
- Não testa `IDENTITY_RELS` (decaimento `0.998` vs `0.98`).
- Não testa saturação de `top_n` quando há mais candidatos que `top_n` em noites consecutivas.
- Não testa limiar exato de confiança (`0.79` vs `0.80`; só testa `0.4` vs `0.95`).
- Não testa hubs, multiarestas, self-loops, `node_ids` duplicados, episódios com `happened_at > at_date`, nem imutabilidade do `weight` original na tabela de arestas.
