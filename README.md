# ThePrompt Neural Memory

Memória estruturada tipo neurônios para agentes de IA: um grafo SQLite em que
cada fato é um nó e cada relação é uma sinapse com **peso, confiança, validade
temporal e procedência**.

> O modelo é o processador descartável. A memória estruturada é o ativo que fica.

## Ideias centrais

- **Ativação por associação** — lembrar espalhando ativação pelas sinapses mais
  fortes, não só por palavra-chave.
- **Personalized PageRank** — segundo motor de ativação: passeio aleatório com
  reinício nas sementes até a distribuição estacionária, só sobre fatos
  afirmáveis (ideia inspirada no HippoRAG, MIT; reimplementação stdlib
  própria, ver `docs/pagerank-ativacao.md`).
- **Tempo bitemporal** — fato contraditório encerra o antigo (`valid_to`) em vez
  de apagá-lo; dá para perguntar o que era verdade numa data.
- **Defesas são o produto** — confiança mínima para afirmar, resolução de
  apelidos, filtro temporal e fila de revisão humana. Grafo sem defesa é frágil
  (medido: 20/20 em dados limpos, 7/20 em dados sujos, 17/20 com defesas).
- **Aprendizado governado** — reforço hebbiano pelo uso, decaimento com piso
  (fato nunca é apagado, identidade decai devagar) e consolidação de episódios
  repetidos em *candidatos* a regra, que só viram regra com aprovação humana.
- **Pensamentos que falam** — cada pensamento guarda a pergunta que faz ao vizinho; diálogo interno gera reflexão com procedência e hipótese candidata, e o prompt que acerta ganha efetividade.
- **Modelo plugável** — o modelo de IA já treinado é o córtex emprestado e trocável; o neurônio é o hipocampo governado que decide o que lembrar, confiar e falar. Saída do modelo é reflexão candidata, nunca fato (ver `docs/tese-modelo-plugavel.md`).
- **Chat em tabela** — colunas são mentes, linhas são rodadas: todos respondem ao mesmo tempo em paralelo, escapando da fila do chat linear; convergência entre mentes vira hipótese candidata (ver `docs/chat-tabela.md`).
- **Juiz não-votante** — sobre uma rodada da tabela, um juiz que não vota mede convergência e discordância lexical determinística (`1 − Jaccard médio par a par`) e produz síntese candidata aguardando aprovação humana; desenho inspirado em ReConcile/CVP (MIT), reimplementação stdlib própria (ver `docs/juiz-tabela.md`).
- **Extração revisável** — extrator propõe candidatos com confiança e
  procedência; nada entra no grafo sem decisão registrada.
- **Grounding por span exato** — cada candidato carrega arquivo, linha,
  offsets e hash do trecho que o sustenta (desenho inspirado no LangExtract
  do Google, Apache-2.0, reimplementado em stdlib); a fila principal só
  recebe candidato cujo span verifica contra a fonte, com PII redigida
  (ver `docs/grounding-extrator.md`).

## Estrutura

- `src/schema.py` — schema unificado: FK, WAL, índices, bitemporal, evidências, decisões de revisão e ativação com hub damping.
- `src/pagerank.py` — Personalized PageRank ponderado complementar ao `activate()`: sementes múltiplas normalizadas, peso efetivo do `learning_state`, só fatos afirmáveis, resultado determinístico.
- `src/prototipo.py` — prova v0 com dados sintéticos (ativação, tempo, inferência).
- `src/sono.py` — sono que sonha: replay de episódios, poda suave com piso e hipóteses candidatas por recombinação a dois saltos, aguardando aprovação humana.
- `src/preditiva.py` — memória preditiva: prevê desfecho, Brier score e confiança calibrada pelo acerto/erro real.
- `src/curiosidade.py` — curiosidade: lacunas viram fila de perguntas por impacto, aguardando aprovação humana.
- `src/pensamentos.py` — pensamentos que falam: prompt efetivo versionado por nó/classe, diálogo interno com reflexão registrada, hipótese candidata por convergência e efetividade calibrada pela decisão humana. Prompt da memória é dado, nunca comando.
- `src/modelo.py` — modelo plugável: contrato `ModelAdapter`, fallback determinístico `TemplateModel` e `FakeModel` de teste; contexto mínimo afirmável com tetos, saída do modelo como dado candidato com procedência. Sem rede nem chave nesta v0.
- `src/tabela.py` — chat em tabela: rodada paralela de mentes via `ModelAdapter`, célula candidata com procedência, convergência como hipótese aguardando aprovação, falha/timeout isolados por célula; juiz não-votante (`judge_round`) com score de discordância em tabela separada (`chat_judgements`).
- `src/aprendizado.py` — reforço, decaimento e consolidação sobre episódios.
- `src/extrator_revisavel.py` — candidatos a fato a partir de Markdown, com fila e grounding por span verificável.
- `src/gerar_cerebro.py` — visualização interativa do grafo (HTML/Canvas).
- `tests/` — testes controlado e sujo (ver ressalvas no ROADMAP: benchmark
  atual tem vazamento de gabarito conhecido, correção é item do roadmap).
- `docs/` — revisões externas registradas.

## Regras do repositório

- **Nenhum dado pessoal, de cliente ou segredo neste repo.** Só código, testes
  sintéticos e documentação. Bancos `.db`, candidatos e filas são ignorados.
- Contribuições de agentes de IA (Muse, GPT/Codex, Gemini) seguem `AGENTS.md`:
  branch por agente, PR com prova, revisão cruzada, humano aprova o merge.
- Licença: Apache-2.0 (mesma do theprompt-intent-assurance).

Projeto da ThePrompt Inc, em laboratório. Sem promessa de produção.
