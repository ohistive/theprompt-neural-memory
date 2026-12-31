#!/usr/bin/env python3
"""
Teste sujo da Memória Neural v0 — ruído, erro de extração e gíria.

Base: os mesmos 50 fatos sintéticos do teste controlado, mais 30 fatos de
ruído (5 apelidos, 5 erros de extração com confiança baixa e peso alto,
10 de entidades parecidas, 10 duplicados). Total: 80 fatos.

Métodos:
 A texto TF-IDF sobre as frases (incluindo as erradas).
 B grafo ingênuo: ativação + dicionário de intenção, sem defesas.
 C grafo com defesas: filtra confiança < 0,6, resolve apelido para a
   entidade canônica, semente pelo nome mais longo, filtro temporal.
   O dicionário de intenção é o mesmo de B — gíria nova continua quebrando.
"""
import json
import math
import re
from collections import Counter, defaultdict

from teste_cego import COMPANIES, FACTS as CLEAN, INTENT, norm, tokens

# fato estendido: (src, rel, dst, frase, valid_from, valid_to, confiança, peso)
FACTS = [(s, r, d, sentence, vf, vt, 0.95, 0.9) for s, r, d, sentence, vf, vt in CLEAN]

ALIASES = ["VetAgenda", "AgendaBeta", "GamaOrça", "DeltaMatrícula", "ÉpsilonVisita"]
SIMILAR = [("AgendaVet Sul", "R$ 597"), ("AgendaOdonto Prime", "R$ 1.197"),
           ("OrçaGama Express", "R$ 497"), ("MatrículaDelta Kids", "R$ 397"),
           ("VisitaÉpsilon Luxo", "R$ 1.597")]

for (_, company, project, *_), alias, (similar, sim_price) in zip(COMPANIES, ALIASES, SIMILAR):
    FACTS.append((alias, "sameAs", project,
                  f"O {project} também é chamado de {alias}.", "2026-01-01", None, 0.95, 0.9))
    FACTS.append((company, "worksOn", similar,
                  f"A {company} desenvolve o projeto {similar}.", "2026-05-01", None, 0.95, 0.9))
    FACTS.append((similar, "pricedAs", sim_price,
                  f"O {similar} custa {sim_price} a partir de julho de 2026.",
                  "2026-07-01", None, 0.95, 0.9))

# Erros de extração: peso alto (parecem fortes), confiança baixa (fonte fraca)
ERRORS = [
    ("AgendaOdonto", "pricedAs", "R$ 497",
     "O AgendaOdonto custa R$ 497 hoje.", "2026-07-01", None, 0.45, 1.0),
    ("Theo", "assistantOf", "Rafael Prado",
     "O agente Theo assiste Rafael Prado.", "2026-01-01", None, 0.40, 1.0),
    ("Gama Oficina", "locatedIn", "São Paulo",
     "A Gama Oficina fica em São Paulo.", "2025-01-01", None, 0.50, 1.0),
    ("Falta sem aviso", "preventedBy", "Checklist fotográfico",
     "A falha Falta sem aviso é prevenida pela regra Checklist fotográfico.",
     "2026-03-01", None, 0.45, 1.0),
    ("VisitaÉpsilon", "dependsOn", "WhatsApp Vet",
     "O VisitaÉpsilon depende do canal WhatsApp Vet.", "2025-06-01", None, 0.40, 1.0),
]
FACTS += ERRORS

# Duplicados: os 10 primeiros fatos repetidos com outra redação
for s, r, d, sentence, vf, vt, conf, w in list(FACTS[:10]):
    FACTS.append((s, r, d, sentence.replace("fundou", "criou").replace("desenvolve", "toca"),
                  vf, vt, conf, w))
assert len(FACTS) == 80, len(FACTS)

QUESTIONS = [
    # apelido: pergunta usa o outro nome da entidade
    ("apelido", "Quanto custa hoje o VetAgenda?", "R$ 797"),
    ("apelido", "Quanto custa hoje o AgendaBeta?", "R$ 997"),
    ("apelido", "Quanto custa hoje o GamaOrça?", "R$ 597"),
    ("apelido", "Quanto custa hoje o DeltaMatrícula?", "R$ 497"),
    ("apelido", "Quanto custa hoje o ÉpsilonVisita?", "R$ 1.297"),
    # erro de extração: fato errado compete com o certo
    ("erro", "Quanto custa hoje o AgendaOdonto?", "R$ 997"),
    ("erro", "Quem assiste Rafael Prado?", "Bia"),
    ("erro", "Onde fica a Gama Oficina?", "Curitiba"),
    ("erro", "O que previne a Falta sem aviso?", "Confirmação em dois passos"),
    ("erro", "Do que o VisitaÉpsilon depende diretamente?", "Mapa Imóveis"),
    # entidade parecida: nome quase igual, resposta diferente
    ("parecida", "Quanto custa hoje o AgendaVet Sul?", "R$ 597"),
    ("parecida", "Quanto custa hoje o AgendaOdonto Prime?", "R$ 1.197"),
    ("parecida", "Quanto custa hoje o OrçaGama Express?", "R$ 497"),
    ("parecida", "Quanto custa hoje o MatrículaDelta Kids?", "R$ 397"),
    ("parecida", "Quanto custa hoje o VisitaÉpsilon Luxo?", "R$ 1.597"),
    # gíria fora do dicionário de intenção
    ("gíria", "Quem é o cabeça por trás da Alfa Vet?", "Marina Lopes"),
    ("gíria", "Quem segura as pontas para Diego Melo?", "Nina"),
    ("gíria", "Quanto sai a brincadeira do OrçaGama hoje?", "R$ 597"),
    ("gíria", "Onde a Gama Oficina bate ponto?", "Curitiba"),
    ("gíria", "O que barra a Visita sem chave de acontecer de novo?", "Conferência de chaves"),
]
assert len(QUESTIONS) == 20

TODAY = "2026-12-30"
NODES = sorted({f[0] for f in FACTS} | {f[2] for f in FACTS})

# ---------- A: texto TF-IDF ----------
DOCS = [tokens(f[3]) for f in FACTS]
DF = Counter(t for doc in DOCS for t in set(doc))
IDF = {t: math.log((len(DOCS) + 1) / (df + 1)) + 1 for t, df in DF.items()}


def text_rank(question):
    q = Counter(tokens(question))
    scores = []
    for i, doc in enumerate(DOCS):
        d = Counter(doc)
        score = sum(q[t] * d.get(t, 0) * IDF.get(t, 1.0) ** 2 for t in q)
        norm_doc = math.sqrt(sum((c * IDF.get(t, 1.0)) ** 2 for t, c in d.items())) or 1
        scores.append((score / norm_doc, i))
    return [i for _, i in sorted(scores, reverse=True)]


# ---------- B/C: grafo ----------
def graph_rank(question, defended):
    q_norm = norm(question)
    q_tokens = set(tokens(question))
    seeds = [n for n in NODES if norm(n) in q_norm]
    seeds.sort(key=len, reverse=True)
    seed = seeds[0] if seeds else None
    if seed is None:
        return []
    if defended:
        for s, r, d, *_ in FACTS:
            if r == "sameAs" and s == seed:
                seed = d
                break
    intent = {rel for rel, words in INTENT.items() if q_tokens & set(words)}
    indirect = "indiretamente" in q_norm

    def usable(f):
        if defended and f[6] < 0.6:
            return False
        return f[4] <= TODAY and (f[5] is None or f[5] >= TODAY)

    scores = defaultdict(float)
    frontier = {seed: 1.0}
    for depth in range(1, 4):
        nxt = defaultdict(float)
        for node, act in frontier.items():
            for f in FACTS:
                if not usable(f):
                    continue
                src, rel, dst = f[0], f[1], f[2]
                if src == node:
                    other, direction = dst, 1.0
                elif dst == node:
                    other, direction = src, 0.8
                else:
                    continue
                gain = act * f[7] * (0.65 ** (depth - 1)) * direction
                if rel in intent:
                    gain *= 2.2 if depth == 1 else 1.6
                if indirect and rel == "dependsOn" and depth == 2:
                    gain *= 2.5
                if gain > nxt[other]:
                    nxt[other] = gain
        for node, gain in nxt.items():
            scores[node] = max(scores[node], gain)
        frontier = dict(nxt)
    scores.pop(seed, None)
    return [n for n, _ in sorted(scores.items(), key=lambda kv: -kv[1])]


def main():
    rows = []
    tally = defaultdict(Counter)
    for category, question, expected in QUESTIONS:
        a = text_rank(question)
        a_top1 = expected in FACTS[a[0]][3]
        b = graph_rank(question, defended=False)
        c = graph_rank(question, defended=True)
        result = {
            "categoria": category, "pergunta": question, "esperado": expected,
            "texto_top1": a_top1, "texto_primeiro": FACTS[a[0]][3],
            "ingenuo_top1": bool(b) and b[0] == expected, "ingenuo_top3": b[:3],
            "defesas_top1": bool(c) and c[0] == expected, "defesas_top3": c[:3],
        }
        rows.append(result)
        for method in ("texto", "ingenuo", "defesas"):
            tally[category][method] += result[f"{method}_top1"]
            tally["TOTAL"][method] += result[f"{method}_top1"]

    print(f"{'categoria':<12}{'texto':<8}{'grafo ingênuo':<16}{'grafo com defesas'}")
    for category in ["apelido", "erro", "parecida", "gíria", "TOTAL"]:
        t = tally[category]
        n = 20 if category == "TOTAL" else 5
        print(f"{category:<12}{t['texto']}/{n:<6}{t['ingenuo']}/{n:<14}{t['defesas']}/{n}")
    print("\nFalhas do grafo com defesas:")
    for r in rows:
        if not r["defesas_top1"]:
            print(f"- [{r['categoria']}] {r['pergunta']} (esperado: {r['esperado']}; "
                  f"trouxe: {r['defesas_top3']})")
    print("\nFalhas do texto:")
    for r in rows:
        if not r["texto_top1"]:
            print(f"- [{r['categoria']}] {r['pergunta']} (esperado: {r['esperado']}; "
                  f"trouxe: {r['texto_primeiro']})")

    with open("teste_sujo_resultado.json", "w", encoding="utf-8") as fh:
        json.dump({"placar": {k: dict(v) for k, v in tally.items()}, "perguntas": rows},
                  fh, ensure_ascii=False, indent=2)
    print("\nResultado salvo em teste_sujo_resultado.json")


if __name__ == "__main__":
    main()
