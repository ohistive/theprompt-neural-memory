# Grounding por span exato no extrator

Crédito: desenho inspirado no **LangExtract** (Google, Apache-2.0) — cada
extração ancorada no trecho exato da fonte que a sustenta. É absorção de
desenho, não de código: reimplementação stdlib própria em
`src/extrator_revisavel.py`, nenhum código copiado, nenhuma dependência.

## Formato

Cada candidato carrega `grounding`:

- `arquivo` (nome) e `linha` (1-based);
- `inicio`/`fim`: offsets em caracteres Unicode **dentro da linha crua**
  da fonte (sem newline, `fim` exclusivo, slicing Python);
- `trecho_redigido`: o trecho do span após `redact()` (PII nunca vai à fila);
- `hash_trecho`: sha256 do trecho original truncado a 16 hex.

O span cobre as menções que sustentam o candidato: as duas entidades na
coocorrência; entidade e valor (data/preço/status) nos demais. Casamento de
entidade/status roda no texto normalizado (sem acento/caixa) com mapa de
índices de volta à linha original, então o offset aponta o texto real,
acentos incluídos. Dedupe mantém o grounding da primeira ocorrência.

## Verificação e fila

`verify_grounding(candidato, fonte)` (fonte = texto ou linhas) confere
bounds, hash do trecho nos offsets e que `trecho_redigido` é exatamente
`redact()` daquele trecho — a verificação roda sobre a fonte original, a
fila só guarda a versão redigida + offsets + hash.
`partition_grounded()` separa a fila: `candidatos.json` só recebe candidato
verificável; o resto vai para `candidatos_sem_grounding.json` com
`motivo_sem_grounding`, nunca descartado em silêncio.

## Limites honestos

- Span prova **origem**, não verdade: o trecho existe na fonte; se o fato
  extraído dele está certo continua sendo decisão da revisão humana.
- Hash truncado (64 bits) detecta adulteração/drift do trecho; não é prova
  criptográfica forte nem substitui reler a fonte.
- Arquivo é identificado pelo nome (como já era a `procedencia`); fontes
  homônimas em pastas diferentes colidiriam.
- Grounding é da primeira ocorrência; ocorrências seguintes só contam.
- Confiança de extração continua < 0,8: grounding não promove candidato a
  fato afirmável sem revisão.
