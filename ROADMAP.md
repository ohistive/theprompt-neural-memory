# Roadmap

Origem: revisão externa do Gemini (via Antigravity) em 30/12/2026,
registrada em `docs/revisao-gemini-2026-12-30.md`. Bugs críticos daquela
revisão já foram corrigidos; abaixo fica o que falta, em ordem de valor.

## 1. Schema unificado e camada de domínio — entregue em `src/schema.py`
(FK/WAL/índices, `edge_id`, `recorded_at`, `superseded_by`, `evidence`,
`review_decisions`, contradição encerrada na escrita, ativação com hub
damping e poda top-K; migração dos módulos antigos para ele é o passo seguinte)
- Um schema SQLite só: `foreign_keys=ON`, `journal_mode=WAL`, índices
  `(src, valid_to)`, `(dst, valid_to)`, `(rel, valid_to)`.
- `edge_id` estável, `recorded_at`, `superseded_by` (bitemporal de verdade).
- Tabela `evidence` (1:N por aresta) e `review_decisions`
  (aprovado/rejeitado/adiado — memória de rejeição contra fadiga de revisão).
- Política única de leitura/escrita: filtro temporal + limiar de confiança
  único (0,8); escrita encerra contradição em relação funcional.

## 2. Ativação que escala e resiste a hubs
- Personalized PageRank ponderado entregue nesta branch
  (`muse/pagerank-ativacao`, `src/pagerank.py`): distribuição
  estacionária com reinício nas sementes como motor complementar ao
  `activate()`, só fatos afirmáveis, peso efetivo do `learning_state`
  (ver `docs/pagerank-ativacao.md`). Falta benchmark PPR × `activate()`
  e recorte do grafo para escala; o restante do item segue aberto.
- Busca em lote com índices (fim do N+1), hub damping `1/log(1+grau)`,
  poda de fronteira top-K por salto.
- Inferência transitiva com limite de profundidade, visitados, validade e
  confiança.
- Múltiplas sementes, match por fronteira de palavra/FTS5, `sameAs` transitivo.

## 3. Aprendizado estável
- `learning_state` por `edge_id` com FK; reforço só em fato vigente e
  confiável; sinal negativo quando associação leva a erro/retratação.
- Consolidação estruturada (sem texto hardcoded), com janela temporal e
  promoção real de candidato aprovado para nó `Rule` conectado.

## 4. Extrator preciso e anti-fadiga
- Grounding por span exato — entregue nesta branch (`muse/grounding-extrator`):
  candidato com arquivo/linha/offsets/hash do trecho, fila principal só com
  span verificável contra a fonte, PII redigida (ver
  `docs/grounding-extrator.md`). O restante do item segue aberto.
- Aho-Corasick ou índice invertido no lugar de regex por alias.
- Fim do produto cartesiano: data/preço/status ligados à entidade próxima.
- Redação completa de PII; procedências acumuladas; rejeitados suprimidos.

## 5. Avaliação honesta e visualização sob demanda
- Benchmark no motor SQLite real, perguntas independentes, split
  treino/teste, falso positivo e drift medidos.
- Cérebro renderiza ego-network (1–2 saltos) sob demanda, não o grafo todo.

## 6. Juiz não-votante e discordância na tabela — nesta branch, aguardando revisão/merge humano
- `judge_round` em `src/tabela.py`: juiz que não vota (tabela separada
  `chat_judgements`), score de discordância lexical determinístico
  (`1 − Jaccard médio par a par`, eco da pergunta excluído), síntese sempre
  candidata aguardando aprovação humana, idempotente, falha isolada.
  Desenho inspirado em ReConcile/CVP (MIT), sem código copiado; limites e
  fórmula em `docs/juiz-tabela.md`. Próximo passo possível: score semântico
  só com prova de que o lexical não basta — nunca como fato automático.
