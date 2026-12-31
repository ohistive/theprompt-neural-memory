Revisão externa de [pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py) e [test_pensamentos.py](file:///tmp/rev-pensamentos/test_pensamentos.py). Abaixo estão os bugs reais e casos de borda encontrados, organizados pelas áreas pedidas.

---

### 1. Convergência errada e perda de vínculo diálogo → hipótese

* **Bug crítico — Sobrescrita de `thought_dialogues.hypothesis_id` ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L245-L265)):**
  Um único diálogo pode gerar até `max_neighbors` convergências, mas `thought_dialogues` tem apenas uma coluna escalar `hypothesis_id`. O loop executa `UPDATE thought_dialogues SET hypothesis_id=? WHERE id=?` a cada convergência, sobrescrevendo as anteriores. **Apenas a última hipótese fica vinculada ao diálogo/prompt**; quando o humano aprova ou rejeita qualquer uma das outras $N-1$ hipóteses, `decide_hypothesis` encontra `prompt_ids = []` e **nunca calibra o prompt**.
  *Correção:* tabela de junção `thought_dialogue_hypotheses(dialogue_id, hypothesis_id)` (relação N:M).

* **Bug — Sequestro de hipótese pré-existente ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L250-L265)):**
  Se `(node_a, node_b, bridge)` já existia em `hypotheses` (criada antes pelo `sono` ou **já rejeitada** por um humano), o `INSERT OR IGNORE` é ignorado, mas o `SELECT id` seguinte vincula o diálogo novo à hipótese antiga. Um prompt novo acaba herdando crédito ou culpa por uma hipótese que não gerou (ou aponta para uma hipótese já encerrada).

* **Bug — Self-loops e multi-arestas ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L179-L187), [L209-L216](file:///tmp/rev-pensamentos/pensamentos.py#L209-L216)):**
  * Se existir aresta `(u, u)`, ela entra **duas vezes** em `adjacency[u]`, infla `degree[u]` em `+2` e faz `u` falar consigo mesmo.
  * `neighbours.sort(key=lambda t: (-t[1]["weight"], t[0]))` não tem `edge_id` como desempate: em multi-arestas com mesmo peso e destino, a ordem depende do SQLite (quebra determinismo).
  * O corte `[:max_neighbors]` no `listener` acontece **antes** de pular `other_id == speaker_id` ([L209-L212](file:///tmp/rev-pensamentos/pensamentos.py#L209-L212)). Arestas de volta para `speaker` (especialmente multi-arestas) consomem slots e podem esconder vizinhos reais.
  * Multi-arestas entre `listener` e `other` duplicam entradas em `convergences` e inflacionam `degree` (que conta arestas, não vizinhos únicos).

* **Risco semântico — Grafo tratado como não-dirigido:**
  `adjacency` espelha `src`/`dst` e `direct` usa `frozenset`. Isso mistura caminhos `A -> B -> C` com co-incidência `A -> B <- C` (usada no teste). Em nós hub genéricos, isso pode gerar convergências espúrias se a relação/direção não entrar no critério.

---

### 2. Idempotência

* **Bug real — `next_frontier` quebrado em execuções repetidas com `rounds > 1` ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L237-L238), [L286-L287](file:///tmp/rev-pensamentos/pensamentos.py#L286-L287)):**
  `next_frontier.setdefault(listener_id, seed_of[speaker_id])` só executa **depois** de `if not cur.rowcount: continue`.
  Se você rodar `dialogue(db, ["clinica"], "2026-01-15", rounds=1)` e depois rodar com `rounds=2` (ou aumentar `max_dialogues` na segunda chamada), toda a rodada 1 cai no `continue`, `next_frontier` fica vazio e **a rodada 2 nunca executa**.

* **Bug real — `dialogue_key` frágil e inconsistente ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L221-L225)):**
  `key_src` inclui `seed_of[speaker_id]`, `round_no`, `question` e `reflection`:
  * O mesmo par `(speaker, listener, edge)` alcançado por outra seed ou em outro `round_no` (ex: ciclo ping-pong) gera diálogo duplicado na mesma data e infla `thought_prompts.uses`.
  * Na rodada 2+, se duas seeds `S1` e `S2` alcançam o mesmo `listener`, `seed_of[listener]` muda dependendo de qual diálogo já existia no banco, alterando `dialogue_key` dos diálogos subsequentes.

* **Efeito colateral em chamada no-op ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L195)):**
  `_prompt_for(db, speaker)` é chamado **antes** de verificar se `speaker` tem vizinhos afirmáveis ou se `len(created) >= max_dialogues`. Chamar `dialogue` com um nó sem arestas afirmáveis (como `"ruido"` no teste) ainda grava um `DEFAULT_TEMPLATE` na tabela `thought_prompts`.

---

### 3. Feedback duplicado, conflitante e calibração

* **Bug crítico — Decisão conflitante corrompe consistência entre tabelas ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L309-L337)):**
  `decide_hypothesis` faz `UPDATE hypotheses SET status=?` **sem checar se a hipótese já foi decidida**.
  Se uma hipótese é aprovada e depois chamada novamente com `"rejeitada"`:
  1. `hypotheses.status` é sobrescrito para `'rejeitada'`;
  2. `thought_feedback` tem PK `(hypothesis_id, prompt_id)`, então o `INSERT OR IGNORE` ignora a nova decisão e mantém `'aprovada'`;
  3. `thought_prompts` mantém `approved=1, rejected=0` e `effectiveness` alta;
  4. `schema.decide(...)` grava uma segunda decisão conflitante na auditoria.
  Mesmo repetindo a **mesma** decisão (`aprovada` → `aprovada`), `schema.decide(...)` é chamado de novo, duplicando o log de auditoria.

* **Lost update concorrente em `effectiveness` ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L320-L331)):**
  O padrão read-modify-write em Python (`SELECT effectiveness` → calcula → `UPDATE`) pode perder atualizações sob concorrência. Fazer o cálculo diretamente no SQL (`UPDATE thought_prompts SET effectiveness = effectiveness + 0.1 * (1 - effectiveness), approved = approved + 1 WHERE id = ?`) elimina a janela de perda dentro da transação.

---

### 4. Transações e atomicidade

* **Bug real — `schema.decide(...)` fora da transação ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L309-L337)):**
  O bloco `with db:` fecha na linha 333 (comitando `hypotheses`, `thought_feedback` e `thought_prompts`) e só depois chama `schema.decide(...)` na linha 334. Se `schema.decide` falhar, a hipótese fica decidida e calibrada **sem trilha de auditoria**.

* **Bug real — `db.executescript(DDL)` comita transações externas ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L81-L83)):**
  No `sqlite3` do Python, `executescript()` emite um `COMMIT` implícito antes de rodar. Como `ensure(db)` é chamado no início de `register_prompt`, `dialogue` e `decide_hypothesis` (e até **no meio** de `dialogue` via `_prompt_for` → `register_prompt`), qualquer transação aberta pelo chamador é quebrada silenciosamente.

* **Commits parciais dentro de `dialogue` ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L227)):**
  Cada diálogo abre seu próprio `with db:`. Uma falha no meio da execução deixa a rodada parcialmente persistida (agravado pelo bug do `next_frontier` acima).

* **Race condition em `register_prompt` ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L115-L125)):**
  `SELECT MAX(version)+1` + `UPDATE active=0` + `INSERT` em transação `DEFERRED` padrão pode colidir em concorrência ou deixar dois registros com `active=1`. Falta um índice único parcial no DDL:
  `CREATE UNIQUE INDEX IF NOT EXISTS idx_active_prompt ON thought_prompts(scope_type, scope_key) WHERE active = 1`.

---

### 5. Injeção de prompt e determinismo

* **Bug real — Expansão em cascata (2ª ordem) e não-determinismo em `_render` ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L34), [L143-L150](file:///tmp/rev-pensamentos/pensamentos.py#L143-L150)):**
  1. `ALLOWED_PLACEHOLDERS` é um `set`, cuja ordem de iteração varia por processo (`PYTHONHASHSEED`).
  2. `_render` faz `out = out.replace(...)` em loop sequencial. Se o `label` de um nó ou um `excerpt` de evidência contiver literalmente `{evidence}` ou `{fact}`, a iteração seguinte **expande o placeholder vindo dos dados**, quebrando determinismo e permitindo amplificação de conteúdo a partir de texto da memória.
  *Correção:* substituição em passagem única com `re.sub` sobre um padrão compilado dos placeholders permitidos.

* **Spoofing visual na revisão humana ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L86-L90)):**
  `sanitize_text` remove apenas ASCII control chars (`\x00-\x1f`, `\x7f`), mas preserva caracteres Unicode bidi/invisíveis (`\u202e` RLO, zero-width, controles C1 `\u0080-\u009f`), que podem mascarar texto exibido ao revisor humano.

* **Aninhamento de chaves em `sanitize_template` ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L93-L105)):**
  `re.sub(r"\{([^{}]+)\}", ...)` em `{{speaker}}` mantém `{speaker}` interno, deixando chaves sobrando em volta do valor renderizado; em `{foo{speaker}}` gera `{foo<valor>}`. Não executa código, mas produz saída inconsistente.

---

### 6. Explosão combinatória e tetos

* **Ping-pong infinito em ciclos ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L190-L291)):**
  Não existe controle de pares/nós já visitados (`visited`). Em `A -- B -- C` com `rounds=5`, `A` fala com `B` (R1), `B` fala com `A` (R2), `A` fala com `B` de novo (R3, com `dialogue_key` diferente por causa de `round_no`), desperdiçando `max_dialogues` e inflando `uses`.

* **Sem teto de hipóteses nem de `seeds`:**
  `max_dialogues` (200) × `max_neighbors` (20) permite gerar **até 4.000 hipóteses** numa única chamada, sem `max_hypotheses`. E `seeds` não tem limite: 10.000 seeds já processadas ainda executam até 200.000 `INSERT OR IGNORE` porque `len(created)` só conta diálogos *novos*.

* **Carga integral do grafo em memória ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L177-L187)):**
  `SELECT * FROM nodes` e `schema.asserted_edges(db, at_date)` carregam e ordenam o grafo inteiro mesmo para 1 seed e `rounds=1`.

---

### 7. Governança

* **`decided_by` vazio é aceito ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L317)):**
  `sanitize_text("", 100)` retorna `""`, que passa no `NOT NULL` do SQLite. Aprovação humana sem identificador não vazio de quem decidiu deveria levantar `ValueError`.
* **Invariante de confiança `>= 0.8` não verificada localmente ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L178)):**
  A regra crítica ("só sinapse com confiança >= 0.8 fala") depende 100% de `schema.asserted_edges(db, at_date)`. Um filtro defensivo explícito (`e["confidence"] >= 0.8`) em `pensamentos.py` blindaria contra mudanças futuras em `schema`.
* **Descasamento de `scope_key` e nós inexistentes ([pensamentos.py](file:///tmp/rev-pensamentos/pensamentos.py#L113), [L131-L137](file:///tmp/rev-pensamentos/pensamentos.py#L131-L137)):**
  `register_prompt` não valida se `node_id` existe em `nodes` e aplica `sanitize_text(..., 200)` em `scope_key`, mas `_prompt_for` consulta `node["id"]` e `node["class"]` crus (sem `sanitize_text`). Além disso, `thought_prompts` não registra `created_by` para auditoria de quem alterou um prompt.
* **`PRAGMA foreign_keys`:**
  O DDL define chaves estrangeiras, mas `ensure(db)` não garante `PRAGMA foreign_keys = ON`; se o chamador abrir a conexão fora de `schema.connect()`, as FKs ficam desabilitadas.

---

### 8. Lacunas em [test_pensamentos.py](file:///tmp/rev-pensamentos/test_pensamentos.py)

Os testes atuais são limpos, mas deixam passar todos os bugs críticos acima porque não cobrem:
1. Diálogo gerando **2 ou mais convergências** e aprovação/rejeição da **primeira** hipótese gerada (pegaria a sobrescrita de `hypothesis_id`).
2. `dialogue` repetida com **`rounds=1` seguido de `rounds=2`** na mesma data (pegaria o `next_frontier` vazio).
3. **Decisão conflitante** (`aprovada` → `rejeitada`) e verificação de que `schema.decide` não é duplicado ao repetir decisão ([L46-L70](file:///tmp/rev-pensamentos/test_pensamentos.py#L46-L70)).
4. **Injeção de 2ª ordem** (`label` ou `excerpt` contendo `{evidence}` / `{fact}`) e determinismo entre execuções ([L101-L116](file:///tmp/rev-pensamentos/test_pensamentos.py#L101-L116)).
5. **Ciclos (`rounds >= 3`)**, **self-loops**, **multi-arestas**, **hipótese já existente/rejeitada** e **`decided_by=""`**.
