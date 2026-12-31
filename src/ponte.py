"""Ponte tabela -> neurônio: convergência vira hipótese real no grafo.

Fecha o ciclo das peças: as mentes pensam na tabela (tabela.py), a
convergência entre elas e a síntese aprovada do juiz viram HIPÓTESE
candidata ligada a um nó-âncora do grafo, e só a aprovação humana
cria/fortalece a sinapse. Sem aprovação, nada é fato afirmável e nada
propaga ativação — hipótese mora em tabela própria (ponte_hipoteses),
fora de edges, exatamente como as hipóteses do sono moram fora do fato.

Desenho honesto do termo convergente: termo NÃO vira nó candidato no
grafo antes da aprovação (nó sem status poluiria a memória). A hipótese
guarda o termo e a procedência completa (tabela, rodada, mentes, células).
Na aprovação humana:
- se o termo resolve para nó existente (id, label ou alias), a sinapse
  ancora -> nó é criada, ou fortalecida via learning_state se já existe
  (peso-base curado nunca é tocado);
- se não resolve, nasce nó TermoConvergente com o termo como label e a
  sinapse ancora -> termo, com procedência da tabela como fonte.
A confiança da sinapse aprovada (0,85) reflete a decisão humana registrada,
não a convergência das mentes — convergência sozinha fica < 0,8 para sempre.

Rejeição registra em review_decisions (memória de rejeição): colher de novo
não ressuscita hipótese rejeitada. Colheita é idempotente por candidate_key.
"""
import json
import re
import unicodedata

import schema
import tabela
from modelo import sanitize_output

PENDING = "aguardando aprovação humana"
REL = "convergiuSobre"
APPROVED_CONFIDENCE = 0.85  # decisão humana registrada, não a convergência
NEW_EDGE_WEIGHT = 0.5
REINFORCE = 0.05

DDL = """
CREATE TABLE IF NOT EXISTS ponte_hipoteses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('convergencia','juiz')),
    table_id INTEGER NOT NULL REFERENCES chat_tables(id),
    round INTEGER NOT NULL CHECK (round >= 1),
    term TEXT NOT NULL DEFAULT '',
    anchor_node TEXT NOT NULL REFERENCES nodes(id),
    minds TEXT NOT NULL DEFAULT '[]',
    cells TEXT NOT NULL DEFAULT '[]',
    judgement_id INTEGER REFERENCES chat_judgements(id),
    synthesis TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL CHECK (confidence < 0.8),
    status TEXT NOT NULL DEFAULT 'aguardando aprovação humana'
        CHECK (status IN ('aguardando aprovação humana','aprovada',
                          'rejeitada')),
    decided_by TEXT NOT NULL DEFAULT '',
    decided_at TEXT NOT NULL DEFAULT '',
    edge_ids TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
"""


def ensure(db):
    """Schema do grafo + da ponte, sem executescript (COMMIT implícito)."""
    db.execute("PRAGMA foreign_keys = ON")
    for ddl in (schema.SCHEMA, DDL):
        for stmt in ddl.split(";"):
            if stmt.strip():
                db.execute(stmt)


def _rows(db, sql, params=()):
    cur = db.execute(sql, params)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def _norm(text):
    flat = unicodedata.normalize("NFKD", str(text).lower())
    return "".join(c for c in flat if not unicodedata.combining(c)).strip()


def _check_anchor(db, anchor_node):
    row = db.execute("SELECT id FROM nodes WHERE id=?",
                     (anchor_node,)).fetchone()
    if row is None:
        raise ValueError("nó-âncora inexistente no grafo")


def _confidence(n_minds):
    return min(0.75, 0.4 + 0.1 * n_minds)


def _insert(db, **kw):
    if schema.was_rejected(db, kw["candidate_key"]):
        return None  # memória de rejeição: não ressuscita
    cur = db.execute(
        "INSERT OR IGNORE INTO ponte_hipoteses(candidate_key,kind,table_id,"
        "round,term,anchor_node,minds,cells,judgement_id,synthesis,"
        "confidence,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (kw["candidate_key"], kw["kind"], kw["table_id"], kw["round"],
         kw["term"], kw["anchor_node"], json.dumps(kw["minds"]),
         json.dumps(kw["cells"]), kw.get("judgement_id"),
         kw.get("synthesis", ""), kw["confidence"], schema.now_iso()))
    if not cur.rowcount:
        return None  # idempotente: já colhida
    return _rows(db, "SELECT * FROM ponte_hipoteses WHERE id=?",
                 (cur.lastrowid,))[0]


def harvest_convergences(db, table_id, round_no, anchor_node):
    """Cada convergência da rodada vira hipótese candidata ligada à âncora.

    Procedência completa: tabela, rodada, mentes e ids das células válidas
    das mentes convergentes. Idempotente; rejeitada não volta.
    """
    ensure(db)
    tabela.ensure(db)
    _check_anchor(db, anchor_node)
    convs = _rows(db, "SELECT * FROM chat_convergences WHERE table_id=? "
                  "AND round=? ORDER BY term", (table_id, round_no))
    if not convs:
        raise ValueError("rodada sem convergências para colher")
    created = []
    with db:
        for conv in convs:
            minds = json.loads(conv["minds"])
            if len(minds) < 2:
                continue  # convergência exige 2+ mentes
            cells = [r[0] for r in db.execute(
                "SELECT id FROM chat_cells WHERE table_id=? AND round=? "
                "AND status != 'erro' AND mind IN (%s) ORDER BY id"
                % ",".join("?" * len(minds)),
                (table_id, round_no, *minds))]
            row = _insert(
                db, candidate_key=f"ponte:{table_id}:{round_no}:{anchor_node}:"
                                  f"{conv['term']}",
                kind="convergencia", table_id=table_id, round=round_no,
                term=conv["term"], anchor_node=anchor_node, minds=minds,
                cells=cells, confidence=_confidence(len(minds)))
            if row:
                created.append(row)
    return created


def harvest_judgement(db, judgement_id, anchor_node):
    """Síntese do juiz APROVADA pelo humano vira hipótese candidata.

    Aprovar a síntese na tabela não é aprovar a sinapse: a hipótese da
    ponte ainda espera a própria decisão. Juiz em erro/candidato/rejeitado
    não colhe.
    """
    ensure(db)
    tabela.ensure(db)
    _check_anchor(db, anchor_node)
    rows = _rows(db, "SELECT * FROM chat_judgements WHERE id=?",
                 (judgement_id,))
    if not rows:
        raise ValueError("julgamento inexistente")
    judge = rows[0]
    if judge["status"] != "aprovada":
        raise ValueError("só síntese do juiz aprovada vira hipótese")
    minds = json.loads(judge["minds"])
    cells = [r[0] for r in db.execute(
        "SELECT id FROM chat_cells WHERE table_id=? AND round=? "
        "AND status != 'erro' AND mind IN (%s) ORDER BY id"
        % ",".join("?" * len(minds)),
        (judge["table_id"], judge["round"], *minds))] if minds else []
    with db:
        row = _insert(
            db, candidate_key=f"ponte-juiz:{judgement_id}:{anchor_node}", kind="juiz",
            table_id=judge["table_id"], round=judge["round"], term="",
            anchor_node=anchor_node, minds=minds, cells=cells,
            judgement_id=judgement_id, synthesis=judge["text"],
            confidence=_confidence(len(minds)))
    return row


def _resolve_term(db, term):
    """Termo -> nó existente por id, label ou alias (sem acento/caixa)."""
    wanted = _norm(term)
    for node in _rows(db, "SELECT id, label, aliases FROM nodes"):
        names = [node["id"], node["label"]] + json.loads(node["aliases"])
        if wanted in {_norm(n) for n in names}:
            return node["id"]
    return None


def _slug(term):
    return re.sub(r"[^a-z0-9]+", "-", _norm(term)).strip("-")


def _strengthen_or_create(db, anchor, term, at_date, source):
    """Cria/fortalece sinapse com SQL direto (sem `with db:` aninhado de
    schema.*, que commitaria no meio e quebraria a atomicidade)."""
    if not _slug(term):
        raise ValueError("termo vazio")
    target = _resolve_term(db, term) or f"termo:{_slug(term)}"
    if target == anchor:
        raise ValueError("termo resolve para a própria âncora")
    if db.execute("SELECT 1 FROM nodes WHERE id=?", (target,)).fetchone() is None:
        db.execute(
            "INSERT INTO nodes(id,label,class,aliases,note,created_at) "
            "VALUES (?,?,?,'[]',?,?)",
            (target, term, "TermoConvergente",
             "nascido de convergência aprovada na tabela", schema.now_iso()))
    existing = db.execute(
        "SELECT edge_id, weight FROM edges WHERE src=? AND dst=? AND rel=? "
        "AND (valid_to IS NULL OR valid_to>?) AND confidence>=? "
        "ORDER BY valid_from, edge_id LIMIT 1",
        (anchor, target, REL, at_date, schema.CONFIDENCE_FLOOR)).fetchone()
    if existing is None:
        cur = db.execute(
            "INSERT INTO edges(src,dst,rel,weight,confidence,valid_from,"
            "recorded_at,source) VALUES (?,?,?,?,?,?,?,?)",
            (anchor, target, REL, NEW_EDGE_WEIGHT, APPROVED_CONFIDENCE,
             at_date, schema.now_iso(), source))
        return cur.lastrowid
    edge_id, weight = existing[0], existing[1]
    row = db.execute("SELECT effective_weight, last_used FROM learning_state "
                     "WHERE edge_id=?", (edge_id,)).fetchone()
    if row is None:
        db.execute("INSERT INTO learning_state(edge_id,base_weight,"
                   "effective_weight) VALUES (?,?,?)",
                   (edge_id, weight, weight))
        effective, last_used = weight, None
    else:
        effective, last_used = row[0], row[1]
    # Reforço só na camada de aprendizado: peso-base curado intacto;
    # last_used nunca regride.
    db.execute("UPDATE learning_state SET effective_weight=?, uses=uses+1, "
               "last_used=? WHERE edge_id=?",
               (min(1.0, effective + REINFORCE * (1 - effective)),
                max(at_date, last_used or at_date), edge_id))
    return edge_id


def _already_counted(db, hyp, term):
    """Mesma evidência (tabela+rodada+âncora+termo) já aprovada por outra
    hipótese (convergência x juiz): não fortalece duas vezes."""
    rows = _rows(db, "SELECT kind, term FROM ponte_hipoteses WHERE "
                 "table_id=? AND round=? AND anchor_node=? "
                 "AND status='aprovada' AND id<>?",
                 (hyp["table_id"], hyp["round"], hyp["anchor_node"],
                  hyp["id"]))
    return any(r["kind"] == "juiz" or r["term"] == term for r in rows)


def _record_decision(db, candidate_key, decision, who, reason):
    db.execute(
        "INSERT INTO review_decisions(candidate_key,decision,reason,"
        "decided_by,decided_at) VALUES (?,?,?,?,?) "
        "ON CONFLICT(candidate_key) DO UPDATE SET "
        "decision=excluded.decision, reason=excluded.reason, "
        "decided_by=excluded.decided_by, decided_at=excluded.decided_at",
        (candidate_key, decision, reason, who, schema.now_iso()))


def decide_ponte(db, hypothesis_id, decision, decided_by, at_date):
    """Decisão humana única sobre a hipótese da ponte.

    Aprovada: cria/fortalece a sinapse ancora -convergiuSobre-> termo
    (hipótese do juiz: uma por termo convergente NÃO rejeitado da rodada;
    termo já aprovado pela outra via não conta duas vezes).
    Rejeitada: registra na memória de rejeição e nunca ressuscita.
    A reivindicação (UPDATE condicional) vem antes dos efeitos, tudo numa
    transação só: decisão concorrente não aplica efeito duplicado.
    """
    ensure(db)
    tabela.ensure(db)
    schema._check_date(at_date)
    if decision not in ("aprovada", "rejeitada"):
        raise ValueError("decisão deve ser 'aprovada' ou 'rejeitada'")
    if not isinstance(decided_by, str) or not sanitize_output(decided_by, 80):
        raise ValueError("decided_by vazio")
    who = sanitize_output(decided_by, 80)
    rows = _rows(db, "SELECT * FROM ponte_hipoteses WHERE id=?",
                 (hypothesis_id,))
    if not rows:
        raise ValueError("hipótese inexistente")
    hyp = rows[0]
    _check_anchor(db, hyp["anchor_node"])
    edge_ids, terms = [], []
    with db:
        cur = db.execute(
            "UPDATE ponte_hipoteses SET status=?, decided_by=?, "
            "decided_at=? WHERE id=? AND status=?",
            (decision, who, schema.now_iso(), hypothesis_id, PENDING))
        if cur.rowcount != 1:
            raise ValueError("hipótese já decidida")
        if decision == "aprovada":
            if hyp["kind"] == "convergencia":
                terms = [hyp["term"]]
            else:
                terms = [r[0] for r in db.execute(
                    "SELECT term FROM chat_convergences WHERE table_id=? "
                    "AND round=? AND status != 'rejeitada' ORDER BY term",
                    (hyp["table_id"], hyp["round"]))]
                # Termo rejeitado pela via convergência não ressuscita
                # pela via juiz, mesmo se o status divergir.
                terms = [t for t in terms if not schema.was_rejected(
                    db, f"ponte:{hyp['table_id']}:{hyp['round']}:"
                        f"{hyp['anchor_node']}:{t}")]
            if not terms:
                raise ValueError("hipótese sem termos aprovaveis")
            source = (f"tabela {hyp['table_id']} rodada {hyp['round']} "
                      f"mentes {hyp['minds']} células {hyp['cells']} "
                      f"julgamento {hyp['judgement_id']} "
                      f"hipótese {hyp['id']} aprovada por {who}")
            for term in terms:
                if _already_counted(db, hyp, term):
                    continue  # mesma evidência já contou
                edge_ids.append(_strengthen_or_create(
                    db, hyp["anchor_node"], term, at_date, source))
            _record_decision(db, hyp["candidate_key"], "aprovado", who,
                             "hipótese da ponte aprovada")
        else:
            _record_decision(db, hyp["candidate_key"], "rejeitado", who,
                             "hipótese da ponte rejeitada")
            terms = [hyp["term"]] if hyp["kind"] == "convergencia" else []
        db.execute("UPDATE ponte_hipoteses SET edge_ids=? WHERE id=?",
                   (json.dumps(edge_ids), hypothesis_id))
        for term in terms:
            db.execute("UPDATE chat_convergences SET status=? WHERE "
                       "table_id=? AND round=? AND term=?",
                       (decision, hyp["table_id"], hyp["round"], term))
    return _rows(db, "SELECT * FROM ponte_hipoteses WHERE id=?",
                 (hypothesis_id,))[0]
