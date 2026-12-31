"""Schema unificado da Memória Neural (item 1 do ROADMAP).

Um único contrato para todos os módulos:
- validade temporal é o gate de tempo (valid_from/valid_to, bitemporal com
  recorded_at e superseded_by);
- confiança é o gate epistêmico: abaixo de 0,8 o fato existe, mas não é
  afirmado nem propaga ativação;
- peso é saliência, nunca verdade.

Nada é apagado: fato contraditório em relação funcional encerra o antigo
(valid_to + superseded_by), preservando o histórico consultável por data.
"""
import json
import math
import sqlite3
from datetime import datetime, timezone

CONFIDENCE_FLOOR = 0.8

# Relações em que só um valor pode estar vigente por sujeito. Escrever um
# valor novo encerra o anterior em vez de criar duas verdades competindo.
FUNCTIONAL_RELS = {"priceOf", "statusOf", "locatedIn", "assistantOf",
                   "characterOf", "foundedBy"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    class TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS edges (
    edge_id INTEGER PRIMARY KEY AUTOINCREMENT,
    src TEXT NOT NULL REFERENCES nodes(id),
    dst TEXT NOT NULL REFERENCES nodes(id),
    rel TEXT NOT NULL,
    weight REAL NOT NULL CHECK (weight >= 0 AND weight <= 1),
    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    recorded_at TEXT NOT NULL,
    superseded_by INTEGER REFERENCES edges(edge_id),
    source TEXT NOT NULL DEFAULT '',
    CHECK (src <> dst),
    CHECK (valid_to IS NULL OR valid_to >= valid_from)
);
CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src, valid_to);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst, valid_to);
CREATE INDEX IF NOT EXISTS idx_edges_rel ON edges(rel, valid_to);
CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    edge_id INTEGER NOT NULL REFERENCES edges(edge_id),
    source TEXT NOT NULL,
    excerpt TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_edge ON evidence(edge_id);
CREATE TABLE IF NOT EXISTS review_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_key TEXT NOT NULL UNIQUE,
    decision TEXT NOT NULL CHECK (decision IN ('aprovado','rejeitado','adiado')),
    reason TEXT NOT NULL DEFAULT '',
    decided_by TEXT NOT NULL,
    decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_state (
    edge_id INTEGER PRIMARY KEY REFERENCES edges(edge_id),
    base_weight REAL NOT NULL,
    effective_weight REAL NOT NULL,
    uses INTEGER NOT NULL DEFAULT 0,
    last_used TEXT
);
CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    happened_at TEXT NOT NULL,
    pattern TEXT NOT NULL,
    node_ids TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT '',
    processed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS rule_candidates (
    pattern TEXT PRIMARY KEY,
    rule TEXT NOT NULL,
    evidence TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'aguardando aprovação humana'
);
"""


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path=":memory:"):
    """Abre o banco com FK ligada, WAL e schema aplicado."""
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=5000")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


def _check_date(value):
    # Contrato: datas de validade são YYYY-MM-DD estrito, comparáveis
    # como texto. strptime sozinho aceita "2026-2-5", e a comparação
    # lexicográfica no SQL vazaria fato futuro ('2026-10-01' <=
    # '2026-2-5'); por isso exige string e round-trip idêntico.
    if not isinstance(value, str):
        raise ValueError(f"data deve ser string YYYY-MM-DD: {value!r}")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"data fora do formato YYYY-MM-DD: "
                         f"{value!r}") from None
    if parsed.strftime("%Y-%m-%d") != value:
        raise ValueError(f"data fora do formato YYYY-MM-DD: {value!r}")
    return value


def add_node(db, node_id, label, node_class, aliases=(), note=""):
    with db:
        db.execute(
            "INSERT INTO nodes(id,label,class,aliases,note,created_at) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "label=excluded.label, class=excluded.class, "
            "aliases=excluded.aliases, note=excluded.note",
            (node_id, label, node_class, json.dumps(list(aliases)), note,
             now_iso()))


def add_edge(db, src, dst, rel, weight, confidence, valid_from,
             source="", evidence=()):
    """Escreve uma sinapse. Em relação funcional, encerra a vigente anterior
    com destino diferente e liga superseded_by. Retorna o edge_id novo."""
    _check_date(valid_from)
    with db:
        dup = db.execute(
            "SELECT edge_id FROM edges WHERE src=? AND dst=? AND rel=? "
            "AND valid_from<=? AND (valid_to IS NULL OR valid_to>?)",
            (src, dst, rel, valid_from, valid_from)).fetchone()
        if dup:  # re-ingestão do mesmo fato: não duplica nem infla grau
            edge_id = dup["edge_id"]
        else:
            cur = db.execute(
                "INSERT INTO edges(src,dst,rel,weight,confidence,valid_from,"
                "recorded_at,source) VALUES (?,?,?,?,?,?,?,?)",
                (src, dst, rel, weight, confidence, valid_from,
                 now_iso(), source))
            edge_id = cur.lastrowid
            # Só fato afirmável encerra fato afirmável: candidato de baixa
            # confiança nunca apaga a verdade vigente.
            if rel in FUNCTIONAL_RELS and confidence >= CONFIDENCE_FLOOR:
                succ = db.execute(
                    "SELECT edge_id, valid_from FROM edges WHERE src=? "
                    "AND rel=? AND valid_from>? AND confidence>=? "
                    "ORDER BY valid_from LIMIT 1",
                    (src, rel, valid_from, CONFIDENCE_FLOOR)).fetchone()
                if succ:  # escrita fora de ordem: nasce já encerrado
                    db.execute(
                        "UPDATE edges SET valid_to=?, superseded_by=? "
                        "WHERE edge_id=?",
                        (succ["valid_from"], succ["edge_id"], edge_id))
                db.execute(
                    "UPDATE edges SET valid_to=?, superseded_by=? "
                    "WHERE src=? AND rel=? AND valid_from<=? "
                    "AND (valid_to IS NULL OR valid_to>?) "
                    "AND confidence>=? AND edge_id<>?",
                    (valid_from, edge_id, src, rel, valid_from, valid_from,
                     CONFIDENCE_FLOOR, edge_id))
        for src_ref, excerpt in evidence:
            db.execute(
                "INSERT INTO evidence(edge_id,source,excerpt,recorded_at) "
                "VALUES (?,?,?,?)", (edge_id, src_ref, excerpt, now_iso()))
    return edge_id


def asserted_edges(db, at_date):
    """Fatos afirmáveis numa data: vigentes e com confiança >= piso."""
    _check_date(at_date)
    return db.execute(
        "SELECT * FROM edges WHERE valid_from<=? "
        "AND (valid_to IS NULL OR valid_to>?) AND confidence>=? "
        "ORDER BY weight DESC", (at_date, at_date, CONFIDENCE_FLOOR)).fetchall()


def decide(db, candidate_key, decision, decided_by, reason=""):
    """Registra decisão de revisão. Rejeitado não volta para a fila."""
    with db:
        db.execute(
            "INSERT INTO review_decisions(candidate_key,decision,reason,"
            "decided_by,decided_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(candidate_key) DO UPDATE SET "
            "decision=excluded.decision, reason=excluded.reason, "
            "decided_by=excluded.decided_by, decided_at=excluded.decided_at",
            (candidate_key, decision, reason, decided_by, now_iso()))


def was_rejected(db, candidate_key):
    row = db.execute(
        "SELECT decision FROM review_decisions WHERE candidate_key=?",
        (candidate_key,)).fetchone()
    return bool(row) and row["decision"] == "rejeitado"


def activate(db, seeds, at_date, hops=3, top_k=20):
    """Ativação por associação com hub damping e poda top-K por salto.

    Só fatos afirmáveis propagam. Neurônio-hub (grau alto) transmite menos:
    fator 1/log(2+grau), para não inundar a lembrança com o óbvio.
    """
    edges = asserted_edges(db, at_date)
    adjacency, degree = {}, {}
    for e in edges:
        adjacency.setdefault(e["src"], []).append(e)
        adjacency.setdefault(e["dst"], []).append(e)
        degree[e["src"]] = degree.get(e["src"], 0) + 1
        degree[e["dst"]] = degree.get(e["dst"], 0) + 1
    activation = {s: 1.0 for s in seeds}
    frontier = dict(activation)
    for _ in range(hops):
        nxt = {}
        for node, energy in frontier.items():
            damp = 1.0 / math.log(2 + degree.get(node, 0))
            for e in adjacency.get(node, []):
                other = e["dst"] if e["src"] == node else e["src"]
                gain = energy * e["weight"] * damp
                if gain > nxt.get(other, 0.0):
                    nxt[other] = gain
        nxt = {n: g for n, g in nxt.items() if g > activation.get(n, 0.0)}
        nxt = dict(sorted(nxt.items(), key=lambda kv: (-kv[1], kv[0]))[:top_k])
        frontier = {}
        for node, gain in nxt.items():
            if gain > activation.get(node, 0.0):
                activation[node] = gain
                frontier[node] = gain
        if not frontier:
            break
    return dict(sorted(activation.items(), key=lambda kv: -kv[1]))
