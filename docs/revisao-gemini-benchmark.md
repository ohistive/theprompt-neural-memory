Revisão técnica de [benchmark_limpo.py](file:///tmp/rev-bench/benchmark_limpo.py) sob a ótica de revisor externo.

---

### 1. Vazamentos restantes e falhas de protocolo

- **Separação de sementes é ilusória** ([L26-L57](file:///tmp/rev-bench/benchmark_limpo.py#L26-L57)): o cabeçalho afirma que fatos e perguntas vêm de sementes e códigos separados, mas `seed=999` em `gerar_perguntas` só faz `rng.shuffle(perguntas)`. A geração das perguntas espelha deterministicamente a regra interna de `gerar_fatos` (`i % 3 == 0 and rel == "statusOf"` → `"2026-02-15"`, copiando `range(0, N_ENT, 3)` e `"2026-02-01"`). Não há perguntas temporais fora desse padrão exato (ex.: datas anteriores a `2026-01-01` ou perguntas em `2026-02-15` para entidades/relações sem mudança).
- **Vazamento de esquema na interface de consulta** ([L54-L65](file:///tmp/rev-bench/benchmark_limpo.py#L54-L65)): o motor não recebe linguagem natural — recebe `(src, rel, data)` já normalizados nos identificadores exatos do banco (`ent0`, `statusOf`, `2026-02-15`). Toda a parte difícil de um sistema de memória (extração de entidade/relação, desambiguação, resolução temporal) foi resolvida antes do benchmark.
- **Bug de gabarito em `verdade`** ([L45-L49](file:///tmp/rev-bench/benchmark_limpo.py#L45-L49)): se `ent{i}` (com `i % 3 == 0`) não recebeu `statusOf` em `2026-01-01` (nos 25% ausentes), o fato de `2026-02-01` ainda cai em `verdade.setdefault((src, rel, "2026-01-15"), dst)` e grava `"status_novo"` como válido em janeiro. Hoje isso só não quebra o score porque o loop nunca pergunta `2026-01-15` para `i % 3 == 0 and rel == "statusOf"`, mas o gabarito está corrompido para consultas retroativas.
- **Desempate silencioso no motor de grafo** ([L60-L65](file:///tmp/rev-bench/benchmark_limpo.py#L60-L65), [L94](file:///tmp/rev-bench/benchmark_limpo.py#L94)): todas as arestas são inseridas com `weight=0.9`, `confidence=0.95` e sem `valid_to`. Se `schema.asserted_edges(db, "2026-02-15")` devolver tanto o fato de janeiro quanto o de fevereiro, `max(..., key=weight*confidence)` empata exatamente e passa a depender da ordem interna de retorno do SQL/banco (ou de uma regra implícita de sobrescrita dentro de `schema.py`, não auditável pelo benchmark).

---

### 2. Viés estrutural a favor do grafo (baseline TF-IDF como espantalho)

O `motor_texto` ([L68-L82](file:///tmp/rev-bench/benchmark_limpo.py#L68-L82)) está estruturalmente sabotado em quatro pontos:

1. **O TF-IDF é cego ao tempo**: `motor_grafo` recebe e filtra por `p["data"]`, enquanto `motor_texto` monta `q = Counter([p["src"], p["rel"].lower()])` e **ignora `p["data"]`**, mesmo as frases contendo `desde {vf}`.
2. **Empate temporal sempre favorece o fato antigo**: para `ent0 statusOf`, as frases de janeiro e fevereiro têm exatamente os mesmos tokens da consulta (`ent0`, `statusof`) e portanto score idêntico. Como o loop usa `if score > best_score:` ([L77](file:///tmp/rev-bench/benchmark_limpo.py#L77)), ele sempre retém a primeira frase inserida (`2026-01-01`) e erra 100% das atualizações de fevereiro sempre que houve fato em janeiro.
3. **Sem limiar de abstenção (falso positivo garantido)**: basta `score > 0.0` para responder. Como quase toda entidade aparece em outras relações e toda relação aparece em dezenas de frases, qualquer pergunta de relação ausente dá match parcial em `src` ou `rel` e retorna uma resposta errada. Assim, `taxa_fp` do TF-IDF tende a ~100% por construção, enquanto o grafo faz filtro booleano exato (`src == p["src"] and rel == p["rel"]`).
4. **Tarefa moldada como lookup exato de tabela**: todas as perguntas são `1-hop` de chave exata `(src, rel, data) -> dst`, sem texto livre, paráfrase ou ruído. Comparar filtro exato sobre tuplas estruturadas contra bag-of-words sem filtro nem threshold não é uma comparação justa entre paradigmas de memória.

---

### 3. Métricas faltantes

- **Separação entre erro factual e abstenção indevida**: quando `p["esperado"]` não é `None`, o código só conta `acertos` ([L106-L107](file:///tmp/rev-bench/benchmark_limpo.py#L106-L107)). Não distingue responder um fato errado/obsoleto de se abster (`None`).
- **Precisão real sobre respostas emitidas**: `total_resp` é calculado em [L108-L109](file:///tmp/rev-bench/benchmark_limpo.py#L108-L109) mas **nunca é reportado**. O campo chamado `precisao_top1` ([L114](file:///tmp/rev-bench/benchmark_limpo.py#L114)) na verdade é acurácia/recall condicionado às perguntas com resposta (`acertos / com_resposta`), não precisão (`acertos / total_resp`). Faltam Precision, Recall e F1 reais.
- **Estratificação por tipo de pergunta**: junta estáticas (`2026-01-15`) e atualizações temporais (`2026-02-15`) num único número, escondendo se o ganho vem de tempo, de abstenção ou de lookup simples.
- **Calibração / curva de abstenção**: para um recuperador com score contínuo (TF-IDF/BM25/embeddings), é necessário avaliar Precision-Recall, Risk-Coverage ou threshold calibrado em conjunto de validação — não um ponto arbitrário `score > 0`.
- **Incerteza estatística**: roda 1 única semente (`seed=42`), com apenas 240 perguntas e 20 casos temporais (`N_ENT / 3`). Faltam múltiplas seeds e intervalos de confiança.
- **Custo e escala**: não mede latência (p50/p95), tempo de ingestão nem memória (e `motor_texto` ainda reconstrói `docs` e `df` a cada consulta).
- **Cardinalidade > 1**: assume 1 único alvo esperado; não mede `Recall@k` ou `MRR` para relações multi-valor (`worksOn`, `dependsOn`).

---

### 4. O que o resultado NÃO prova

- **Não prova que "memória em grafo" supera recuperação textual (RAG/BM25/embeddings)**: prova apenas que um filtro exato por `(src, rel, data)` vence um TF-IDF mínimo sem data, sem conjunção de termos e sem limiar de abstenção.
- **Não prova vantagem de estrutura de grafo**: `motor_grafo` não faz travessia, raciocínio multi-hop, resolução de caminhos nem inferência relacional — é um lookup plano de 1 salto que uma tabela SQL ou dicionário `(src, rel) -> [(vf, dst)]` resolveria igualmente.
- **Não prova funcionamento em linguagem natural nem ponta a ponta**: pula integralmente a etapa de extração de triplas a partir de texto (onde grafos costumam perder informação, introduzir ruído e sofrer com sinônimos/correferência).
- **Não prova robustez temporal**: testa apenas um padrão único e previsível (uma troca em `2026-02-01` consultada em `2026-02-15`). Não testa `valid_to` explícito, múltiplas versões sucessivas, ingestão fora de ordem cronológica, nem consultas retroativas (`2026-01-15`) em entidades que mudaram depois.
- **Não prova utilidade de `weight` e `confidence`**: ambos são constantes idênticas (`0.9` e `0.95`) em todas as arestas, então resolução de conflito por confiança nunca é testada.
