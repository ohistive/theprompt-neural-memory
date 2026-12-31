Revisão direta dos 7 arquivos Python da pasta, sem edições.

---

### 1) Bugs e riscos reais (por arquivo)

- **[prototipo.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/prototipo.py)**
  - **Loop infinito na inferência transitiva ([L137-L147](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/prototipo.py#L137-L147))**: a CTE recursiva `transitive()` não tem limite de profundidade nem controle de nós visitados; qualquer ciclo em `dependsOn` trava a query até estourar memória. Além disso, **ignora `valid_from`, `valid_to` e `confidence`** — propaga dependências expiradas ou não confiáveis.
  - **Decaimento sem piso e destrutivo ([L150-L165](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/prototipo.py#L150-L165))**: `hebbian_and_decay()` sobrescreve `edges.weight` direto sem piso (tende a zero) e decai inclusive arestas já encerradas.
  - **Re-propagação inútil na ativação ([L100-L124](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/prototipo.py#L100-L124))**: `frontier = dict(nxt)` coloca na próxima fronteira nós cujo `gain` não superou `scores[node]`, reprocessando caminhos dominados. Também não filtra `confidence` mínimo.
  - **Indeterminismo e falta de integridade ([L26-L40](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/prototipo.py#L26-L40), [L96-L97](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/prototipo.py#L96-L97), [L127-L134](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/prototipo.py#L127-L134))**: sem `FOREIGN KEY`, `label()` quebra com `TypeError` se o nó não existir; `price_at()` não tem `ORDER BY` nem filtro de confiança (sobreposição temporal retorna linha arbitrária).

- **[aprendizado.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aprendizado.py)**
  - **Decaimento não existe de fato ([L124-L134](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aprendizado.py#L124-L134))**: o decaimento exponencial com piso só roda num `print` de simulação (`LIMIT 4`). No banco, `effective_weight` só aumenta e nunca decai. Além disso, `last_used` é inicializado hardcoded em `'2026-12-30'` ([L71](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aprendizado.py#L71)).
  - **Sobrescrita silenciosa de aprovação humana ([L103-L105](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aprendizado.py#L103-L105))**: `INSERT OR REPLACE INTO rule_candidates VALUES (..., 'aguardando aprovação')` reseta o `status` para `'aguardando aprovação'` toda vez que o script roda, apagando decisões já tomadas.
  - **Reforço incompleto quando há múltiplas relações entre o mesmo par ([L86-L97](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aprendizado.py#L86-L97))**: consulta `WHERE src=? AND dst=?` com `.fetchone()`, reforçando só uma relação arbitrária se o par tiver mais de uma aresta.
  - **Dessincronização com `edges` e regressão de `last_used` ([L69-L72](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aprendizado.py#L69-L72), [L93-L96](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aprendizado.py#L93-L96))**: arestas deletadas em `edges` ficam fantasmas em `learning_state`; arestas expiradas ou com `confidence < 0.8` entram e são reforçadas; inserir episódio com data anterior sobrescreve `last_used` para trás.

- **[extrator_revisavel.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/extrator_revisavel.py)**
  - **Falsos positivos estruturais em `STATUS_WORDS` ([L101](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/extrator_revisavel.py#L101))**: checagem por substring sem fronteira de palavra (`norm(w) in text`). Exemplo concreto no próprio domínio: `"pendente"` casa dentro de `"QA independente"`; `"entregue e não lida"` dispara também `"entregue"` e `"não lida"`.
  - **Explosão de fatos espúrios por produto cartesiano ([L98-L109](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/extrator_revisavel.py#L98-L109))**: toda data, preço e status na linha é atribuído a todas as entidades encontradas na mesma linha (`found[:5]`), truncadas pela ordem do dicionário e não pela proximidade no texto.
  - **Vazamento de PII na redação ([L47-L50](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/extrator_revisavel.py#L47-L50))**: `redact()` só mascara e-mail e `\d{9,}`. Telefones formatados (`(11) 99999-9999`), CPF, CNPJ e tokens alfanuméricos vão em texto claro para `candidatos.json`.
  - **Perda de procedência e colisão de aliases ([L53-L60](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/extrator_revisavel.py#L53-L60), [L71-L79](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/extrator_revisavel.py#L71-L79))**: `add()` guarda só a 1ª procedência e descarta as demais; `entities[norm(clean)] = node_id` sobrescreve colisões silenciosamente e aceita aliases de 2 caracteres (`len >= 2`).
  - **Supressão errada de coocorrência ([L65-L66](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/extrator_revisavel.py#L65-L66))**: `existing` ignora `rel` e validade temporal; qualquer aresta antiga entre `(a, b)` suprime novas relações. Além disso, `LAB` e `SOURCES` usam caminhos hardcoded em `Path.home()` ([L25-L27](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/extrator_revisavel.py#L25-L27)).

- **[aplicar_revisao.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aplicar_revisao.py)**
  - **Schema mismatch / `INSERT` posicional ([L19](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aplicar_revisao.py#L19), [L31](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aplicar_revisao.py#L31))**: `INSERT INTO nodes VALUES (?,?,?,?,?)` e `INSERT INTO edges VALUES (?,?,?,?,?,?,?,?)` sem listar colunas. Diverge do schema de `prototipo.py` (3 colunas em `nodes`, 11 em `edges`) e quebra em qualquer evolução de tabela.
  - **Deleção física hardcoded ([L38-L40](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aplicar_revisao.py#L38-L40))**: `DELETE FROM edges WHERE src='tudo' ...` viola a regra de "nada é apagado" e acopla um patch pontual ao script aplicador (junto com data `'30/12/2026'` e queries hardcoded no final).
  - **Arestas órfãs e bloqueio de reativação ([L27-L35](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aplicar_revisao.py#L27-L35))**: não valida se `src`/`dst` existem em `nodes` (quebra `label()` na L50 e o JS de `cerebro.html`); `exists` ignora `valid_to`, impedindo nova vigência do mesmo fato e nunca encerrando fatos contraditórios anteriores.

- **[gerar_cerebro.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/gerar_cerebro.py)**
  - **XSS armazenado e quebra de `<script>` ([L17](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/gerar_cerebro.py#L17), [L113-L126](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/gerar_cerebro.py#L113-L126), [L144](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/gerar_cerebro.py#L144))**: `__DATA__` injeta JSON sem escapar `</script>`, e o painel concatena `seed.label`, `seed.note`, `e.rel`, `other.label` e `e.provenance` diretamente em `innerHTML` sem sanitização.
  - **Ignora validade temporal ([L100-L111](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/gerar_cerebro.py#L100-L111))**: `activate()` filtra `confidence < 0.8`, mas propaga e exibe fatos já expirados (`valid_to < hoje`) como se estivessem vigentes.
  - **Crash em aresta órfã e coluna duplicada na query ([L14-L16](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/gerar_cerebro.py#L14-L16), [L114-L121](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/gerar_cerebro.py#L114-L121))**: `e.*` + `AS weight` gera coluna duplicada dependente da ordem do `dict(Row)`; `byId[id].label` lança `TypeError` se houver referência órfã.

- **[teste_cego.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/teste_cego.py) e [teste_sujo.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/teste_sujo.py)**
  - **Vazamento do gabarito no motor do grafo ([teste_cego.py L112-L120](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/teste_cego.py#L112-L120), [L156-L160](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/teste_cego.py#L156-L160))**: `INTENT` contém exatamente as palavras das paráfrases de teste (`"comanda"`, `"criacao"`, `"mao"`, `"sediada"`, `"tocando"`, `"repita"`) e há um multiplicador `2.5` específico para `"indiretamente"` no `depth == 2`. O benchmark não mede generalização real.
  - **Semente única por substring ([teste_cego.py L137-L140](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/teste_cego.py#L137-L140), [teste_sujo.py L104-L106](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/teste_sujo.py#L104-L106))**: `seeds[:1]` descarta perguntas com duas entidades; `norm(n) in q_norm` sem fronteira de palavra gera matches falsos em nomes curtos.
  - **Desconexão do sistema real e limiar inconsistente ([teste_sujo.py L110-L120](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/teste_sujo.py#L110-L120))**: os testes reimplementam um motor em listas Python (não testam o SQLite nem `learning_state`), usam corte de confiança `0.6` (enquanto `aplicar_revisao.py` e `gerar_cerebro.py` usam `0.8`), e resolvem `sameAs` só em 1 salto unidirecional.

---

### 2) Falhas de desenho do aprendizado e da governança

1. **Reforço hebbiano sem freio (efeito Mateus / runaway)**:
   - Sem decaimento real persistido, sem normalização competitiva (homeostase) e sem **sinal negativo** (quando uma associação ativada leva a erro ou retratação), toda consulta apenas reforça os caminhos já dominantes. O grafo fica progressivamente viciado nos mesmos atalhos.
2. **Três eixos misturados sem contrato único (peso × confiança × validade)**:
   - Cada arquivo aplica uma regra diferente: `prototipo.py` multiplica `weight * confidence` sem corte; `gerar_cerebro.py` corta `confidence < 0.8` mas ignora `valid_to` e não pondera por `confidence`; `teste_sujo.py` corta em `0.6`; `aprendizado.py` reforça tudo sem checar nem confiança nem validade.
   - Falta separar formalmente: **validade** (gate binário temporal), **confiança** (gate epistêmico alimentado por evidências/revisão, nunca por uso) e **peso efetivo** (saliência de recuperação).
3. **Consolidação ("sono") é cenográfica**:
   - Em `aprendizado.py`, só consolida padrões cujas frases já existem hardcoded em `RULE_TEXT` (2 padrões). Não generaliza estrutura de grafo, não considera janela temporal (3 falhas em 3 dias ≠ 3 falhas em 2 anos), nem tem caminho de promoção de `rule_candidates` aprovado para um nó `Rule` conectado no grafo.
4. **Governança sem memória de rejeição nem bitemporalidade real**:
   - Candidatos rejeitados não são gravados em lugar nenhum — o extrator recria os mesmos falsos positivos a cada execução (fadiga de revisão).
   - `recorded_at` desaparece na camada aplicada por `aplicar_revisao.py`: sem `recorded_at` + encerramento não destrutivo (`valid_to`/`superseded_by`), não é bitemporal (não responde "o que sabíamos na data X?").
   - Não há resolução de conflito na escrita: aprovar um novo preço/status não encerra o anterior.
   - `provenance` é texto livre concatenado, impossibilitando rastrear múltiplas evidências independentes ou revogar em lote fatos vindos de uma fonte corrompida.
5. **Extração de entidades novas é lista fixa**:
   - `NEW_ENTITY_PATTERNS` em `extrator_revisavel.py` só detecta 6 termos previamente digitados no código; não há descoberta real de entidades.

---

### 3) O que quebra ao escalar para 10 mil nós

Assumindo 10 mil nós e ~50k–200k arestas (com hubs de grau 500+):

1. **Visualização `cerebro.html` trava o navegador imediatamente ([gerar_cerebro.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/gerar_cerebro.py))**:
   - Layout de força é $O(N^2)$ por frame ($10^8$ cálculos a 60 FPS).
   - Cálculo inicial de raio faz `DATA.nodes.map(... DATA.edges.filter(...))` = $O(N \times E)$ (~$10^9$ operações no carregamento).
   - `activate()` no JS faz varredura linear `O(E)` para cada nó da fronteira sem lista de adjacência.
   - Embutir o grafo inteiro em um único HTML gera arquivo de dezenas de MB e renderização Canvas 2D de 10k textos + 100k arestas por frame sem culling.
2. **SQLite sem índices vira gargalo de full table scan ([prototipo.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/prototipo.py), [aprendizado.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/aprendizado.py))**:
   - `edges` não tem índices em `(src, rel, valid_to)`, `(dst, rel, valid_to)` nem `confidence`. `activation()` dispara queries `N+1` com `WHERE (src=? OR dst=?)` — centenas de full scans por consulta.
3. **Explosão de hubs (super-nós) destrói precisão e latência**:
   - Sem penalização por grau (fan-out / hub damping) nem poda de fronteira (beam/top-K), a ativação atinge um nó central (`ThePrompt`, `Steven`, `WhatsApp`) no hop 1 e inunda milhares de nós no hop 2–3. Tudo passa a parecer associado a tudo.
4. **Extração $O(\text{linhas} \times N)$ trava ([extrator_revisavel.py L87-L91](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/extrator_revisavel.py#L87-L91))**:
   - Compilar e rodar `re.search` para cada alias de cada nó em cada linha de Markdown resulta em centenas de milhões de execuções de regex (ex.: 25k aliases × 10k linhas = $2{,}5 \times 10^8$ regexes).
5. **Fila de revisão humana colapsa antes do banco**:
   - Com 10k nós, coocorrência par-a-par + produto cartesiano de datas/preços/status gera dezenas/centenas de milhares de candidatos em `candidatos.json`, sem supressão de rejeitados nem agrupamento. Revisão humana se torna inviável.
6. **Ciclos e concorrência no SQLite**:
   - Em 10k nós, ciclos acidentais são certos e travam `transitive()`. Sem `WAL` e transações bem delimitadas, rodar extrator/aprendizado/revisão em paralelo causa `database is locked`.

---

### 4) 5 melhorias de maior valor (em ordem)

1. **Unificar o schema SQLite e criar uma única camada de domínio/repositório**
   - Definir um único schema com `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, índices em `(src, valid_to)`, `(dst, valid_to)` e `(rel, valid_to)`, `edge_id` estável, `recorded_at`, `superseded_by` (encerramento bitemporal em vez de `DELETE`), tabela `evidence` (1:N por aresta) e `review_decisions` (aprovado/rejeitado/adiado).
   - Centralizar em um módulo a política única de leitura (filtro temporal + limiar único de confiança, ex.: `0.8`) e de escrita (detecção e encerramento de contradições em relações funcionais).

2. **Corrigir o motor de ativação e inferência para operar com hubs e escala**
   - Trocar queries `N+1` por busca em lote (`IN (...)`) sobre índices, adicionar **hub damping** (penalização por grau de saída, ex.: $1/\log(1+\deg)$) e **poda de fronteira (top-K por hop)**.
   - Proteger `transitive()` contra ciclos (`depth <= max_depth` + controle de visitados) e aplicar filtros de validade temporal e confiança.
   - Suportar múltiplas sementes com match por fronteira de palavra / FTS5 do SQLite e resolução transitiva de `sameAs`.

3. **Tornar o aprendizado real, reversível e estável**
   - Referenciar `learning_state` por `edge_id` (sincronizado por FK), só reforçar arestas vigentes e acima do limiar de confiança, e garantir `last_used = MAX(last_used, event_date)`.
   - Calcular/aplicar o decaimento com piso de fato (sob demanda no momento da leitura a partir de `last_used` — evita jobs pesados e mantém determinismo), adicionar penalização por erro/retratação e nunca usar `INSERT OR REPLACE` que apague `status` de `rule_candidates`.
   - Substituir `RULE_TEXT` hardcoded por agregação estruturada de episódios (com janela temporal e fluxo real de promoção para nó `Rule`).

4. **Reescrever o extrator revisável para precisão, privacidade e anti-fadiga**
   - Substituir o loop de regex $O(\text{linhas} \times N)$ por autômato (Aho-Corasick) ou índice invertido de n-grams; exigir fronteira de palavra em `STATUS_WORDS` e filtrar aliases curtos/ambíguos.
   - Eliminar o produto cartesiano linha-inteira (associar data/preço/status apenas à entidade mais próxima ou via parsing estruturado/LLM revisável), completar a redação de PII (telefone, CPF/CNPJ, tokens), acumular todas as procedências por candidato e filtrar automaticamente candidatos já rejeitados em `review_decisions`.

5. **Consertar a avaliação e migrar a visualização para subgrafo sob demanda**
   - **Benchmark**: testar o motor SQLite real (não uma reimplementação paralela), remover o data leakage de `INTENT`/regras sob medida usando perguntas independentes (split treino/teste) e medir também taxa de falso positivo, drift temporal e ganho real do reforço hebbiano.
   - **Visualização ([gerar_cerebro.py](file:///home/hatch/workspace/memoria-neural-lab/revisao-gemini/gerar_cerebro.py))**: corrigir XSS (`escapeHtml` + escapar `</script>`), respeitar `valid_from`/`valid_to`, usar lista de adjacência e renderizar apenas o **ego-network (1–2 hops) sob demanda** a partir da busca, em vez de simular 10 mil nós em $O(N^2)$ no navegador.
