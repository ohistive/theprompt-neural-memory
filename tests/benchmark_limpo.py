"""Benchmark limpo no motor schema.py real — sem vazamento de gabarito.

Anti-vazamento por construção:
- fatos gerados por semente A; perguntas por semente B, código separado;
- o motor recebe só (sujeito, relação, data) ou texto da pergunta;
  nunca a resposta nem sinônimos escritos a partir das perguntas;
- perguntas de relação ausente medem falso positivo/abstenção;
- baseline textual TF-IDF sobre as mesmas frases-fato.

Rodar: python3 tests/benchmark_limpo.py  (imprime JSON)
Dados 100% sintéticos.
"""
import json
import math
import random
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import schema  # noqa: E402

RELS = ["dependsOn", "worksOn", "locatedIn", "statusOf"]
N_ENT = 60


def gerar_fatos(seed=42):
    rng = random.Random(seed)
    fatos = []
    for i in range(N_ENT):
        for rel in RELS:
            if rng.random() < 0.75:  # 25% ausente: mede abstenção
                fatos.append((f"ent{i}", rel, f"alvo{rng.randrange(40)}",
                              "2026-01-01", None))
    # mudanças temporais: status troca em fevereiro
    for i in range(0, N_ENT, 3):
        fatos.append((f"ent{i}", "statusOf", "status_novo",
                      "2026-02-01", None))
    return fatos


def gerar_perguntas(fatos, seed=999):
    """Semente e código separados dos fatos; gabarito só aqui."""
    rng = random.Random(seed)
    verdade = {}
    for src, rel, dst, vf, vt in fatos:
        if vf <= "2026-01-15":
            verdade[(src, rel, "2026-01-15")] = dst
        if vf <= "2026-02-15":
            verdade[(src, rel, "2026-02-15")] = dst
    perguntas = []
    for i in range(N_ENT):
        for rel in RELS:
            data = rng.choice(["2026-01-15", "2026-02-15"])
            perguntas.append({"src": f"ent{i}", "rel": rel, "data": data,
                              "esperado": verdade.get((f"ent{i}", rel, data))})
    rng.shuffle(perguntas)
    return perguntas


def motor_grafo(db, p):
    cands = [e for e in schema.asserted_edges(db, p["data"])
             if e["src"] == p["src"] and e["rel"] == p["rel"]]
    if not cands:
        return None  # abstenção honesta
    return max(cands, key=lambda e: e["weight"] * e["confidence"])["dst"]


def motor_texto(frases, p):
    """TF-IDF simples sobre frases-fato; pergunta = sujeito + relação."""
    docs = [Counter(re.findall(r"\w+", f.lower())) for f in frases]
    df = Counter()
    for d in docs:
        df.update(d.keys())
    q = Counter([p["src"], p["rel"].lower()])
    best, best_score = None, 0.0
    for frase, d in zip(frases, docs):
        if not all(d.get(t, 0) for t in q):
            continue  # conjunção + abstenção: sem os dois termos, silêncio
        m_data = re.search(r"desde (\S+)", frase)
        if m_data and m_data.group(1) > p["data"]:
            continue  # baseline também respeita o tempo
        score = sum(q[t] * d.get(t, 0) * math.log(1 + len(docs) / (1 + df[t]))
                    for t in q)
        if score > best_score:
            best, best_score = frase, score
    if best is None:
        return None
    m = re.search(r"-> (\S+)", best)
    return m.group(1) if m else None


def rodar():
    fatos = gerar_fatos()
    perguntas = gerar_perguntas(fatos)
    db = schema.connect()
    nodes = {f[0] for f in fatos} | {f[2] for f in fatos}
    for n in nodes:
        schema.add_node(db, n, n, "Concept")
    frases = []
    for src, rel, dst, vf, vt in fatos:
        schema.add_edge(db, src, dst, rel, 0.9, 0.95, vf)
        frases.append(f"{src} {rel} -> {dst} desde {vf}")
    resultado = {}
    for nome, motor in [("grafo", lambda p: motor_grafo(db, p)),
                        ("texto_tfidf", lambda p: motor_texto(frases, p))]:
        acertos = fp = abst = total_resp = 0
        for p in perguntas:
            resp = motor(p)
            if p["esperado"] is None:
                if resp is not None:
                    fp += 1
                else:
                    abst += 1
            elif resp == p["esperado"]:
                acertos += 1
            if resp is not None:
                total_resp += 1
        com_resposta = sum(1 for p in perguntas if p["esperado"])
        sem_resposta = len(perguntas) - com_resposta
        resultado[nome] = {
            "acertos": acertos, "perguntas_com_resposta": com_resposta,
            "recall_top1": round(acertos / max(com_resposta, 1), 4),
            "precisao_respostas": round(acertos / max(total_resp, 1), 4),
            "falso_positivo": fp, "perguntas_sem_resposta": sem_resposta,
            "taxa_fp": round(fp / max(sem_resposta, 1), 4),
            "abstencoes_corretas": abst}
    return {"perguntas": len(perguntas), "fatos": len(fatos),
            "resultado": resultado}


if __name__ == "__main__":
    print(json.dumps(rodar(), ensure_ascii=False, indent=2))
