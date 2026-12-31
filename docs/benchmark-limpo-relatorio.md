# Benchmark limpo — relatório honesto (30/12/2026)

240 perguntas, 191 fatos sintéticos, motor schema.py real contra TF-IDF
sobre as mesmas frases-fato. Sem dicionário de sinônimos escrito a partir
das perguntas; gabarito gerado separado; baseline com conjunção de termos,
filtro de data e abstenção (correções da revisão do Gemini, registrada em
docs/revisao-gemini-benchmark.md).

| motor | recall top1 | precisão | falso positivo | abstenções corretas |
|---|---|---|---|---|
| grafo | 173/173 (1,000) | 1,000 | 0/67 | 67 |
| texto TF-IDF | 164/173 (0,948) | 0,948 | 0/67 | 67 |

## O que prova
- Consulta estruturada (sujeito, relação, data) com validade temporal e
  abstenção não inventa resposta para relação ausente.
- A troca temporal de status é resolvida pela vigência, onde o texto
  empata entre fato antigo e novo.

## O que NÃO prova
- Não prova linguagem natural ponta a ponta: extração de triplas,
  paráfrase e apelido ficam fora — é onde o grafo costuma perder.
- Não prova multi-hop nem utilidade de peso/confiança (constantes aqui).
- Uma semente só; sem intervalo de confiança. Próximo: múltiplas sementes,
  perguntas em linguagem natural com extrator revisável e Recall@k.
