# Juiz não-votante + score de discordância — chat em tabela

**Crédito do desenho:** inspirado em **ReConcile / CVP** (licença MIT) —
absorvido só o *desenho* (um juiz que lê as respostas, mede concordância/
discordância e sintetiza sem votar). **Nenhum código foi copiado**: é
reimplementação própria em stdlib Python sobre `src/tabela.py`.

## Desenho

- `judge_round(db, table_id, round_no, judge_adapter, judge_name="juiz")`
  lê as células candidatas válidas da rodada (`status != 'erro'`), mede e
  pede a um `ModelAdapter` uma síntese da convergência/discordância.
- **O juiz não vota.** O julgamento mora em tabela separada
  (`chat_judgements`), fora de `chat_cells`: não entra em convergência, não
  vira coluna em `render()`, não aparece como linha anterior da rodada
  seguinte e não altera `UNIQUE(table_id, round, mind)` nem a idempotência
  de `run_round`. `judge_name` que colide com mente da rodada é recusado.
- A síntese nasce **sempre candidata aguardando aprovação humana**, com
  procedência (modelo, score, convergências, mentes julgadas), sanitizada e
  limitada via `sanitize_output`. Nunca vira fato/hipótese aprovada sozinha;
  convergências continuam com confiança < 0,8 aguardando aprovação.
- Pergunta e células vão ao juiz **cercadas como dados** (`SYSTEM_FRAME` +
  marcadores `<<<DADOS>>>`/`<<<FIM_DOS_DADOS>>>`, com marcadores forjados
  dentro de célula neutralizados) e com tetos de caracteres.
- **Idempotente** por (tabela, rodada, `judge_name`): julgar de novo devolve
  o registro sem rechamar o modelo nem duplicar — inclusive julgamento que
  foi erro (nada é apagado; novo julgamento pede `judge_name` novo).
  Falha/timeout/vazio do juiz vira registro de erro isolado.
- Entradas validadas: tabela/rodada inexistente, rodada sem célula válida,
  nome de juiz inválido/colidindo, timeout inválido, adapter sem `reflect`.

## Score de discordância (determinístico, stdlib)

`round_metrics(db, table_id, round_no)` mede sem chamar modelo; a
convergência medida usa a mesma fonte de `chat_convergences` (termo em 2+
mentes, eco da pergunta excluído, mesmo ranking e teto), então bate com a
tabela gravada.

```
discordância = 1 − média par a par do Jaccard |A∩B|/|A∪B|
```

sobre os conjuntos de termos de cada célula válida (`_terms`/`_normalize`/
`STOPWORDS`, menos o eco da pergunta). Casos de borda: 0 células válidas →
erro de validação (indefinido); 1 célula → 0,0 (sem par para discordar,
não é consenso provado); células idênticas → 0,0; disjuntas → 1,0; dois
conjuntos vazios → Jaccard definido como 1; um vazio e outro não → 0.

## Limites

- Score **lexical, não semântico**: sinônimos contam como discordância e
  negação ("é X" × "não é X") pode contar como convergência. É sinal para
  revisão humana, nunca prova — e a síntese do juiz é candidata, não fato.
- Idempotência garantida para chamadas sequenciais (como `run_round`);
  chamadas simultâneas com o mesmo `judge_name` podem ambas chamar o
  modelo, mas só uma grava e ambas devolvem o mesmo registro.
- Exemplo e testes 100% sintéticos (`tests/test_juiz_tabela.py`).
