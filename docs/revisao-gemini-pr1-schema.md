Revisão de [schema.py](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py) e [test_schema.py](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/test_schema.py).

---

### 1. Crítico — Fato com `confidence < 0.8` encerra fato vigente afirmável
Em [add_edge](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L116-L135), o `UPDATE` de relação funcional não verifica `confidence >= CONFIDENCE_FLOOR`.

- **Cenário:**
  1. `add_edge(db, "produto", "preco_997", "priceOf", 0.9, 0.95, "2026-01-01")` → vigente e afirmável.
  2. `add_edge(db, "produto", "preco_1497", "priceOf", 0.9, 0.40, "2026-02-01")` → baixa confiança (deveria ir para revisão, nunca alterar verdade afirmada).
  3. O `UPDATE` seta `valid_to="2026-02-01"` e `superseded_by` na aresta de `preco_997`.
  4. `asserted_edges(db, "2026-02-15")` retorna **`[]`**: `preco_997` foi encerrado e `preco_1497` é barrado por `confidence < 0.8`. Um fato não confirmado apagou efetivamente o preço vigente.
- **Correção esperada:** só executar a supersessão quando `confidence >= CONFIDENCE_FLOOR` (e decidir explicitamente se fatos de baixa confiança entram apenas como candidatos pendentes sem encerrar nada).

---

### 2. Escrita fora de ordem cronológica (corrompe histórico e cria intervalo invertido)
Em [add_edge](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L125-L130), o `UPDATE` sempre encerra qualquer aresta com `valid_to IS NULL` usando o `valid_from` da escrita atual, assumindo que toda chegada é mais recente que o que já está no banco.

- **Cenário A (backfill / carga histórica atrasada):**
  1. Insere `e1`: `(produto, preco_1497, priceOf, valid_from="2026-02-01")`.
  2. Depois importa histórico `e2`: `(produto, preco_997, priceOf, valid_from="2026-01-01")`.
  3. `e1` recebe `valid_to="2026-01-01"` (`valid_to < valid_from`, intervalo invertido — permitido porque [edges](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L33-L45) não tem `CHECK (valid_to IS NULL OR valid_to >= valid_from)`).
  4. `e2` fica com `valid_to IS NULL`. Em `asserted_edges(db, "2026-02-15")`, retorna **`preco_997`** (o preço antigo) e `preco_1497` some para todas as datas.
- **Cenário B (inserção no meio de histórico já encerrado):**
  1. `e1`: `preco_997` (`2026-01-01` → `2026-03-01`), encerrado por `e2`: `preco_1497` (`2026-03-01` → `NULL`).
  2. Insere `e3`: `preco_1200` (`valid_from="2026-02-01"`).
  3. O `UPDATE` encerra `e2` com `valid_to="2026-02-01"` (invertido) e não toca em `e1`. Em `2026-02-15`, `asserted_edges` retorna **dois preços simultâneos** (`preco_997` e `preco_1200`).
- **Correção esperada:** localizar o predecessor (`valid_from <= novo`) e o sucessor (`valid_from > novo`) cronológicos da mesma `(src, rel)`, ajustar `valid_to`/`superseded_by` de forma consistente (inclusive do próprio registro novo, se já existir um posterior), e adicionar `CHECK (valid_to IS NULL OR valid_to >= valid_from)` no DDL.

---

### 3. Datas iguais e comparação lexicográfica de datas
Em [asserted_edges](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L138-L143): `valid_from <= ? AND (valid_to IS NULL OR valid_to > ?)`.

- **Cenário A (mesmo `valid_from`, destinos diferentes):**
  1. `e1`: `(produto, preco_997, priceOf, valid_from="2026-02-01")`.
  2. `e2`: `(produto, preco_1497, priceOf, valid_from="2026-02-01")`.
  3. `e1` fica com `valid_from="2026-02-01"` e `valid_to="2026-02-01"` (intervalo vazio `[d, d)`). Nunca mais aparece em `asserted_edges` para nenhuma data, só por auditoria direta. Se for esse o contrato desejado (correção no mesmo dia), precisa estar explícito e testado; caso contrário, `e1` vira um registro "fantasma".
- **Cenário B (formatos mistos `YYYY-MM-DD` vs ISO completo com hora/fuso):**
  - `valid_from` e `at_date` são comparados como `TEXT` puro, sem normalização nem validação.
  - Se uma aresta for gravada com `now_iso()` (`"2026-02-01T10:00:00+00:00"`) e consultada com `asserted_edges(db, "2026-02-01")`, `"2026-02-01T10:00:00+00:00" <= "2026-02-01"` é **falso** — o fato do próprio dia não é retornado.
  - Fusos mistos (`-03:00` vs `+00:00` vs `Z`) também quebram ordenação lexicográfica.

---

### 4. Mesmo destino (`dst == dst`) e duplicatas
Em [add_edge](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L127-L129), a cláusula `AND dst<>?` impede encerrar a aresta anterior quando o destino é o mesmo.

- **Cenário (re-ingestão ou reforço do mesmo fato em relação funcional):**
  1. `e1`: `(produto, preco_997, priceOf, 0.9, 0.95, "2026-01-01")`.
  2. `e2`: `(produto, preco_997, priceOf, 0.9, 0.95, "2026-02-01")` (mesmo destino).
  3. **Ambas ficam com `valid_to IS NULL`.**
  4. `asserted_edges(db, "2026-02-15")` passa a retornar **duas arestas vigentes** para a mesma relação funcional.
  5. Em [activate](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L172-L177), cada duplicata incrementa `degree[src]` e `degree[dst]` em `+1`, inflando artificialmente o hub damping `1/log(2+grau)` e derrubando a energia de nós que não são hubs.
  6. Quando chegar `e3` (`preco_1497`), o `UPDATE` encerra `e1` e `e2` simultaneamente apontando para `e3`, gerando histórico bifurcado.
- **Mesmo problema em relações não funcionais:** re-rodar ingestão da mesma tripla `(src, dst, rel)` duplica linhas indefinidamente e distorce `degree` em `activate()`.

---

### 5. Concorrência e transações SQLite
1. **`add_node` não faz `commit` ([schema.py](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L107-L113)):**
   - Diferente de `add_edge` e `decide`, `add_node` não usa `with db:`.
   - **Cenário:** Conexão 1 chama `add_node(...)` e não chama `add_edge` logo em seguida. A transação implícita fica aberta segurando o write lock (travando Conexão 2 até estourar `busy_timeout`), e se a conexão fechar ou uma chamada posterior der rollback, o nó some silenciosamente.
2. **Ordem errada de `PRAGMA` em [connect](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L98-L101):**
   - `PRAGMA busy_timeout=5000` está **depois** de `PRAGMA journal_mode=WAL`.
   - **Cenário:** dois processos chamam `connect(path)` juntos na inicialização; o segundo tenta `journal_mode=WAL` com timeout `0` e falha imediatamente com `sqlite3.OperationalError: database is locked`. `busy_timeout` precisa vir primeiro.
3. **Transação `DEFERRED` + ausência de garantia no banco:**
   - `with db:` usa `BEGIN DEFERRED`. Se qualquer leitura preceder a escrita na mesma transação (ex: futura checagem de ordem cronológica/duplicata), dois processos concorrentes em WAL sofrem deadlock de upgrade `SHARED -> RESERVED`, no qual o SQLite falha imediatamente ignorando `busy_timeout`. Para escrita concorrente segura, usar `BEGIN IMMEDIATE`.
   - Não há `UNIQUE INDEX` parcial no SQLite garantindo unicidade de relação funcional aberta; a invariante depende 100% da aplicação.

---

### 6. Ativação ([activate](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L165-L197))
1. **Poda `top_k` aplicada antes de filtrar nós já ativados (bug de corte prematuro):**
   - Linhas [187-192](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L187-L192): o código corta `nxt` para `[:top_k]` e **só depois** testa `if gain > activation.get(node, 0.0)`.
   - **Cenário:** `seeds=["A"]`, `top_k=2`. Hop 1 ativa `B` (0.8) e `C` (0.7). No Hop 2, como o grafo é tratado como não-direcionado, `B` e `C` mandam energia de volta para `A` (0.65) e entre si (0.60), além de descobrirem nós novos `D` (0.30) e `E` (0.25). O `[:top_k]` mantém apenas `A` e `B` (descartando `D` e `E`), e o `if gain > activation[node]` descarta `A` e `B` → `frontier` fica vazio e o algoritmo interrompe no Hop 2 sem nunca alcançar `D` e `E`.
   - **Correção esperada:** filtrar `gain > activation.get(other, 0.0)` **antes** de aplicar o corte `[:top_k]`.
2. **Desempate arbitrário na poda `top_k`:**
   - `sorted(nxt.items(), key=lambda kv: -kv[1])[:top_k]` sem chave secundária determinística (`( -kv[1], kv[0] )`). Quando pesos empatam (como nas 30 folhas do próprio [test_ativacao_com_hub_damping_e_poda](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/test_schema.py#L70-L82)), o subconjunto sobrevivente depende da ordem interna retornada pelo SQLite.
3. **Self-loop (`src == dst`):**
   - Sem `CHECK (src <> dst)` no schema, um self-loop entra duas vezes em `adjacency[node]` e soma `+2` em `degree[node]`.
4. **Seeds inexistentes e limite do retorno:**
   - `activate(db, ["fantasma"], "2026-01-15")` retorna `{"fantasma": 1.0}` sem validar se existe em `nodes`.
   - O retorno não respeita `top_k` globalmente (retorna `len(seeds) + até hops * top_k` nós).
5. **Hub no destino sem amortecimento no 1º salto:**
   - Se um seed de grau 1 aponta para um hub de grau 100, o hub recebe energia cheia no Hop 1 (`damp` só olha `degree[node]` na saída, não `degree[other]` na entrada).
6. **Full-table scan por chamada:**
   - `activate` chama `asserted_edges(db, at_date)`, carregando todas as arestas vigentes do banco em RAM a cada consulta (e sem usar `idx_edges_src`/`idx_edges_dst`). Também ignora `learning_state.effective_weight` definido no mesmo schema.

---

### 7. Pontos adicionais de contrato e cobertura em [test_schema.py](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/test_schema.py)
- **[decide](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/schema.py#L146-L154) sobrescreve rejeição anterior:** o `ON CONFLICT DO UPDATE` permite que um `"rejeitado"` seja sobrescrito por `"adiado"` ou `"aprovado"` perdendo o histórico da decisão (conflita com o docstring *"Rejeitado não volta para a fila"* e com a regra de não apagar histórico).
- **Faltam `CHECK` constraints no DDL:** `valid_to >= valid_from` e `src <> dst` em `edges`; limites `[0, 1]` em `learning_state`; valores permitidos em `rule_candidates.status`.
- **Lacunas nos testes:** [test_schema.py](file:///home/hatch/workspace/theprompt-neural-memory/revisao-pr1/test_schema.py) só testa o caminho feliz; faltam testes para: baixa confiança tentando encerrar fato vigente, escrita fora de ordem cronológica, mesmo `valid_from` e fronteira exata `at_date == valid_from` / `at_date == valid_to`, re-escrita com mesmo `dst`, persistência isolada de `add_node`, e `activate` com ciclos/back-edges sob `top_k` pequeno.
