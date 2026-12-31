"""Sono que sonha: consolidação noturna com recombinação.

Três fases, todas governadas:
1. Replay — episódios novos fortalecem as sinapses entre os neurônios que
   coativaram (camada learning_state, reversível, peso-base intacto).
2. Poda suave — sinapse afirmável sem uso recente perde saliência até o piso
   de 25% do peso-base. Fato nunca é apagado; identidade decai 10x mais lento.
3. Sonho — recombina neurônios a dois saltos sem ligação direta e propõe
   HIPÓTESES candidatas com ponte, evidência e score. Hipótese nasce com
   confiança baixa e status 'aguardando aprovação humana': nunca vira fato
   nem propaga ativação sozinha.

Memória que propõe ideia nova, não só lembra — com humano no comando.
"""
import json
import math

import schema

IDENTITY_RELS = {"foundedBy", "partnerOf", "characterOf", "assistantOf"}
DECAY_PER_SLEEP = 0.98
IDENTITY_DECAY = 0.998
FLOOR_RATIO = 0.25
REINFORCE = 0.05

DDL = """
CREATE TABLE IF NOT EXISTS hypotheses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_a TEXT NOT NULL REFERENCES nodes(id),
    node_b TEXT NOT NULL REFERENCES nodes(id),
    bridge TEXT NOT NULL REFERENCES nodes(id),
    score REAL NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.5 CHECK (confidence < 0.8),
    evidence TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'aguardando aprovação humana' CHECK (status IN ('aguardando aprovação humana','aprovada','rejeitada')),
    created_at TEXT NOT NULL,
    UNIQUE(node_a, node_b, bridge)
);
"""


def ensure(db):
    db.executescript(DDL)


def _learning_row(db, edge):
    row = db.execute("SELECT * FROM learning_state WHERE edge_id=?",
                     (edge["edge_id"],)).fetchone()
    if row is None:
        db.execute(
            "INSERT INTO learning_state(edge_id,base_weight,effective_weight)"
            " VALUES (?,?,?)",
            (edge["edge_id"], edge["weight"], edge["weight"]))
        row = db.execute("SELECT * FROM learning_state WHERE edge_id=?",
                         (edge["edge_id"],)).fetchone()
    return row


def replay(db, at_date):
    """Fortalece sinapses coativadas nos episódios ainda não processados."""
    edges = schema.asserted_edges(db, at_date)
    by_pair = {}
    for e in edges:
        by_pair.setdefault(frozenset((e["src"], e["dst"])), []).append(e)
    episodes = db.execute(
        "SELECT * FROM episodes WHERE processed=0 AND happened_at<=? "
        "ORDER BY happened_at", (at_date,)).fetchall()
    strengthened = 0
    with db:
        for ep in episodes:
            nodes = list(dict.fromkeys(json.loads(ep["node_ids"])))
            for i, a in enumerate(nodes):
                for b in nodes[i + 1:]:
                    for e in by_pair.get(frozenset((a, b)), []):
                        row = _learning_row(db, e)
                        new = min(1.0, row["effective_weight"] +
                                  REINFORCE * (1 - row["effective_weight"]))
                        db.execute(
                            "UPDATE learning_state SET effective_weight=?,"
                            "uses=uses+1,last_used=? WHERE edge_id=?",
                            (new, ep["happened_at"], e["edge_id"]))
                        strengthened += 1
            db.execute("UPDATE episodes SET processed=1 WHERE id=?",
                       (ep["id"],))
    return {"episodios": len(episodes), "sinapses_fortalecidas": strengthened}


def prune(db, at_date):
    """Decaimento suave de saliência, com piso e identidade protegida."""
    decayed = 0
    with db:
        for e in schema.asserted_edges(db, at_date):
            row = _learning_row(db, e)
            if row["last_used"] == at_date:
                continue  # usada hoje: sono não corrói o que reforçou
            factor = IDENTITY_DECAY if e["rel"] in IDENTITY_RELS \
                else DECAY_PER_SLEEP
            floor = FLOOR_RATIO * row["base_weight"]
            new = max(floor, row["effective_weight"] * factor)
            if new < row["effective_weight"]:
                db.execute(
                    "UPDATE learning_state SET effective_weight=? "
                    "WHERE edge_id=?", (new, e["edge_id"]))
                decayed += 1
    return {"sinapses_com_decaimento": decayed}


def dream(db, at_date, top_n=5):
    """Recombina pares a dois saltos sem ligação direta -> hipóteses.

    Score = peso(a-ponte) * peso(ponte-b) / log(2+grau da ponte):
    ponte-hub gera hipótese óbvia e é penalizada, como na ativação.
    Só sinapse afirmável entra; hipótese repetida não duplica.
    """
    ensure(db)
    edges = schema.asserted_edges(db, at_date)
    adjacency, direct, degree = {}, set(), {}
    for e in edges:
        adjacency.setdefault(e["src"], []).append((e["dst"], e))
        adjacency.setdefault(e["dst"], []).append((e["src"], e))
        direct.add(frozenset((e["src"], e["dst"])))
        degree[e["src"]] = degree.get(e["src"], 0) + 1
        degree[e["dst"]] = degree.get(e["dst"], 0) + 1
    existing = {(r["node_a"], r["node_b"]) for r in
                db.execute("SELECT node_a, node_b FROM hypotheses")}
    candidates = {}
    for bridge, neighbours in adjacency.items():
        neighbours = sorted(neighbours, key=lambda t: -t[1]["weight"])[:50]
        damp = 1.0 / math.log(2 + degree.get(bridge, 0))
        for i, (a, ea) in enumerate(neighbours):
            for b, eb in neighbours[i + 1:]:
                if a == b or frozenset((a, b)) in direct:
                    continue
                if (min(a, b), max(a, b)) in existing:
                    continue  # já proposta: não congela o top_n
                key = (min(a, b), max(a, b))
                score = ea["weight"] * eb["weight"] * damp
                if score > candidates.get(key, (0,))[0]:
                    candidates[key] = (score, bridge, ea, eb)
    ranked = sorted(candidates.items(),
                    key=lambda kv: (-kv[1][0], kv[0]))[:top_n]
    created = []
    with db:
        for (a, b), (score, bridge, ea, eb) in ranked:
            cur = db.execute(
                "INSERT OR IGNORE INTO hypotheses"
                "(node_a,node_b,bridge,score,evidence,created_at) "
                "VALUES (?,?,?,?,?,?)",
                (a, b, bridge, round(score, 4),
                 f"{ea['src']} -{ea['rel']}-> {ea['dst']} ; "
                 f"{eb['src']} -{eb['rel']}-> {eb['dst']}",
                 schema.now_iso()))
            if cur.rowcount:
                created.append({"node_a": a, "node_b": b, "bridge": bridge,
                                "score": round(score, 4)})
    return created


def sleep_cycle(db, at_date, top_n=5):
    """Uma noite de sono: replay, poda suave e sonho."""
    ensure(db)
    return {"replay": replay(db, at_date),
            "poda": prune(db, at_date),
            "hipoteses": dream(db, at_date, top_n=top_n)}
