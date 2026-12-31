Revisão restrita a `candidate_key`, `filter_rejected` e sua integração no `main` em [extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py) e [test_extrator_rejeicao.py](file:///tmp/rev-extrator/test_extrator_rejeicao.py).

---

### 1. Chave instável (`candidate_key` + geração no `main`)

- **Coocorrência sem ordenação canônica** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L61-L63), [L106-L115](file:///tmp/rev-extrator/extrator_revisavel.py#L106-L115)): `mentionedWith` é simétrico (o próprio `main` trata `existing` como simétrico em [L82-L83](file:///tmp/rev-extrator/extrator_revisavel.py#L82-L83)), mas nem `add()` nem `candidate_key()` ordenam `(src, dst)`. Como `found` depende da ordem de `entities.items()` (sem `ORDER BY` em `SELECT ... FROM nodes` e sujeita a ordem de aliases), a mesma coocorrência pode sair como `A:mentionedWith:B` numa execução e `B:mentionedWith:A` noutra, gerando chaves diferentes.
- **Delimitador `:` sem escape** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L63)): `f"extrator:{c['tipo']}:{c['src']}:{c['rel']}:{c['dst']}"` não escapa `:`. Se `src` ou `dst` contiverem `:` (IDs/URIs, horários, padrões de `NEW_ENTITY_PATTERNS`), há risco de ambiguidade/colisão entre campos.
- **Valores não normalizados em `dst`/`src`** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L121-L132)): `preco` preserva variações de escrita (`R$1.000` vs `R$1000` vs `R$1.000,00`), `status` vai com acento/espaço cru de `STATUS_WORDS`, e `entidade_nova` usa `pattern.split("|")[0]` cru. Qualquer variação superficial muda a chave.
- **Dois esquemas de identidade no mesmo arquivo** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L63), [L88-L98](file:///tmp/rev-extrator/extrator_revisavel.py#L88-L98)): `add()` deduplica por `sha256("|".join(...))[:12]` (`id`), enquanto `filter_rejected` usa `candidate_key` com `:`, e o campo `candidate_key` **nem é gravado** em `candidatos.json`.

---

### 2. Rejeição que volta (`filter_rejected` + integração no `main`)

- **Rejeição de coocorrência invertida volta**: se `extrator:coocorrencia:a:mentionedWith:b` foi rejeitado e na rodada seguinte os nós vierem em ordem invertida, `candidate_key` vira `extrator:coocorrencia:b:mentionedWith:a` e o candidato volta para a fila.
- **Descasamento de chave entre fila e `review_decisions`**: como `candidatos.json` exporta apenas `id` (hash de 12 chars) e não `candidate_key`, qualquer consumidor (`revisao.json` / `aplicar_revisao.py`) que salve `id` ou monte a string diferente fará `candidate_key(c) not in rejected` dar sempre `True` — 100% das rejeições voltam silenciosamente.
- **Teste não pega divergência de contrato** ([test_extrator_rejeicao.py](file:///tmp/rev-extrator/test_extrator_rejeicao.py#L14-L18)): o teste usa `rel` fictícios (`"statusOf"`, `"priceOf"`, `dst: "r997"`) que nem existem no `main` (`"statusHint"`, `"pricedAs"`, `"R$..."`) e reutiliza `ext.candidate_key(cands[0])` na gravação e na leitura (tautologia).
- **Apenas `decision='rejeitado'` é filtrado** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L74-L76)):
  - Decisões com outra grafia/sinônimo ou capitalização passam direto.
  - Se `review_decisions` for log append-only (histórico), não considera apenas a **última** decisão por `candidate_key`: um item rejeitado e depois reaberto/aprovado continua suprimido para sempre.
  - Candidatos já **aprovados** de tipos `data`, `preco`, `status` e `entidade_nova` voltam toda vez para `candidatos.json`, porque `main` só checa `existing` para `coocorrencia` ([L114](file:///tmp/rev-extrator/extrator_revisavel.py#L114)) e `filter_rejected` só filtra `'rejeitado'`.
- **Rejeição pendente em `revisao.json`**: o cabeçalho diz que decisões são registradas em `revisao.json` e aplicadas por `aplicar_revisao.py`, mas `main` só consulta `memoria_derivada.db`. Se o extrator rodar antes de `aplicar_revisao.py` (ou após reconstruir o DB derivado), rejeições voltam.

---

### 3. Tabela ausente (`filter_rejected` + `main`)

- **Fail-open silencioso** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L70-L73), [L134-L136](file:///tmp/rev-extrator/extrator_revisavel.py#L134-L136)): quando `review_decisions` não existe, `filter_rejected` retorna `(candidates, 0)` sem sinalizar nada. No `main`, `if suprimidos:` não imprime nada — fica impossível distinguir "nenhum candidato rejeitado" de "memória de rejeição ausente/perdida".
- **Verificação parcial de schema** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L70-L76)): checa só `type='table' AND name='review_decisions'`. Se for uma `VIEW`, ignora silenciosamente; se a tabela existir com schema antigo/sem as colunas `candidate_key` ou `decision`, estoura `sqlite3.OperationalError` sem tratamento.
- **Sem cobertura de teste**: [test_extrator_rejeicao.py](file:///tmp/rev-extrator/test_extrator_rejeicao.py) não testa banco sem `review_decisions`.

---

### 4. Governança

- **Decisão humana acoplada a banco derivado** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L80)): `main` lê `review_decisions` de `memoria_derivada.db`. Se esse banco for regenerado a partir das fontes, o histórico de rejeições some e o fail-open em `filter_rejected` mascara a perda.
- **Supressão sem trilha de auditoria** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L76-L77), [L134-L136](file:///tmp/rev-extrator/extrator_revisavel.py#L134-L136)): `filter_rejected` descarta os itens e devolve apenas um inteiro (`suprimidos`). Nada registra quais chaves foram suprimidas, por qual decisão/autor/data, nem permite auditar o que deixou de aparecer em `candidatos.json`.
- **Ignora autor e ciclo de vida da decisão** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L74-L76), [test_extrator_rejeicao.py](file:///tmp/rev-extrator/test_extrator_rejeicao.py#L18)): o teste passa `"humano"` para `schema.decide(...)`, mas `filter_rejected` não verifica quem rejeitou (humano vs. automação), nem se há decisão mais recente, nem se surgiu evidência nova relevante — qualquer linha `'rejeitado'` censura o candidato indefinidamente.
- **Conexão aberta fora de modo somente leitura e sem fechamento** ([extrator_revisavel.py](file:///tmp/rev-extrator/extrator_revisavel.py#L80)): `sqlite3.connect(LAB / "memoria_derivada.db")` abre em leitura/escrita (contrariando o contrato somente leitura do extrator; cria arquivo vazio se o caminho não existir) e nunca fecha `con`.
