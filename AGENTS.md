# AGENTS.md — como agentes de IA contribuem aqui

Este repositório é desenvolvido por Steven Robert (humano, decisão final) com
agentes de IA: Muse, GPT/Codex e Gemini. As regras valem para todos.

## Fluxo

1. Branch por agente e tarefa: `muse/<tarefa>`, `codex/<tarefa>`, `gemini/<tarefa>`.
2. PR pequeno, com prova: teste rodado e saída colada, nunca só "confiei".
3. Revisão cruzada: quem produz não aprova. Outro agente revisa o PR.
4. Merge só com aprovação do humano.
5. Revisão externa registrada em `docs/` com data e autor (modelo + rota).

## Travas inegociáveis

- Nada de dado pessoal, de cliente, segredo, token ou cookie no repo, em PR,
  issue ou commit. Exemplo sempre sintético e rotulado.
- Fato com confiança < 0,8 não é afirmado; vai para fila de revisão.
- Regra aprendida por consolidação só vira regra com aprovação humana.
- Nada é apagado da memória: fato encerrado ganha `valid_to`, não `DELETE`.
- Simulação sempre rotulada SIMULAÇÃO. Número sem prova não entra em doc.
- Custo novo zero: nada de API paga, serviço ou dependência nova sem aprovação.

## Qualidade

- Reference-first em peça visual; prova antes de anunciar como pronto.
- Benchmark honesto: sem vazamento de gabarito, split treino/teste, medir
  falso positivo e drift, não só acerto.
- Código stdlib primeiro; dependência nova exige justificativa no PR.
