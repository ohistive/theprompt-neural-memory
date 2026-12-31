"""Memória preditiva: aprender pelo erro de previsão.

Antes do desfecho, a memória prevê a partir das sinapses afirmáveis e
registra a previsão com probabilidade. Quando o desfecho chega:
- Brier score mede o erro ((p - resultado)^2; menor é melhor);
- acerto sobe a confiança da sinapse que previu, erro derruba — quem erra
  repetido cai abaixo de 0,8 e para de ser afirmado, sem ser apagado;
- relatório de calibração compara probabilidade declarada × acerto real.

Confiança calibrada por desempenho, não número chutado na extração.
Previsão é candidata: nunca vira fato nem ação sem aprovação humana.
"""
import schema

DDL = """
CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject TEXT NOT NULL REFERENCES nodes(id),
    rel TEXT NOT NULL,
    predicted_dst TEXT NOT NULL REFERENCES nodes(id),
    probability REAL NOT NULL CHECK (probability >= 0 AND probability <= 1),
    basis TEXT NOT NULL DEFAULT '',
    edge_id INTEGER REFERENCES edges(edge_id),
    predicted_at TEXT NOT NULL DEFAULT '',
    old_confidence REAL,
    new_confidence REAL,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    actual_dst TEXT REFERENCES nodes(id),
    correct INTEGER CHECK (correct IN (0,1)),
    brier REAL
);
CREATE INDEX IF NOT EXISTS idx_predictions_rel ON predictions(rel, correct);
"""

LEARN_RATE = 0.1


def ensure(db):
    db.executescript(DDL)


def predict(db, subject, rel, at_date):
    """Distribuição prevista para (subject, rel) a partir das sinapses
    afirmáveis: força = peso × confiança, normalizada. Sem sinapse
    afirmável, não prevê — silêncio honesto em vez de chute."""
    ensure(db)
    edges = [e for e in schema.asserted_edges(db, at_date)
             if e["src"] == subject and e["rel"] == rel]
    if not edges:
        return []
    total = sum(e["weight"] * e["confidence"] for e in edges)
    if total <= 0:
        return []
    by_dst = {}
    for e in edges:
        cur = by_dst.setdefault(e["dst"], {"dst": e["dst"], "forca": 0.0,
                                           "edge_id": e["edge_id"],
                                           "confidence": e["confidence"]})
        cur["forca"] += e["weight"] * e["confidence"]
        if e["confidence"] > cur["confidence"]:
            cur["edge_id"], cur["confidence"] = e["edge_id"], e["confidence"]
    dist = []
    for d in by_dst.values():
        # Probabilidade nunca excede a confiança absoluta da sinapse:
        # sinapse única com confiança 0,81 prevê 0,81, não 1,0.
        prob = min(d["forca"] / total, d["confidence"])
        dist.append({"dst": d["dst"], "edge_id": d["edge_id"],
                     "probability": round(prob, 4)})
    return sorted(dist, key=lambda d: (-d["probability"], d["dst"]))


def record_prediction(db, subject, rel, at_date):
    """Registra a previsão mais provável. Retorna id ou None sem base."""
    dist = predict(db, subject, rel, at_date)
    if not dist:
        return None
    top = dist[0]
    with db:
        cur = db.execute(
            "INSERT INTO predictions(subject,rel,predicted_dst,probability,"
            "basis,created_at,edge_id,predicted_at) VALUES (?,?,?,?,?,?,?,?)",
            (subject, rel, top["dst"], top["probability"],
             f"sinapse {top['edge_id']} em {at_date}", schema.now_iso(),
             top["edge_id"], at_date))
    return cur.lastrowid


def resolve(db, prediction_id, actual_dst, at_date):
    """Fecha a previsão com o desfecho real e calibra a sinapse."""
    ensure(db)
    pred = db.execute("SELECT * FROM predictions WHERE id=?",
                      (prediction_id,)).fetchone()
    if pred is None or pred["resolved_at"] is not None:
        return None  # inexistente ou já resolvida: idempotente
    if pred["predicted_at"] and at_date < pred["predicted_at"]:
        return None  # desfecho antes da previsão: vazamento temporal
    correct = 1 if pred["predicted_dst"] == actual_dst else 0
    brier = round((pred["probability"] - correct) ** 2, 4)
    with db:
        db.execute(
            "UPDATE predictions SET resolved_at=?, actual_dst=?, correct=?,"
            "brier=? WHERE id=?",
            (at_date, actual_dst, correct, brier, prediction_id))
        # Calibra a confiança da sinapse que sustentou a previsão.
        edge = db.execute(
            "SELECT edge_id, confidence FROM edges WHERE edge_id=?",
            (pred["edge_id"],)).fetchone() if pred["edge_id"] else None
        if edge:
            # Calibra contra a confiança absoluta: acertar 60% com
            # confiança 0,95 derruba, não sobe.
            delta = LEARN_RATE * (correct - edge["confidence"])
            new_conf = round(min(0.99, max(0.05,
                                           edge["confidence"] + delta)), 4)
            db.execute("UPDATE edges SET confidence=? WHERE edge_id=?",
                       (new_conf, edge["edge_id"]))
            db.execute(
                "UPDATE predictions SET old_confidence=?, new_confidence=? "
                "WHERE id=?",
                (edge["confidence"], new_conf, prediction_id))
    return {"correct": bool(correct), "brier": brier}


def calibration_report(db):
    """Probabilidade declarada × acerto real, por faixa."""
    ensure(db)
    rows = db.execute(
        "SELECT probability, correct, brier FROM predictions "
        "WHERE resolved_at IS NOT NULL").fetchall()
    if not rows:
        return {"resolvidas": 0}
    bins = {}
    for r in rows:
        faixa = f"{int(r['probability'] * 10) / 10:.1f}"
        b = bins.setdefault(faixa, {"n": 0, "acertos": 0, "prob_soma": 0.0})
        b["n"] += 1
        b["acertos"] += r["correct"]
        b["prob_soma"] += r["probability"]
    return {
        "resolvidas": len(rows),
        "acuracia": round(sum(r["correct"] for r in rows) / len(rows), 4),
        "brier_medio": round(sum(r["brier"] for r in rows) / len(rows), 4),
        "faixas": {k: {"n": v["n"],
                       "prob_media": round(v["prob_soma"] / v["n"], 3),
                       "acerto_real": round(v["acertos"] / v["n"], 3)}
                   for k, v in sorted(bins.items())},
    }
