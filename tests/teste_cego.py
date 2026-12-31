#!/usr/bin/env python3
"""
Teste controlado da Memória Neural v0 — 50 fatos sintéticos, 20 perguntas.

Método A (linha de base): busca textual TF-IDF sobre uma frase por fato,
como uma memória em texto pesquisável. Pontua se a resposta está no fato
mais bem ranqueado (top1) ou entre os 3 primeiros (top3).

Método B (grafo): mesmos fatos como nós/sinapses. Semente detectada só por
nome citado na pergunta; intenção da relação por dicionário de sinônimos da
ontologia; ativação propagada com filtro temporal; dependência indireta por
transitividade rotulada.

Limite declarado: perguntas e dados foram escritos pelo mesmo autor dos
métodos — é teste controlado sintético, não prova cega externa.
"""
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict

# founder, company, project, channel, requirement, price_old, price_new,
# failure, rule, agent, city
COMPANIES = [
    ("Marina Lopes", "Alfa Vet", "AgendaVet", "WhatsApp Vet", "Número verificado Vet",
     "R$ 497", "R$ 797", "Lembrete duplicado", "Confirmação única", "Lume", "Recife"),
    ("Rafael Prado", "Beta Odonto", "AgendaOdonto", "SMS Odonto", "Cadastro de pacientes",
     "R$ 697", "R$ 997", "Falta sem aviso", "Confirmação em dois passos", "Bia", "Fortaleza"),
    ("Carla Nunes", "Gama Oficina", "OrçaGama", "Pix Oficina", "Conta PJ verificada",
     "R$ 397", "R$ 597", "Orçamento sem foto", "Checklist fotográfico", "Theo", "Curitiba"),
    ("Diego Melo", "Delta Escola", "MatrículaDelta", "E-mail Escola", "Domínio autenticado",
     "R$ 297", "R$ 497", "Vaga prometida sem turma", "Trava de vagas", "Nina", "Goiânia"),
    ("Paula Reis", "Épsilon Imóveis", "VisitaÉpsilon", "Mapa Imóveis", "Endereço validado",
     "R$ 897", "R$ 1.297", "Visita sem chave", "Conferência de chaves", "Otto", "Florianópolis"),
]

# Fato: (src, rel, dst, frase, valid_from, valid_to)
FACTS = []
for founder, company, project, channel, req, p_old, p_new, failure, rule, agent, city in COMPANIES:
    FACTS += [
        (founder, "founded", company, f"{founder} fundou a {company}.", "2025-01-01", None),
        (company, "worksOn", project, f"A {company} desenvolve o projeto {project}.", "2025-06-01", None),
        (project, "dependsOn", channel, f"O {project} depende do canal {channel}.", "2025-06-01", None),
        (channel, "dependsOn", req, f"O canal {channel} depende de {req}.", "2025-06-01", None),
        (project, "pricedAs", p_old,
         f"O {project} custava {p_old} de janeiro a junho de 2026.", "2026-01-01", "2026-06-30"),
        (project, "pricedAs", p_new,
         f"O {project} custa {p_new} a partir de julho de 2026.", "2026-07-01", None),
        (failure, "preventedBy", rule, f"A falha {failure} é prevenida pela regra {rule}.", "2026-03-01", None),
        (failure, "occurredIn", project, f"A falha {failure} ocorreu no {project}.", "2026-02-01", None),
        (agent, "assistantOf", founder, f"O agente {agent} assiste {founder}.", "2026-01-01", None),
        (company, "locatedIn", city, f"A {company} fica em {city}.", "2025-01-01", None),
    ]
assert len(FACTS) == 50

QUESTIONS = [
    # paráfrase: a pergunta evita as palavras da frase do fato
    ("paráfrase", "Quem comanda a Alfa Vet desde a criação?", "Marina Lopes"),
    ("paráfrase", "O que evita que a Falta sem aviso se repita?", "Confirmação em dois passos"),
    ("paráfrase", "Quem dá uma mão para Carla Nunes no dia a dia?", "Theo"),
    ("paráfrase", "Onde a Delta Escola está sediada?", "Goiânia"),
    ("paráfrase", "Qual iniciativa a Épsilon Imóveis está tocando agora?", "VisitaÉpsilon"),
    # relação indireta: resposta a dois saltos
    ("relação", "Do que o AgendaVet depende indiretamente para funcionar?", "Número verificado Vet"),
    ("relação", "Do que o AgendaOdonto depende indiretamente para funcionar?", "Cadastro de pacientes"),
    ("relação", "Do que o OrçaGama depende indiretamente para funcionar?", "Conta PJ verificada"),
    ("relação", "Do que o MatrículaDelta depende indiretamente para funcionar?", "Domínio autenticado"),
    ("relação", "Do que o VisitaÉpsilon depende indiretamente para funcionar?", "Endereço validado"),
    # tempo: verdade numa data passada
    ("tempo", "Quanto custava o AgendaVet em março de 2026?", "R$ 497"),
    ("tempo", "Quanto custava o AgendaOdonto em março de 2026?", "R$ 697"),
    ("tempo", "Quanto custava o OrçaGama em março de 2026?", "R$ 397"),
    ("tempo", "Quanto custava o MatrículaDelta em março de 2026?", "R$ 297"),
    ("tempo", "Quanto custava o VisitaÉpsilon em março de 2026?", "R$ 897"),
    # contradição: verdade vigente hoje, com fato antigo competindo
    ("contradição", "Quanto custa hoje o AgendaVet?", "R$ 797"),
    ("contradição", "Quanto custa hoje o AgendaOdonto?", "R$ 997"),
    ("contradição", "Quanto custa hoje o OrçaGama?", "R$ 597"),
    ("contradição", "Quanto custa hoje o MatrículaDelta?", "R$ 497"),
    ("contradição", "Quanto custa hoje o VisitaÉpsilon?", "R$ 1.297"),
]
assert len(QUESTIONS) == 20

STOP = set("o a os as de do da dos das em no na nos nas um uma uns umas que quem qual onde "
           "para por pelo pela com sem se é foi está estão hoje agora desde".split())


def norm(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def tokens(text):
    return [t for t in re.findall(r"[a-z0-9$]+", norm(text)) if t not in STOP and len(t) > 1]


# ---------- Método A: TF-IDF sobre frases ----------
DOCS = [tokens(f[3]) for f in FACTS]
DF = Counter(t for doc in DOCS for t in set(doc))
IDF = {t: math.log((len(DOCS) + 1) / (df + 1)) + 1 for t, df in DF.items()}


def tfidf_rank(question):
    q = Counter(tokens(question))
    scores = []
    for i, doc in enumerate(DOCS):
        d = Counter(doc)
        score = sum(q[t] * d.get(t, 0) * IDF.get(t, 1.0) ** 2 for t in q)
        norm_doc = math.sqrt(sum((c * IDF.get(t, 1.0)) ** 2 for t, c in d.items())) or 1
        scores.append((score / norm_doc, i))
    return [i for _, i in sorted(scores, reverse=True)]


# ---------- Método B: grafo com ativação ----------
NODES = sorted({f[0] for f in FACTS} | {f[2] for f in FACTS})
INTENT = {
    "founded": ["comanda", "criacao", "fundou", "criou", "dono"],
    "worksOn": ["tocando", "iniciativa", "desenvolve", "projeto"],
    "dependsOn": ["depende", "precisa", "indiretamente", "funcionar"],
    "pricedAs": ["custa", "custava", "preco", "quanto"],
    "preventedBy": ["evita", "impede", "previne", "repita"],
    "assistantOf": ["mao", "ajuda", "assiste", "auxilia"],
    "locatedIn": ["sediada", "fica", "onde", "cidade"],
}
MONTHS = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6,
          "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
TODAY = "2026-12-30"


def question_date(question):
    q = norm(question)
    m = re.search(r"(janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|"
                  r"outubro|novembro|dezembro) de (\d{4})", q)
    if m:
        return f"{m.group(2)}-{MONTHS[m.group(1)]:02d}-15"
    return TODAY


def graph_rank(question):
    q_norm = norm(question)
    q_tokens = set(tokens(question))
    at = question_date(question)
    seeds = [n for n in NODES if norm(n) in q_norm]
    # semente mais específica primeiro (nome mais longo)
    seeds.sort(key=len, reverse=True)
    seeds = seeds[:1]
    intent = {rel for rel, words in INTENT.items() if q_tokens & set(words)}
    indirect = "indiretamente" in q_norm

    def valid(f):
        return f[4] <= at and (f[5] is None or f[5] >= at)

    scores = defaultdict(float)
    frontier = {s: 1.0 for s in seeds}
    visited_depth = {s: 0 for s in seeds}
    for depth in range(1, 4):
        nxt = defaultdict(float)
        for node, act in frontier.items():
            for src, rel, dst, _sentence, vf, vt in FACTS:
                if not valid((src, rel, dst, _sentence, vf, vt)):
                    continue
                if src == node:
                    other, direction = dst, 1.0
                elif dst == node:
                    other, direction = src, 0.8
                else:
                    continue
                gain = act * 0.9 * (0.65 ** (depth - 1)) * direction
                if rel in intent:
                    gain *= 2.2 if depth == 1 else 1.6
                if indirect and rel == "dependsOn" and depth == 2:
                    gain *= 2.5
                if gain > nxt[other]:
                    nxt[other] = gain
        for node, gain in nxt.items():
            if node not in visited_depth:
                visited_depth[node] = depth
            scores[node] = max(scores[node], gain)
        frontier = dict(nxt)
    for s in seeds:
        scores.pop(s, None)
    return [n for n, _ in sorted(scores.items(), key=lambda kv: -kv[1])]


def main():
    rows = []
    tally = defaultdict(lambda: Counter())
    for category, question, expected in QUESTIONS:
        a_rank = tfidf_rank(question)
        a_top1 = expected in FACTS[a_rank[0]][3]
        a_top3 = any(expected in FACTS[i][3] for i in a_rank[:3])
        b_rank = graph_rank(question)
        b_top1 = bool(b_rank) and b_rank[0] == expected
        b_top3 = expected in b_rank[:3]
        for method, top1, top3 in (("texto", a_top1, a_top3), ("grafo", b_top1, b_top3)):
            tally[category][f"{method}_top1"] += top1
            tally[category][f"{method}_top3"] += top3
            tally["TOTAL"][f"{method}_top1"] += top1
            tally["TOTAL"][f"{method}_top3"] += top3
        rows.append({
            "categoria": category, "pergunta": question, "esperado": expected,
            "texto_top1": a_top1, "texto_top3": a_top3,
            "texto_primeiro_fato": FACTS[a_rank[0]][3],
            "grafo_top1": b_top1, "grafo_top3": b_top3,
            "grafo_top3_nos": b_rank[:3],
        })

    print(f"{'categoria':<14}{'texto top1':<12}{'texto top3':<12}{'grafo top1':<12}{'grafo top3'}")
    for category in ["paráfrase", "relação", "tempo", "contradição", "TOTAL"]:
        t = tally[category]
        n = 20 if category == "TOTAL" else 5
        print(f"{category:<14}{t['texto_top1']}/{n:<10}{t['texto_top3']}/{n:<10}"
              f"{t['grafo_top1']}/{n:<10}{t['grafo_top3']}/{n}")
    print("\nFalhas de top1:")
    for r in rows:
        if not r["texto_top1"] or not r["grafo_top1"]:
            print(f"- [{r['categoria']}] {r['pergunta']} (esperado: {r['esperado']})")
            if not r["texto_top1"]:
                print(f"    texto trouxe: {r['texto_primeiro_fato']}")
            if not r["grafo_top1"]:
                print(f"    grafo trouxe: {r['grafo_top3_nos']}")

    with open("teste_cego_resultado.json", "w", encoding="utf-8") as fh:
        json.dump({"placar": {k: dict(v) for k, v in tally.items()}, "perguntas": rows},
                  fh, ensure_ascii=False, indent=2)
    print("\nResultado salvo em teste_cego_resultado.json")


if __name__ == "__main__":
    main()
