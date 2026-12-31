# Revisão cruzada do juiz não-votante — Gemini via Antigravity, 31/12/2026

As duas primeiras tentativas falharam (permissão headless auto-negada; sem
`--dangerously-skip-permissions`, fora do autorizado). A **terceira
tentativa entregou a revisão completa** (somente leitura, pacote isolado só
com `tabela.py` e `test_juiz_tabela.py`, sem dados pessoais). Achados e
correções abaixo; suíte final: **88 testes sintéticos verdes**.

## Alta — corrigidos

1. **Dependência implícita de `db.row_factory = sqlite3.Row`** — `dict(r)`
   quebrava com conexão padrão. Correção: helper `_rows()` monta dict a
   partir de `cursor.description`; testes de regressão rodam sem
   `row_factory`.
2. **`ensure()` com `executescript` em leitura** — COMMIT implícito
   destruía transação do chamador e falhava em `mode=ro`. Correção:
   `ensure` executa DDL statement a statement (sem commit implícito) e só
   em escrita; `round_metrics`/`render` usam `_require_schema` (leitura
   pura, erro claro sem schema). Teste prova que leitura não commita.
3. **Sem teto de juízes por rodada** — chamadas ilimitadas a modelo.
   Correção: `MAX_JUDGES = 3` juízes distintos por rodada, teto duro.
4. **Colisão de identidade juiz × mente entre rodadas** — mesmo nome podia
   ser coluna votante e juiz não-votante. Correção: colisão checada contra
   a tabela inteira nos dois sentidos (`judge_round` e `run_round`).
5. **`disagreement = 0.0` enganoso** com 1 célula válida ou termos vazios
   (fingia consenso) e falhas escondidas. Correção: discordância é `None`
   ("não comparável") sem pelo menos 2 conjuntos de termos não-vazios;
   `failed_minds` entra nas métricas, no prompt do juiz e em
   `chat_judgements.failed_minds`. Teste de rodada parcialmente falhada.

## Média — corrigidos

6. **Quebra de cerca em `_prompt`** (rodada 2+) e pergunta fora da cerca.
   Correção: `_fence` + `_flat` (uma linha) na pergunta e nas células,
   no prompt e no `context` estruturado (juiz e rodada seguinte).
7. **Juiz via 250 chars, métricas mediam 1000** (+ fórmula morta do
   `per_cell`). Correção: juiz vê a célula inteira (`MAX_CELL_CHARS`),
   igual às métricas, no prompt e no `context`.
8. **`_terms` quebrava em NFD e aceitava `÷`**. Correção: normalização
   NFKD antes do regex `[a-z]{4,}`; teste com "decisão" em NFD.
9. **`adapter.name` fora do isolamento de erro** — property que levanta
   derrubava a rodada. Correção: `_adapter_name()` com try/except e
   checagem de tipo.
10. **Spoofing de mente dentro da cerca / `context` sem cerca** — fechado
    pelo item 6 (`_flat` impede forjar fala com quebra de linha).
11. **Sem fluxo de aprovação humana em `chat_judgements`** — correção:
    status `aprovada`/`rejeitada` + `decide_judgement()` auditável
    (`decided_by`, `decided_at`), uma única vez, só a partir de candidata.
    Aprovar a síntese não a transforma em fato.

## Baixa — corrigidos (triviais)

12. `render()` agora achata `\r`/`\n` além de `|` e mostra status e
    discordância "não comparável".
13. `chat_convergences.round` ganhou `CHECK (round >= 1)`;
    `PRAGMA foreign_keys = ON` no `ensure`.
14. Idempotência com adapter diferente agora levanta `ValueError` (como
    `run_round`), em vez de devolver silenciosamente o registro antigo.

## Limites que continuam

- Discordância é lexical, não semântica (sinônimo conta como discordância).
- Migração de bancos antigos: colunas novas entram via `ensure`;
  constraints novas (`CHECK` de status/round, `disagreement` nullable)
  valem para bancos criados a partir desta versão.
