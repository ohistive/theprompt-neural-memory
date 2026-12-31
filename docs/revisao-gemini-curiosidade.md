Revisão direta de [curiosidade.py](file:///tmp/rev-curiosidade/curiosidade.py) e [test_curiosidade.py](file:///tmp/rev-curiosidade/test_curiosidade.py). O invariante **"nada é enviado"** está respeitado (só há leitura/escrita em SQLite), mas há bugs reais nos detectores, dedupe, idempotência do `scan` e na garantia de **"rejeitada não volta"**.

---

### 1. Detectores

- **Sucessor falso em `expirado`/`vencendo`** ([curiosidade.py:L108-L115](file:///tmp/rev-curiosidade/curiosidade.py#L108-L115)):
  `o["valid_from"] >= e["valid_to"]` considera como sucessor qualquer aresta futura com `confidence >= 0.8`, mesmo que:
  1. tenha intervalo vazio/inválido (`o["valid_to"] <= o["valid_from"]`) — a própria `o` é pulada na linha 106, mas suprime o alerta de `e`;
  2. comece muito depois de `e["valid_to"]` (deixando uma lacuna real em `at_date`);
  3. já esteja marcada com `o["superseded_by"]`.
- **Aresta futura dispara `vencendo`** ([curiosidade.py:L128-L137](file:///tmp/rev-curiosidade/curiosidade.py#L128-L137)):
  O detector 2 não checa `e["valid_from"] <= at_date`. Uma aresta que só começa daqui a 10 dias e vence em 20 dias dispara `vencendo` antes mesmo de vigorar.
- **Intervalo invertido (`valid_to < valid_from`) não é ignorado** ([curiosidade.py:L106](file:///tmp/rev-curiosidade/curiosidade.py#L106)):
  Filtra apenas `e["valid_to"] == e["valid_from"]`; se houver dado corrompido com `valid_to < valid_from`, dispara `expirado`.
- **`superseded_by` ignorado em `contradicao` e `limiar`** ([curiosidade.py:L90-L92](file:///tmp/rev-curiosidade/curiosidade.py#L90-L92), [L140-L141](file:///tmp/rev-curiosidade/curiosidade.py#L140-L141)):
  O detector 2 checa `e["superseded_by"]`, mas os detectores 1 e 3 rodam sobre `all_edges` sem esse filtro. Se uma aresta substituída mantiver `valid_to` nulo/futuro, gera falso positivo.
- **Prevalência de `faltando` diluída por nós inativos** ([curiosidade.py:L157-L165](file:///tmp/rev-curiosidade/curiosidade.py#L157-L165)):
  `by_class` inclui todos os nós da tabela `nodes` (inclusive nós históricos com `degree == 0`), diluindo `com / len(ids)` e impedindo o limiar de 60%.
- **Possível `KeyError` em `labels[src]` / `labels[d]`** ([curiosidade.py:L97-L99](file:///tmp/rev-curiosidade/curiosidade.py#L97-L99)):
  Se houver importação legada sem FK ativa (cenário que o próprio teste simula), qualquer aresta com nó ausente em `nodes` derruba `detect()`.

---

### 2. Dedupe e `candidate_key`

- **Dedupe por `(src, rel)` engole arestas em relações não-funcionais (`limiar`)** ([curiosidade.py:L73-L82](file:///tmp/rev-curiosidade/curiosidade.py#L73-L82)):
  `found` é indexado por `(src, rel)` com desempate estrito `prio < found[key]["_prio"]`.
  - Em relações multivaloradas (ex.: `governedBy`, `uses`), se um nó tiver 3 arestas vigentes no limiar `[0.70, 0.85]`, **2 são descartadas silenciosamente**, dependendo da ordem arbitrária de `SELECT * FROM edges` (sem `ORDER BY`), e não escolhe nem a de maior impacto.
  - Pior: se o humano rejeitar a 1ª aresta, `detect()` continua devolvendo só a 1ª (não consulta rejeições) e `scan()` a ignora — as outras 2 arestas ficam invisíveis para sempre.
- **Empate de prioridade entre `expirado` e `vencendo` (`prio = 1`)** ([curiosidade.py:L127](file:///tmp/rev-curiosidade/curiosidade.py#L127), [L137](file:///tmp/rev-curiosidade/curiosidade.py#L137)):
  Ambos usam `prio = 1`. Se um `(src, rel)` tiver duas arestas elegíveis no detector 2, vence a que vier primeiro no SQL, mesmo que `expirado` tenha impacto maior que `vencendo`.
- **`edge_ids` sem ordenação na `candidate_key` de `contradicao`** ([curiosidade.py:L98](file:///tmp/rev-curiosidade/curiosidade.py#L98)):
  `[e["edge_id"] for e in es]` não usa `sorted(...)` e o `SELECT * FROM edges` não tem `ORDER BY edge_id`. Qualquer variação na ordem de leitura muda `candidate_key` (`1,2` vs `2,1`), quebrando dedupe, idempotência e bloqueio de rejeição.

---

### 3. Datas

- **Mistura de `date.fromisoformat()` com comparação lexicográfica de strings** ([curiosidade.py:L52-L53](file:///tmp/rev-curiosidade/curiosidade.py#L52-L53), [L84-L86](file:///tmp/rev-curiosidade/curiosidade.py#L84-L86), [L110-L114](file:///tmp/rev-curiosidade/curiosidade.py#L110-L114), [L229](file:///tmp/rev-curiosidade/curiosidade.py#L229)):
  Se qualquer coluna (`valid_from`, `valid_to`, `at_date`) vier com timestamp ISO (`2026-02-01T10:00:00Z`), `_d()` falha com `ValueError` e comparações de string como `"2026-02-01T00:00:00" > "2026-02-01"` produzem resultado errado.
- **Execução de `scan()` com `at_date` fora de ordem cronológica**:
  Um `scan()` com data anterior sobrescreve `last_seen_at` para trás e marca como `'resolvida'` perguntas que só passam a existir em datas posteriores.

---

### 4. Impacto

- **Sem clamping de `weight`** ([curiosidade.py:L56-L59](file:///tmp/rev-curiosidade/curiosidade.py#L56-L59)):
  Valores fora de `[0, 1]` em `edges.weight` distorcem o score (podendo passar de 100 ou ficar negativos).
- **`contradicao` ignora o `weight` real das arestas** ([curiosidade.py:L102](file:///tmp/rev-curiosidade/curiosidade.py#L102)):
  Usa o default `weight=0.8`, independente do peso ou do número de destinos rivais.
- **Centralidade cega para arestas abaixo de `asserted` e saturada em grau 20** ([curiosidade.py:L57](file:///tmp/rev-curiosidade/curiosidade.py#L57), [L65-L69](file:///tmp/rev-curiosidade/curiosidade.py#L65-L69)):
  Um nó com várias arestas em `limiar` (0,75) tem `degree = 0`; acima de 20 arestas, todos os hubs empatam em `centrality = 1.0`.

---

### 5. Idempotência do `scan()`

- **Lacuna que fecha e reabre morre para sempre como `'resolvida'`** ([curiosidade.py:L192-L208](file:///tmp/rev-curiosidade/curiosidade.py#L192-L208)):
  `candidate_key` é `UNIQUE`. Se uma pergunta for marcada `'resolvida'` (ex.: nó perdeu grau temporariamente em `faltando`, ou confiança saiu e voltou para o limiar) e a lacuna voltar a aparecer depois, `INSERT OR IGNORE` não insere e o `UPDATE ... WHERE status NOT IN ('rejeitada','resolvida')` não reabre. Ela nunca mais volta à fila.
- **Contador `atualizadas` mente** ([curiosidade.py:L203-L208](file:///tmp/rev-curiosidade/curiosidade.py#L203-L208)):
  Incrementa `atualizadas += 1` sem checar `cur.rowcount` do `UPDATE`. Para linhas já `'rejeitada'` ou `'resolvida'`, reporta atualização quando 0 linhas mudaram.
- **`question` e `evidence` ficam obsoletos** ([curiosidade.py:L204-L207](file:///tmp/rev-curiosidade/curiosidade.py#L204-L207)):
  O `UPDATE` só atualiza `impact` e `last_seen_at`. Se o `label` do nó mudar ou a confiança no `limiar` variar de `0.72` para `0.81`, o texto da pergunta e a evidência continuam exibindo o valor antigo.
- **Chamar `scan()` com parâmetros diferentes (`horizon_days`, `lookback_days`, `expected`) resolve perguntas à força** ([curiosidade.py:L185](file:///tmp/rev-curiosidade/curiosidade.py#L185), [L210-L216](file:///tmp/rev-curiosidade/curiosidade.py#L210-L216)):
  O loop de resolução olha toda a tabela contra `keys` daquela chamada. Um único `scan(db, d)` sem `expected` ou com `horizon_days` menor marca todas as outras perguntas abertas como `'resolvida'` — e, pelo primeiro bug desta seção, elas não voltam mais mesmo quando os parâmetros originais forem restaurados.
- **Transição `vencendo` → `expirado` perde aprovação prévia**:
  Se uma pergunta `vencendo` já estava `'aprovada para perguntar'` e a data passa de `valid_to`, o `scan()` marca `vencendo:...` como `'resolvida'` (falso histórico de resolução) e cria uma nova `expirado:...` voltando para `'aguardando aprovação humana'`.

---

### 6. Governança ("rejeitada não volta" e fila)

- **BUG CRÍTICO: "Rejeitada não volta" falha na transição `vencendo` → `expirado`** ([curiosidade.py:L81-L82](file:///tmp/rev-curiosidade/curiosidade.py#L81-L82), [L123](file:///tmp/rev-curiosidade/curiosidade.py#L123), [L131](file:///tmp/rev-curiosidade/curiosidade.py#L131)):
  Como `kind` entra na `candidate_key`, rejeitar `vencendo:produto:priceOf:7` registra rejeição só para essa chave. Quando `at_date` passa de `valid_to`, a mesma aresta gera `expirado:produto:priceOf:7`, passa por `was_rejected()` e **volta para a fila**.
- **Dessincronização entre `review_decisions` e `curiosity_questions` trava a fila** ([curiosidade.py:L190-L191](file:///tmp/rev-curiosidade/curiosidade.py#L190-L191), [L225-L232](file:///tmp/rev-curiosidade/curiosidade.py#L225-L232)):
  Se uma chave for rejeitada em `review_decisions` enquanto já existe em `curiosity_questions` como `'aguardando aprovação humana'`, `scan()` faz `continue` (mas a chave continua em `keys`, então não resolve) e `queue()` não consulta `was_rejected()`. A pergunta fica presa na fila indefinidamente.
- **TOCTOU e validação fraca em `decide_question()`** ([curiosidade.py:L235-L254](file:///tmp/rev-curiosidade/curiosidade.py#L235-L254)):
  - O `SELECT` roda fora de `with db:`; o `UPDATE` não repete `AND status NOT IN ('rejeitada','resolvida')`.
  - `decision` inválida gera `KeyError` (em vez de `ValueError`); `decided_by` vazio/nulo não é barrado; `snooze_days <= 0` permite adiar para o passado/hoje.
  - `schema.decide(...)` não recebe `at_date` — se registrar data pelo relógio do sistema, quebra determinismo temporal.
  - `curiosity_questions` não guarda `decided_by`/`decided_at`/`resolved_at`, nem tem `CHECK` garantindo `snoozed_until IS NOT NULL` quando `status = 'adiada'` (se ficar `NULL`, some da `queue()` para sempre).
  - Permite chamar `decide_question(..., "aprovada", ...)` repetidamente sobre uma pergunta já `'aprovada para perguntar'`, duplicando registros em `review_decisions`.

---

### 7. Lacunas nos testes ([test_curiosidade.py](file:///tmp/rev-curiosidade/test_curiosidade.py))

Os testes atuais são muito felizes e não cobrem nenhum dos bugs acima:
- `test_limiar_fronteiras` ([L39-L45](file:///tmp/rev-curiosidade/test_curiosidade.py#L39-L45)) não testa as bordas exatas `0.70`, `0.80`, `0.85`, nem múltiplas arestas em relação não-funcional.
- `test_scan_idempotente_rejeitada_nao_volta` ([L75-L88](file:///tmp/rev-curiosidade/test_curiosidade.py#L75-L88)) não testa rodar `scan()` duas vezes com a pergunta aberta (para validar `novas=0`, `atualizadas=1`), nem reabertura após `'resolvida'`.
- Não há testes para `vencendo`, transição `vencendo → expirado` (com rejeição ou aprovação), `adiada`/`snoozed_until` na `queue()`, `expected` explícito em `faltando`, nem `scan()` com parâmetros variados.
