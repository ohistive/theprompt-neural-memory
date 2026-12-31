# Revisão cruzada do Gemini — ponte tabela→neurônio (31/12/2026)

Primeira tentativa falhou por permissão headless (sem achados, registrado sem fingir); segunda, só leitura, produziu a revisão abaixo.

Revisão de [ponte.py](file:///tmp/revisao-ponte/ponte.py) e [test_ponte.py](file:///tmp/revisao-ponte/test_ponte.py) (apenas leitura; pontos que dependem da implementação interna de `schema.py`/`tabela.py` estão sinalizados).

---

### 1. Crítico

1. **Rejeição ressuscita via aprovação do juiz (Governança / Bug)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L240-L253)
   - Ao aprovar uma hipótese `kind="juiz"`, `decide_ponte` busca **todos** os termos de `chat_convergences` da rodada sem filtrar `status != 'rejeitada'` nem consultar `schema.was_rejected(...)`.
   - Se o humano rejeitou um termo na rodada 1 (`kind="convergencia"`) e depois aprovar a hipótese do juiz da mesma rodada, a sinapse do termo rejeitado é criada/fortalecida, violando o invariante "rejeição não ressuscita".

2. **Condição de corrida (TOCTOU) e `UPDATE` sem checar `rowcount` (Transações / Idempotência)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L230-L263)
   - A leitura de `ponte_hipoteses` e a checagem `if hyp["status"] != PENDING` ocorrem **fora** de `with db:`.
   - Dentro de `with db:`, os efeitos colaterais (`_strengthen_or_create` ou `schema.decide`) rodam **antes** do `UPDATE ... WHERE id=? AND status=?`, e o `rowcount` do `UPDATE` não é verificado.
   - Duas decisões concorrentes na mesma hipótese podem ambas aplicar efeitos colaterais (duplo reforço ou registro de rejeição em hipótese já aprovada) enquanto o segundo `UPDATE` afeta 0 linhas silenciosamente. O `UPDATE` condicional deve vir primeiro (com `BEGIN IMMEDIATE` ou checagem `cur.rowcount == 1`).

---

### 2. Alto

3. **Double-counting de evidência entre `convergencia` e `juiz` na mesma rodada (Governança / Idempotência)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L240-L253)
   - Aprovar uma hipótese `convergencia` da rodada 1 cria a sinapse; aprovar depois a hipótese `juiz` da **mesma** rodada 1 chama `_strengthen_or_create` novamente para o mesmo termo, fortalecendo `learning_state` com a mesma evidência já aprovada.

4. **Atomicidade da transação pode ser quebrada por `schema.*` (Transações)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L237-L268)
   - `decide_ponte` usa `with db:` envolvendo `schema.add_node`, `schema.add_edge` e `schema.decide`. Se qualquer uma dessas funções fizer `db.commit()` internamente, uma falha no meio de uma aprovação `juiz` com múltiplos termos (ex.: 2º termo resolve para a âncora) deixa o 1º nó/aresta persistido enquanto a hipótese permanece pendente.
   - Adicionalmente, `ensure(db)` executa `PRAGMA foreign_keys = ON` e DDL fora de controle de transação do chamador ([ponte.py](file:///tmp/revisao-ponte/ponte.py#L60-L66)); em SQLite, `PRAGMA foreign_keys` é ignorado silenciosamente se já houver transação aberta.

5. **Colisão silenciosa em `candidate_key` sem `anchor_node` (Idempotência / Governança)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L129-L131), [ponte.py](file:///tmp/revisao-ponte/ponte.py#L162-L163)
   - `candidate_key` é `ponte:{table_id}:{round_no}:{term}` e `ponte-juiz:{judgement_id}` (sem `anchor_node`).
   - Colher a mesma rodada/julgamento para uma **segunda âncora** é silenciosamente engolido pelo `INSERT OR IGNORE` (retorna `[]`/`None` sem erro e sem criar hipótese).
   - Em contrapartida, rejeitar um termo só bloqueia `(table_id, round_no, term)`; se o mesmo termo reaparecer na rodada seguinte, volta como candidato (confirmar se esse escopo por rodada é o desejado).

6. **Colisão de ID e geração de nó inválido em `_strengthen_or_create` (Bug)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L182-L188)
   - `target = f"termo:{_norm(term).replace(' ', '-')}"`: termos como `"busca por ia"` e `"busca-por-ia"` normalizam diferente em `_resolve_term` (`_norm` mantém espaço/hífen), então `_resolve_term` retorna `None`, mas ambos geram o mesmo `id` (`termo:busca-por-ia`), causando colisão de PK em `schema.add_node`.
   - Se `term` for vazio/espaços, cria `termo:`.
   - `if target == anchor:` é checado **depois** de `schema.add_node`: se `anchor` já for `termo:x` (com label alterado), tenta inserir nó duplicado antes de recusar auto-laço.

7. **Ausência de `FOREIGN KEY` no DDL e falta de checagem da âncora em `decide_ponte` (Integridade)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L36-L57), [ponte.py](file:///tmp/revisao-ponte/ponte.py#L215-L235)
   - `ensure()` habilita `PRAGMA foreign_keys = ON`, mas `ponte_hipoteses` não declara FKs para `anchor_node -> nodes(id)`, `table_id -> chat_tables(id)` ou `judgement_id -> chat_judgements(id)`.
   - `decide_ponte` não revalida `_check_anchor(db, hyp["anchor_node"])`.

---

### 3. Médio

8. **Aprovação não registra em `review_decisions` (Governança / Auditoria)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L254-L257)
   - Só a rejeição chama `schema.decide(...)`. Aprovações ficam isoladas em `ponte_hipoteses`, fora da trilha unificada de decisões humanas.

9. **Inconsistência de status e procedência no fluxo `juiz` (Governança / Bug)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L156-L160), [ponte.py](file:///tmp/revisao-ponte/ponte.py#L264-L267)
   - `harvest_judgement` coleta todas as células `status != 'erro'` da rodada, sem restringir a `mind IN (judge["minds"])` (diferente de `harvest_convergences`).
   - `decide_ponte` só atualiza `chat_convergences.status` quando `kind == "convergencia"`, deixando `chat_convergences` desatualizado quando decidido via `juiz`.

10. **Busca da aresta existente sem `ORDER BY` e regressão em `last_used` (Bug temporal)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L189-L211)
    - `SELECT edge_id, weight FROM edges ... .fetchone()` não ordena resultados; se houver mais de uma aresta válida `(anchor, target, REL)`, escolhe uma arbitrária.
    - Aprovação com `at_date` anterior a uma aresta já existente (`valid_from > at_date`) cria aresta duplicada; e `UPDATE learning_state SET last_used=?` pode sobrescrever `last_used` com data mais antiga.
    - Na 1ª aprovação não cria linha em `learning_state`; após 2 aprovações, `uses == 1` (confirmar se `uses` conta reforços ou usos totais).

11. **Validações de entrada frouxas (Bug)** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L123-L128), [ponte.py](file:///tmp/revisao-ponte/ponte.py#L226-L228)
    - `harvest_convergences` não valida `minds` vazio (`len(minds) == 0` geraria hipótese com 0 mentes, 0 células e `confidence = 0.4`).
    - `sanitize_output(decided_by, 80)`: se `decided_by=None` for convertido para `"None"` por `sanitize_output`, passa na checagem `if not who:`.

---

### 4. Baixo

12. **Acoplamento a função privada e performance** — [ponte.py](file:///tmp/revisao-ponte/ponte.py#L172-L179), [ponte.py](file:///tmp/revisao-ponte/ponte.py#L223)
    - `decide_ponte` chama `schema._check_date(at_date)` (helper privado de outro módulo).
    - `_resolve_term` faz full table scan em `nodes` a cada termo aprovado; `ponte_hipoteses` não tem índices em `(table_id, round)`, `status` ou `anchor_node`.
    - `source` gravado na aresta ([ponte.py](file:///tmp/revisao-ponte/ponte.py#L248-L249)) não inclui `cells`, `judgement_id` nem `decided_by`.

---

### 5. Testes faltantes em [test_ponte.py](file:///tmp/revisao-ponte/test_ponte.py)

- **Crítico:**
  - Rejeitar termo (`convergencia`) e depois aprovar `juiz` da mesma rodada -> garantir que o termo rejeitado **não** vira sinapse.
  - Rejeitar hipótese `kind="juiz"` -> garantir que `harvest_judgement` não ressuscita mesmo após apagar linha de `ponte_hipoteses`.
- **Alto:**
  - Aprovar `convergencia` e depois `juiz` da mesma rodada -> verificar se há double-counting em `learning_state`.
  - Rollback/atomicidade quando aprovação `juiz` falha no 2º termo (ex.: auto-laço `target == anchor`).
  - Termo resolvendo para a própria âncora (`target == anchor`), inclusive via `alias`/normalização e com âncora `TermoConvergente`.
  - Resolução de termo por `aliases` e por remoção de acentos, além de colisão de slug (`"busca por ia"` vs `"busca-por-ia"`).
  - Chamada de `harvest_convergences` / `harvest_judgement` com `anchor_node` diferente para a mesma rodada/julgamento.
- **Médio:**
  - `harvest_convergences` em rodada sem convergências; `harvest_judgement` com `judgement_id` inexistente, âncora inexistente, ou juiz `rejeitada`/`erro`.
  - `decide_ponte` com `hypothesis_id` inexistente, `decision` inválida, `at_date` inválido, `decided_by` só espaços/`None`, e hipótese `juiz` sem convergências na rodada.
  - Exclusão de células com `status == 'erro'` em `cells` (tanto em `convergencia` quanto em `juiz`) e teto de `confidence` (`0.75 < 0.8`) com 5+ mentes.
  - Atualização de `chat_convergences.status` após aprovação e rejeição; reforço de aresta pré-existente vs criação de nova aresta quando a anterior expirou (`valid_to <= at_date`).


---

## Correções aplicadas

- **Crítico 1 (rejeição ressuscitava via juiz):** aprovação do juiz filtra termos rejeitados por status e por memória de rejeição; se só restar termo rejeitado, a decisão falha e nada é criado. Regressão `test_termo_rejeitado_nao_ressuscita_via_juiz`.
- **Crítico 2 (TOCTOU):** reivindicação por UPDATE condicional com checagem de rowcount antes dos efeitos, tudo numa transação; SQL direto no lugar de `schema.*` com `with db:` aninhado (atomicidade real).
- **Alto 3 (double-counting):** mesma evidência aprovada por convergência e juiz não fortalece duas vezes. Regressão própria.
- **Alto 5:** `candidate_key` inclui a âncora; segunda âncora tem hipótese própria. Regressão própria.
- **Alto 6:** slug normalizado, auto-laço recusado antes de criar nó, termo vazio recusado.
- **Alto 7:** FKs declaradas; âncora revalidada na decisão.
- **Médio 8–11:** aprovação também entra em `review_decisions`; células do juiz restritas às mentes julgadas; `chat_convergences.status` sincronizado nas duas vias; aresta existente ordenada e `last_used` sem regressão; convergência com menos de 2 mentes ignorada; `decided_by` não-string recusado.
- Limite que continua: escopo da rejeição é (tabela, rodada, âncora, termo) — termo que reaparece em rodada nova volta como candidato, por desenho: evidência nova merece decisão nova.
