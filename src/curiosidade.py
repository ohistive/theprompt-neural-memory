"""Curiosidade: a memória sabe o que não sabe e pergunta por impacto.

Detectores de lacuna:
1. contradição aberta — relação funcional vigente com destinos rivais;
2. expirado/vencendo sem sucessor — fato funcional acabou ou vai acabar;
3. confiança no limiar (0,70–0,85) — confirmar muda o estado epistêmico;
4. relação funcional faltando em nó importante — prevalência entre pares
   da mesma classe ou mapa explícito injetado pelo humano.

Pergunta é candidata aguardando aprovação humana. Aprovar significa só
"humano pode perguntar": nada é enviado, e a resposta entra depois pelo
add_edge normal, com fonte e confiança próprias. Rejeitada não volta
(review_decisions). Nada é apagado: lacuna resolvida vira histórico.
"""
import json
import math
from datetime import date, timedelta

import schema

DDL = """
CREATE TABLE IF NOT EXISTS curiosity_questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    src TEXT NOT NULL REFERENCES nodes(id),
    rel TEXT NOT NULL,
    edge_ids TEXT NOT NULL DEFAULT '[]',
    question TEXT NOT NULL,
    evidence TEXT NOT NULL DEFAULT '',
    impact REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'aguardando aprovação humana'
        CHECK (status IN ('aguardando aprovação humana',
                          'aprovada para perguntar','rejeitada',
                          'adiada','resolvida')),
    snoozed_until TEXT,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);
"""

REL_NAMES = {"priceOf": "preço", "statusOf": "status",
             "locatedIn": "localização", "assistantOf": "assistente",
             "characterOf": "personagem", "foundedBy": "fundador"}
BASE = {"contradicao": 1.0, "expirado": 0.85, "vencendo": 0.70,
        "limiar": 0.60, "faltando": 0.50}


def ensure(db):
    db.executescript(DDL)


def _d(s):
    return date.fromisoformat(s)


def _impact(kind, degree, weight=0.8, factor=1.0):
    centrality = min(1.0, math.log(1 + degree) / math.log(21))
    return round(100 * BASE[kind] * (0.6 + 0.4 * centrality)
                 * (0.85 + 0.15 * weight) * factor, 2)


def detect(db, at_date, horizon_days=30, lookback_days=180, expected=None):
    """Detecta lacunas sem escrever. Retorna candidatas ordenadas."""
    today = _d(at_date)
    asserted = schema.asserted_edges(db, at_date)
    degree, labels = {}, {}
    for e in asserted:
        degree[e["src"]] = degree.get(e["src"], 0) + 1
        degree[e["dst"]] = degree.get(e["dst"], 0) + 1
    for n in db.execute("SELECT id,label,class FROM nodes"):
        labels[n["id"]] = n
    all_edges = db.execute("SELECT * FROM edges").fetchall()
    found = {}  # (src,rel) -> candidata de maior prioridade

    def offer(kind, src, rel, edge_ids, question, evidence, impact, prio):
        key = (src, rel, tuple(sorted(edge_ids))) if kind == "limiar" \
            else (src, rel)
        if key not in found or prio < found[key]["_prio"]:
            found[key] = {"kind": kind, "src": src, "rel": rel,
                          "edge_ids": edge_ids, "question": question,
                          "evidence": evidence, "impact": impact,
                          "_prio": prio,
                          "candidate_key": f"{'validade' if kind in ('vencendo','expirado') else kind}"
                                           f":{src}:{rel}:"
                                           f"{','.join(map(str, sorted(edge_ids)))}"}

    def vigente(e):
        return e["valid_from"] <= at_date and \
            (e["valid_to"] is None or e["valid_to"] > at_date)

    # 1. Contradição: funcional vigente, destinos rivais, conf >= 0,7
    groups = {}
    for e in all_edges:
        if e["rel"] in schema.FUNCTIONAL_RELS and vigente(e) \
                and e["confidence"] >= 0.7:
            groups.setdefault((e["src"], e["rel"]), []).append(e)
    for (src, rel), es in groups.items():
        dsts = {e["dst"] for e in es}
        if len(dsts) > 1:
            nomes = ", ".join(sorted(labels[d]["label"] for d in dsts))
            offer("contradicao", src, rel, [e["edge_id"] for e in es],
                  f"Qual é o {REL_NAMES.get(rel, rel)} vigente de "
                  f"{labels[src]['label']}? Há rivais: {nomes}.",
                  f"arestas {[e['edge_id'] for e in es]} vigentes",
                  _impact("contradicao", degree.get(src, 0)), 0)

    # 2. Expirado/vencendo sem sucessor
    for e in all_edges:
        if e["rel"] not in schema.FUNCTIONAL_RELS or e["confidence"] < 0.8 \
                or not e["valid_to"] or e["valid_to"] <= e["valid_from"] \
                or e["valid_from"] > at_date:
            continue
        successor = any(
            o["src"] == e["src"] and o["rel"] == e["rel"]
            and o["edge_id"] != e["edge_id"] and o["confidence"] >= 0.8
            and (o["valid_from"] >= e["valid_to"]
                 or (o["valid_from"] <= e["valid_to"]
                     and (o["valid_to"] is None
                          or o["valid_to"] > e["valid_to"])))
            for o in all_edges)
        if successor or e["superseded_by"]:
            continue
        vt = _d(e["valid_to"])
        if vt <= today and (today - vt).days <= lookback_days:
            factor = 0.65 + 0.35 * math.exp(-(today - vt).days / 90)
            offer("expirado", e["src"], e["rel"], [e["edge_id"]],
                  f"O {REL_NAMES.get(e['rel'], e['rel'])} de "
                  f"{labels[e['src']]['label']} expirou em {e['valid_to']} "
                  f"sem sucessor. Qual é o atual?",
                  f"aresta {e['edge_id']} valid_to={e['valid_to']}",
                  _impact("expirado", degree.get(e["src"], 0),
                          e["weight"], factor), 1)
        elif today < vt <= today + timedelta(days=horizon_days):
            restam = (vt - today).days
            factor = 0.55 + 0.45 * (1 - restam / horizon_days)
            offer("vencendo", e["src"], e["rel"], [e["edge_id"]],
                  f"O {REL_NAMES.get(e['rel'], e['rel'])} de "
                  f"{labels[e['src']]['label']} vence em {e['valid_to']} "
                  f"sem sucessor. Já há o próximo?",
                  f"aresta {e['edge_id']} valid_to={e['valid_to']}",
                  _impact("vencendo", degree.get(e["src"], 0),
                          e["weight"], factor), 1)

    # 3. Confiança no limiar
    for e in all_edges:
        if vigente(e) and 0.70 <= e["confidence"] <= 0.85:
            if e["confidence"] < 0.8:
                prox = 1 - (0.8 - e["confidence"]) / 0.10
            else:
                prox = 1 - (e["confidence"] - 0.8) / 0.05
            offer("limiar", e["src"], e["rel"], [e["edge_id"]],
                  f"Confirmar: {labels[e['src']]['label']} "
                  f"{REL_NAMES.get(e['rel'], e['rel'])} "
                  f"{labels[e['dst']]['label']}? "
                  f"(confiança {e['confidence']:.2f})",
                  f"aresta {e['edge_id']} confiança {e['confidence']}",
                  _impact("limiar", degree.get(e["src"], 0), e["weight"],
                          0.55 + 0.45 * max(0.0, prox)), 2)

    # 4. Faltando: prevalência entre pares ou mapa explícito
    expected = expected or {}
    by_class = {}
    for n in labels.values():
        by_class.setdefault(n["class"], []).append(n["id"])
    has = {(e["src"], e["rel"]) for e in asserted}
    for cls, ids in by_class.items():
        rels = set(expected.get(cls, ()))
        if len(ids) >= 5:
            for rel in schema.FUNCTIONAL_RELS:
                com = sum(1 for i in ids if (i, rel) in has)
                if com >= 3 and com / len(ids) >= 0.6:
                    rels.add(rel)
        for rel in rels:
            for nid in ids:
                if (nid, rel) not in has and degree.get(nid, 0) >= 3:
                    offer("faltando", nid, rel, [],
                          f"Qual é o {REL_NAMES.get(rel, rel)} de "
                          f"{labels[nid]['label']}?",
                          f"classe {cls}, grau {degree.get(nid, 0)}",
                          _impact("faltando", degree.get(nid, 0)), 3)

    out = sorted(found.values(),
                 key=lambda c: (-c["impact"], c["candidate_key"]))
    for c in out:
        c.pop("_prio")
    return out


def scan(db, at_date, **kw):
    """Persiste candidatas, resolve as que sumiram, respeita rejeição."""
    ensure(db)
    cands = detect(db, at_date, **kw)
    keys = {c["candidate_key"] for c in cands}
    novas = atualizadas = resolvidas = 0
    with db:
        for c in cands:
            if schema.was_rejected(db, c["candidate_key"]):
                continue
            cur = db.execute(
                "INSERT OR IGNORE INTO curiosity_questions"
                "(candidate_key,kind,src,rel,edge_ids,question,evidence,"
                "impact,created_at,last_seen_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (c["candidate_key"], c["kind"], c["src"], c["rel"],
                 json.dumps(c["edge_ids"]), c["question"], c["evidence"],
                 c["impact"], at_date, at_date))
            if cur.rowcount:
                novas += 1
            else:
                cur = db.execute(
                    "UPDATE curiosity_questions SET impact=?,last_seen_at=?,"
                    "question=?,evidence=?,kind=?,"
                    "status=CASE WHEN status='resolvida' "
                    "THEN 'aguardando aprovação humana' ELSE status END "
                    "WHERE candidate_key=? AND status<>'rejeitada'",
                    (c["impact"], at_date, c["question"], c["evidence"],
                     c["kind"], c["candidate_key"]))
                atualizadas += cur.rowcount
        for row in db.execute(
                "SELECT id,candidate_key FROM curiosity_questions WHERE "
                "status IN ('aguardando aprovação humana','adiada',"
                "'aprovada para perguntar')").fetchall():
            if row["candidate_key"] not in keys:
                db.execute("UPDATE curiosity_questions SET status='resolvida' "
                           "WHERE id=?", (row["id"],))
                resolvidas += 1
    return {"novas": novas, "atualizadas": atualizadas,
            "resolvidas": resolvidas, "top": queue(db, at_date)}


def queue(db, at_date, limit=10):
    ensure(db)
    rows = db.execute(
        "SELECT * FROM curiosity_questions WHERE "
        "status='aguardando aprovação humana' OR "
        "(status='adiada' AND snoozed_until<=?) "
        "ORDER BY impact DESC, candidate_key LIMIT ?",
        (at_date, limit)).fetchall()
    return [dict(r) for r in rows]


def decide_question(db, question_id, decision, decided_by,
                    at_date, snooze_days=30):
    """decisão: aprovada | rejeitada | adiada. Nada é enviado."""
    ensure(db)
    row = db.execute("SELECT * FROM curiosity_questions WHERE id=?",
                     (question_id,)).fetchone()
    if row is None or row["status"] in ("rejeitada", "resolvida"):
        return None
    status = {"aprovada": "aprovada para perguntar",
              "rejeitada": "rejeitada", "adiada": "adiada"}[decision]
    snooze = (_d(at_date) + timedelta(days=snooze_days)).isoformat() \
        if decision == "adiada" else None
    with db:
        db.execute("UPDATE curiosity_questions SET status=?,snoozed_until=? "
                   "WHERE id=?", (status, snooze, question_id))
        schema.decide(db, row["candidate_key"],
                      "rejeitado" if decision == "rejeitada" else "aprovado"
                      if decision == "aprovada" else "adiado", decided_by)
    return status
