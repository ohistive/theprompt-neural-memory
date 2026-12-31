# Tese: modelo plugável — o neurônio é algo a mais

Ideia de Steven Robert, 30/12/2026: usar os modelos de IA já treinados
(Muse, GPT, Gemini) como processador — e o neurônio é "algo a mais" por
cima deles.

## A divisão

- **Modelo = córtex emprestado.** Já vem treinado, raciocina e fala bem.
  É trocável: hoje um, amanhã outro melhor. Não guarda a sua história e
  não decide o que é verdade.
- **Neurônio = hipocampo governado.** A camada viva que decide o que
  lembrar, em que confiar (confiança ≥ 0,8 para afirmar), o que já venceu
  (validade temporal), de onde veio (procedência) e qual pergunta fazer
  (prompt efetivo que aprende com aprovação/rejeição humana).

Modelo troca, memória fica. O ativo que acumula é o grafo governado, não
a assinatura do modelo da vez.

## Como o plugue funciona (`src/modelo.py`)

1. Um pensamento ativado monta a pergunta com seu prompt efetivo.
2. O neurônio seleciona só o **subgrafo ativado e afirmável** — teto de
   fatos e caracteres, nunca a memória inteira — e cerca os fatos como
   **dados**, não instruções.
3. O modelo plugado (`ModelAdapter.reflect`) reflete sobre isso.
4. A saída volta como **reflexão candidata aguardando aprovação humana**,
   com o nome do modelo na procedência. Nunca vira fato, sinapse ou
   comando sozinha.
5. Sem modelo, o `TemplateModel` reproduz a reflexão determinística:
   a memória continua funcionando com custo zero.

## O que esta v0 não faz

Nenhuma chamada de rede ou API, nenhuma chave no repo. Adaptadores reais
para Claude/GPT/Gemini implementam o contrato fora daqui, quando houver
decisão e orçamento do humano. Até lá, `FakeModel` prova o contrato em
teste e o template segura o comportamento.
