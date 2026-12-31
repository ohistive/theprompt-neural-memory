Revisão de [preditiva.py](file:///tmp/rev-preditiva/preditiva.py) e [test_preditiva.py](file:///tmp/rev-preditiva/test_preditiva.py) organizada pelos eixos pedidos.

---

### 1. Calibração (bugs reais de modelagem e matemática)

- **Confiança sobe mesmo errando acima do limite (erro de formulação)** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L89-L93):
  `delta = LEARN_RATE * (correct - pred["probability"])` usa a probabilidade **relativa** (`p`, normalizada entre concorrentes usando `weight * confidence`) para atualizar a confiança **absoluta** (`confidence`, cujo piso de afirmação é `0.8`).
  - *Exemplo*: duas sinapses empatadas (`p = 0.5`). Se a prevista acerta **60%** das vezes (muito abaixo de `0.8`), `E[correct - p] = +0.1 > 0`, logo `confidence` **sobe até `0.99`** em vez de cair abaixo de `0.8`. O mecanismo contradiz a própria premissa do cabeçalho.
- **Sinapse errada é calibrada — ou nenhuma** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L83-L88):
  `record_prediction` não salva `edge_id` em coluna própria (só como texto em `basis`). Na hora de resolver, `resolve()` busca a aresta por `(src, dst, rel)` na data da **resolução** ordenada por `confidence DESC LIMIT 1`:
  1. Se a sinapse que gerou a previsão expirou (`valid_to`) entre a previsão e a resolução, `edge` é `None` e a calibração falha silenciosamente.
  2. Se outra sinapse para o mesmo `(src, dst, rel)` surgiu depois com confiança maior, `resolve()` altera a sinapse errada.
  3. A query não aplica os mesmos filtros de `schema.asserted_edges` (ex.: piso `0.8` ou status ativo), podendo calibrar uma aresta não afirmável.
- **Morte irreversível da sinapse (*starvation*)**:
  Ao cair abaixo de `0.8`, a sinapse sai de `asserted_edges`, deixa de ser prevista e **nunca mais recebe feedback** para se recuperar se o mundo mudar (*concept drift*). Não é apagada, mas fica permanentemente congelada.
- **Brier score binário sobre top-1 + viés de seleção** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L76) e [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L97-L122):
  Como só o `top = dist[0]` é gravado, o Brier mede apenas `(p_top - correct)^2` (ignorando o resto da distribuição) e concentra previsões em `p >= 1/K` (em 2 classes, `p >= 0.5`), mascarando descalibração nas caudas.
- **Faixas do `calibration_report`** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L106-L119):
  - `int(r["probability"] * 10) / 10` cria uma faixa `"1.0"` separada de `[0.9, 1.0)` apenas para `p == 1.0`, além de estar sujeito a erro de ponto flutuante nas fronteiras (ex.: `0.29 * 10 = 2.8999...`).
  - Agrega todas as relações (`rel`) e períodos juntos (risco de Paradoxo de Simpson: uma relação superconfiante compensa outra subconfiante).
  - Não reporta previsões **pendentes** (oculta viés de resolução seletiva) e devolve schema incompleto quando vazio (`{"resolvidas": 0}` sem as demais chaves).

---

### 2. Vazamento temporal

- **Mutação in-place de `edges.confidence` destrói o passado** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L92-L93):
  `resolve()` sobrescreve `edges.confidence` diretamente sem versionamento temporal. Qualquer chamada posterior de `predict(db, ..., at_date_passada)` (replay/backtest) lê confianças já contaminadas por desfechos futuros.
- **Sem coluna `predicted_at` e sem validação de ordem temporal** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L16-L27) e [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L68-L81):
  `at_date` da previsão só é salvo como string em `basis`, enquanto `created_at` grava `now_iso()`. `resolve()` não valida `resolve.at_date >= predict.at_date` — aceita resolver uma previsão com data anterior à própria previsão.
- **Bitemporalidade ausente**:
  `predict()` filtra apenas por tempo válido (`schema.asserted_edges(db, at_date)`), sem filtrar por tempo de conhecimento/ingestão. Uma aresta inserida hoje com `valid_from` retroativo vaza informação futura em previsões para datas passadas.
- **Comparação lexicográfica de datas sem validação de formato** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L85):
  `valid_from <= ?` em `TEXT` quebra silenciosamente se misturar `"2026-01-16"` com timestamps ISO completos ou fusos diferentes.

---

### 3. Distribuição

- **`ZeroDivisionError` e pesos negativos** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L46-L48):
  Se todas as sinapses afirmáveis tiverem `weight == 0`, `total == 0` lança `ZeroDivisionError`. Pesos negativos geram probabilidades fora de `[0, 1]`, estourando a `CHECK` constraint só no `INSERT`.
- **Armadilha da sinapse única (`probability = 1.0` artificial)** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L46-L49):
  Quando sobra apenas uma sinapse afirmável (inclusive logo após a concorrente cair abaixo de `0.8`!), `weight * confidence / total == 1.0` sempre. Uma sinapse com `confidence = 0.81` passa a afirmar com **100% de certeza**: acertando, `delta = 0` (nunca sobe); errando, leva Brier máximo (`1.0`) e cai direto para `0.71`. Além disso, normalizar para soma `1.0` assume mundo fechado (ignora desfechos não modelados ou abaixo de `0.8`).
- **Multigrafo / `dst` duplicado não agregado** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L47-L50):
  Se houver mais de uma aresta ativa para o mesmo `(subject, rel, dst)`, `predict()` não soma suas forças por `dst`: divide a probabilidade entre entradas duplicadas, podendo inverter o vencedor `dist[0]` e registrar probabilidade subestimada.
- **Desempate arbitrário**:
  Em empate de probabilidade, `sorted(..., key=lambda d: (-d["probability"], d["dst"]))` escolhe o `dst` alfabeticamente menor sem sinalizar indecisão.

---

### 4. Idempotência e integridade transacional

- **TOCTOU em `resolve()`** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L71-L82):
  A checagem `pred["resolved_at"] is not None` ocorre **fora** de `with db:`. Sob concorrência, duas chamadas simultâneas passam pela checagem e aplicam `delta` **duas vezes** em `edges.confidence`. O correto seria um `UPDATE predictions ... WHERE id=? AND resolved_at IS NULL` dentro da transação checando `cur.rowcount == 1`.
- **Retorno `None` ambíguo em `resolve()`** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L73-L74):
  Não distingue: (a) `prediction_id` inexistente, (b) reenvio idempotente com o mesmo `actual_dst`, (c) tentativa conflitante com `actual_dst` diferente (que hoje é engolida silenciosamente como `None`).
- **`record_prediction()` não é idempotente** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L53-L65):
  Chamar duas vezes para o mesmo `(subject, rel, at_date)` (ou mesmo evento) insere previsões duplicadas; resolver ambas aplica dupla atualização na confiança da mesma sinapse.
- **`executescript(DDL)` quebra transações externas** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L34-L35):
  `ensure(db)` roda `db.executescript(DDL)` em toda função pública. No `sqlite3` do Python, `executescript()` faz **commit implícito** de qualquer transação pendente na conexão antes de executar.

---

### 5. Governança e auditoria

- **Mutação sem trilha de auditoria**:
  A docstring afirma *"Previsão é candidata: nunca vira fato nem ação sem aprovação humana"*, mas `resolve()` altera diretamente `edges.confidence` sem registrar `old_confidence`, `new_confidence`, `delta`, `prediction_id` causador, nem quem validou o `actual_dst` (risco de envenenamento por feedback não verificado).
- **Dependência silenciosa de `PRAGMA foreign_keys`** — [preditiva.py](file:///tmp/rev-preditiva/preditiva.py#L18-L25):
  Se `schema.connect()` não habilitar `PRAGMA foreign_keys = ON`, um typo em `actual_dst` passa sem erro, marca `correct = 0` e degrada a confiança de uma sinapse correta.
- **Resolução em lote / fora de ordem**:
  Se várias previsões são abertas antes da primeira resolução e resolvidas juntas, o `probability` gravado em cada uma fica defasado em relação às atualizações já aplicadas na mesma sinapse, amplificando oscilações de `confidence`.

---

### 6. Lacunas em [test_preditiva.py](file:///tmp/rev-preditiva/test_preditiva.py)

- `test_erro_repetido_derruba_abaixo_do_piso` ([L49-L59](file:///tmp/rev-preditiva/test_preditiva.py#L49-L59)): não verifica que `"responde"` de fato sumiu de `predict()`, nem percebe que após a queda de `"responde"` o loop passa a prever `"ignora"` com `p = 1.0`.
- `test_resolver_duas_vezes_e_idempotente` ([L61-L66](file:///tmp/rev-preditiva/test_preditiva.py#L61-L66)): só testa o retorno `None`; não verifica se `predictions` e `edges.confidence` permaneceram intactos, nem testa conflito de `actual_dst`.
- `test_relatorio_calibracao` ([L68-L78](file:///tmp/rev-preditiva/test_preditiva.py#L68-L78)): só faz `assertIn("faixas", rep)` sem validar o conteúdo das faixas, `brier_medio` ou banco sem resoluções.
- **Não há nenhum teste** para: vazamento temporal (`resolve` anterior à previsão, backtest após `resolve`), sinapse única (`p = 1.0`), `weight = 0`, `dst` duplicado, sinapse expirada antes do `resolve`, taxa de acerto intermediária (ex.: 60% não derrubando confiança), ou `actual_dst` inválido.
