# Revisão cruzada — grounding do extrator

Autor: Gemini via Antigravity (`agy --sandbox --mode plan --effort medium`),
31/12/2026. Pacote isolado só com `src/extrator_revisavel.py`,
`tests/test_grounding.py` e `tests/test_extrator_rejeicao.py`, sem dados
pessoais, somente leitura. Primeira tentativa falhou (permissão de comando
negada no modo headless); a segunda, pedindo só leitura de arquivo, rodou.

## Achados e disposição

1. **[CRÍTICA] Offsets na linha crua, `make_grounding` fatiando a linha
   stripada.** Linha indentada (subitem Markdown) gerava hash de recorte
   deslocado e candidato válido caía fora da fila; span encostando no fim
   derrubava a extração com `ValueError`. Reproduzido antes de corrigir.
   **Corrigido**: `add()` recebe a linha crua; teste de regressão com linha
   indentada.
2. **[ALTA] PII vazando em `trecho_redigido`**: e-mail cortado na borda do
   span (entidade casando dentro do domínio) e domínio com hífen após o
   primeiro ponto vazavam parte do e-mail. **Corrigido**: regex de e-mail
   aceita hífen nos segmentos do domínio e há fallback para e-mail truncado
   com `@`; testes cobrindo os dois cenários.
3. **[MÉDIA] `verify_grounding` aceitava hash truncado a 8 hex** (32 bits)
   embora `make_grounding` gere 16. **Corrigido**: exige exatamente
   `HASH_TRECHO_LEN`; teste de regressão.
4. **[MÉDIA] Dedupe de coocorrência assimétrico vs `candidate_key`**:
   apelido invertendo a ordem de descoberta gerava dois candidatos com o
   mesmo `candidate_key`. **Corrigido**: ordem canônica em `add()` para
   `mentionedWith`; teste de regressão.
5. **[BAIXA] `partition_grounded` lançava `TypeError`** com `arquivo` não
   hashável ou candidato `None`. **Corrigido** com guardas de tipo; teste.
6. **[BAIXA] Colisão por `source.name` em `main()`** se houver homônimo em
   `memory/topics/`. **Aceito por ora**: já era o formato de `procedencia`;
   mudar para caminho relativo alteraria a interface da fila. Limite
   registrado em `docs/grounding-extrator.md`.

Verificado sem problema pelo revisor: mapa NFKD de offsets (expansão e
combinantes) e `filter_rejected`/`candidate_key` sem regressão.

Suíte após correções: 75 testes verdes (63 antes da branch, 7 de grounding,
5 de regressão desta revisão).
