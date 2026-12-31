"""Pensamentos que falam: prompts efetivos dentro da memória.

Ideia de Steven Robert (30/12/2026): um pensamento fala com outro e o outro
reflete. Nesta v0 determinística e custo zero, sem LLM:

- cada nó ou classe pode guardar um prompt-template versionado — a pergunta
  que aquele pensamento faz ao vizinho;
- pensamento ativado fala só por sinapse afirmável (confiança >= 0,8 e
  vigente na data), preenchendo o template com fato e evidência;
- o vizinho reflete listando as próprias relações afirmáveis;
- quando a reflexão revela um par a dois saltos sem ligação direta, nasce
  hipótese candidata na mesma governança do sono: confiança baixa,
  aguardando aprovação humana, nunca fato automático;
- aprovação/rejeição humana da hipótese calibra a efetividade do prompt que
  a gerou, uma única vez por hipótese.

Segurança: prompt guardado na memória é DADO, nunca instrução executável.
O texto é sanitizado, limitado e renderizado por substituição manual de
placeholders conhecidos — nada aqui executa, avalia ou obedece texto vindo
da memória como comando.
"""
import hashlib
import math
import re

import modelo
import schema
import sono

MAX_TEMPLATE_CHARS = 500
MAX_TEXT_CHARS = 1000
MAX_ROUNDS = 5
MAX_NEIGHBORS = 20
MAX_DIALOGUES = 200
ALLOWED_PLACEHOLDERS = {"speaker", "listener", "fact", "evidence", "relation"}
DEFAULT_TEMPLATE = (
    "{speaker} pergunta a {listener}: o que você reflete a partir de "
    "{fact}? Evidência: {evidence}"
)

DDL = """
CREATE TABLE IF NOT EXISTS thought_prompts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_type TEXT NOT NULL CHECK (scope_type IN ('node','class')),
    scope_key TEXT NOT NULL,
    version INTEGER NOT NULL,
    template TEXT NOT NULL,
    effectiveness REAL NOT NULL DEFAULT 0.5
        CHECK (effectiveness >= 0 AND effectiveness <= 1),
    uses INTEGER NOT NULL DEFAULT 0,
    approved INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    created_at TEXT NOT NULL,
    UNIQUE(scope_type, scope_key, version)
);
CREATE TABLE IF NOT EXISTS thought_dialogues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dialogue_key TEXT NOT NULL UNIQUE,
    at_date TEXT NOT NULL,
    seed_node TEXT NOT NULL REFERENCES nodes(id),
    speaker_node TEXT NOT NULL REFERENCES nodes(id),
    listener_node TEXT NOT NULL REFERENCES nodes(id),
    prompt_id INTEGER NOT NULL REFERENCES thought_prompts(id),
    prompt_version INTEGER NOT NULL,
    edge_id INTEGER NOT NULL REFERENCES edges(edge_id),
    round INTEGER NOT NULL,
    question TEXT NOT NULL,
    reflection TEXT NOT NULL,
    evidence TEXT NOT NULL DEFAULT '',
    hypothesis_id INTEGER REFERENCES hypotheses(id),
    model_name TEXT NOT NULL DEFAULT 'template',
    reflection_status TEXT NOT NULL DEFAULT 'template determinístico'
        CHECK (reflection_status IN ('template determinístico',
            'candidata aguardando aprovação humana','aprovada','rejeitada')),
    context_facts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS thought_dialogue_hypotheses (
    dialogue_id INTEGER NOT NULL REFERENCES thought_dialogues(id),
    hypothesis_id INTEGER NOT NULL REFERENCES hypotheses(id),
    PRIMARY KEY (dialogue_id, hypothesis_id)
);
CREATE TABLE IF NOT EXISTS thought_feedback (
    hypothesis_id INTEGER NOT NULL REFERENCES hypotheses(id),
    prompt_id INTEGER NOT NULL REFERENCES thought_prompts(id),
    decision TEXT NOT NULL CHECK (decision IN ('aprovada','rejeitada')),
    decided_by TEXT NOT NULL,
    decided_at TEXT NOT NULL,
    PRIMARY KEY (hypothesis_id, prompt_id)
);
"""


def ensure(db):
    sono.ensure(db)  # hypotheses: mesma governança do sono
    db.executescript(DDL)
    # Migração aditiva para bancos anteriores ao modelo plugável.
    cols = {r[1] for r in db.execute("PRAGMA table_info(thought_dialogues)")}
    for col, ddl in (
            ("model_name", "TEXT NOT NULL DEFAULT 'template'"),
            ("reflection_status",
             "TEXT NOT NULL DEFAULT 'template determinístico'"),
            ("context_facts", "INTEGER NOT NULL DEFAULT 0")):
        if col not in cols:
            db.execute(f"ALTER TABLE thought_dialogues ADD COLUMN {col} {ddl}")


def sanitize_text(text, limit=MAX_TEXT_CHARS):
    """Texto da memória é dado: remove controles, colapsa espaços e limita."""
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", " ", str(text or "")[:limit * 4])
    text = re.sub(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def sanitize_template(template):
    template = sanitize_text(template, MAX_TEMPLATE_CHARS)
    if not template:
        raise ValueError("template vazio")

    def keep_known(match):
        name = match.group(1)
        # Placeholder desconhecido vira texto literal entre colchetes:
        # nunca é avaliado, formatado por atributo nem executado.
        return "{" + name + "}" if name in ALLOWED_PLACEHOLDERS \
            else "[" + name + "]"

    return re.sub(r"\{([^{}]+)\}", keep_known, template)


def register_prompt(db, template, node_id=None, node_class=None):
    """Registra nova versão do prompt de um nó ou de uma classe."""
    ensure(db)
    if bool(node_id) == bool(node_class):
        raise ValueError("informe exatamente node_id ou node_class")
    scope_type = "node" if node_id else "class"
    scope_key = sanitize_text(node_id or node_class, 200)
    clean = sanitize_template(template)
    with db:
        row = db.execute(
            "SELECT COALESCE(MAX(version),0)+1 AS v FROM thought_prompts "
            "WHERE scope_type=? AND scope_key=?",
            (scope_type, scope_key)).fetchone()
        db.execute(
            "UPDATE thought_prompts SET active=0 "
            "WHERE scope_type=? AND scope_key=?", (scope_type, scope_key))
        cur = db.execute(
            "INSERT INTO thought_prompts(scope_type,scope_key,version,"
            "template,created_at) VALUES (?,?,?,?,?)",
            (scope_type, scope_key, row["v"], clean, schema.now_iso()))
    return cur.lastrowid


def _prompt_for(db, node):
    """Prompt do nó vence o da classe; sem nenhum, nasce o padrão da classe."""
    for scope_type, scope_key in (("node", node["id"]),
                                  ("class", node["class"])):
        row = db.execute(
            "SELECT * FROM thought_prompts WHERE scope_type=? "
            "AND scope_key=? AND active=1 ORDER BY version DESC LIMIT 1",
            (scope_type, scope_key)).fetchone()
        if row:
            return row
    prompt_id = register_prompt(db, DEFAULT_TEMPLATE,
                                node_class=node["class"])
    return db.execute("SELECT * FROM thought_prompts WHERE id=?",
                      (prompt_id,)).fetchone()


def _render(template, values):
    """Substituição manual só de placeholders conhecidos. Sem str.format:
    texto da memória nunca vira código, atributo ou comando."""
    # Passagem única: placeholder vindo dos dados nunca é reexpandido.
    pattern = re.compile(r"\{(" + "|".join(sorted(ALLOWED_PLACEHOLDERS)) + r")\}")
    out = pattern.sub(
        lambda m: sanitize_text(values.get(m.group(1), ""), 300), template)
    return sanitize_text(out, MAX_TEXT_CHARS)


def _evidence_for(db, edge):
    parts = []
    if edge["source"]:
        parts.append(edge["source"])
    for row in db.execute(
            "SELECT source, excerpt FROM evidence WHERE edge_id=? "
            "ORDER BY id LIMIT 3", (edge["edge_id"],)):
        parts.append(row["source"] +
                     (": " + row["excerpt"] if row["excerpt"] else ""))
    return sanitize_text("; ".join(parts) or "sem evidência registrada", 500)


def dialogue(db, seeds, at_date, rounds=2, max_neighbors=5,
             max_dialogues=50, model=None,
             max_context_facts=modelo.MAX_CONTEXT_FACTS,
             max_context_chars=modelo.MAX_CONTEXT_CHARS):
    """Rodadas de conversa interna entre pensamentos afirmáveis.

    Determinístico, com tetos duros contra explosão. Retorna só diálogos
    novos: repetir a mesma rodada na mesma data é idempotente.
    """
    ensure(db)
    schema._check_date(at_date)
    if model is not None and not callable(getattr(model, "reflect", None)):
        raise ValueError("model deve implementar ModelAdapter.reflect")
    rounds = max(0, min(int(rounds), MAX_ROUNDS))
    max_neighbors = max(0, min(int(max_neighbors), MAX_NEIGHBORS))
    max_dialogues = max(0, min(int(max_dialogues), MAX_DIALOGUES))
    nodes = {r["id"]: r for r in db.execute("SELECT * FROM nodes")}
    edges = schema.asserted_edges(db, at_date)  # baixa confiança não fala
    adjacency, direct, degree = {}, set(), {}
    for e in edges:
        adjacency.setdefault(e["src"], []).append((e["dst"], e))
        adjacency.setdefault(e["dst"], []).append((e["src"], e))
        direct.add(frozenset((e["src"], e["dst"])))
        degree[e["src"]] = degree.get(e["src"], 0) + 1
        degree[e["dst"]] = degree.get(e["dst"], 0) + 1
    for neighbours in adjacency.values():
        neighbours.sort(key=lambda t: (-t[1]["weight"], t[0]))

    created, hypotheses = [], []
    spoken = set()  # par (speaker, listener, edge) fala uma vez por chamada
    frontier = sorted({s for s in seeds if s in nodes})
    seed_of = {s: s for s in frontier}
    for round_no in range(1, rounds + 1):
        next_frontier = {}
        for speaker_id in frontier:
            speaker = nodes[speaker_id]
            prompt = _prompt_for(db, speaker)
            for listener_id, edge in adjacency.get(speaker_id,
                                                   [])[:max_neighbors]:
                pair = (speaker_id, listener_id, edge["edge_id"])
                if pair in spoken:
                    continue
                spoken.add(pair)
                if len(created) >= max_dialogues:
                    break
                listener = nodes[listener_id]
                fact = (f"{edge['src']} -{edge['rel']}-> {edge['dst']} "
                        f"(peso {edge['weight']:.2f}, confiança "
                        f"{edge['confidence']:.2f})")
                evidence = _evidence_for(db, edge)
                question = _render(prompt["template"], {
                    "speaker": speaker["label"],
                    "listener": listener["label"],
                    "fact": fact, "evidence": evidence,
                    "relation": edge["rel"]})
                # Idempotência antes do modelo: diálogo já registrado não
                # rechama o córtex (nem paga de novo), mesmo se o modelo
                # for estocástico.
                key_src = "|".join([at_date, seed_of[speaker_id], speaker_id,
                                    listener_id, str(edge["edge_id"]),
                                    str(prompt["id"]),
                                    str(prompt["version"]), str(round_no),
                                    question])
                dialogue_key = hashlib.sha256(
                    key_src.encode("utf-8")).hexdigest()
                if db.execute("SELECT 1 FROM thought_dialogues "
                              "WHERE dialogue_key=?",
                              (dialogue_key,)).fetchone():
                    next_frontier.setdefault(listener_id,
                                             seed_of[speaker_id])
                    continue
                # O vizinho reflete com as próprias relações afirmáveis.
                reflections, convergences = [], []
                for other_id, other_edge in adjacency.get(
                        listener_id, [])[:max_neighbors + 1]:
                    if other_id == speaker_id:
                        continue
                    reflections.append(
                        f"{other_edge['src']} -{other_edge['rel']}-> "
                        f"{other_edge['dst']}")
                    if frozenset((speaker_id, other_id)) not in direct:
                        convergences.append((other_id, other_edge))
                reflections = reflections[:max_neighbors]
                convergences = convergences[:max_neighbors]
                template_reflection = sanitize_text(
                    f"{listener['label']} reflete: " +
                    ("; ".join(reflections) if reflections
                     else "sem outras relações afirmáveis"))
                # Modelo plugável: córtex emprestado reflete sobre o
                # subgrafo afirmável; sem modelo, template idêntico.
                reflection, model_name = template_reflection, "template"
                reflection_status = "template determinístico"
                context_facts = 0
                if model is not None and not isinstance(
                        model, modelo.TemplateModel):
                    facts = [{"fact": fact, "evidence": evidence,
                              "confidence": edge["confidence"]}]
                    for other_id, other_edge in adjacency.get(
                            listener_id, [])[:max_neighbors + 1]:
                        if other_id == speaker_id:
                            continue
                        facts.append({
                            "fact": (f"{other_edge['src']} "
                                     f"-{other_edge['rel']}-> "
                                     f"{other_edge['dst']}"),
                            "evidence": _evidence_for(db, other_edge),
                            "confidence": other_edge["confidence"]})
                    context = modelo.build_context(
                        question, facts, max_context_facts,
                        max_context_chars)
                    context_facts = len(context["facts"])
                    try:
                        raw = model.reflect(context["prompt"], context)
                        cleaned = modelo.sanitize_output(raw)
                    except Exception:
                        cleaned = ""
                    if cleaned:
                        # Saída do modelo é dado candidato, nunca fato.
                        reflection = sanitize_text(
                            f"{sanitize_text(listener['label'], 80)} "
                            "reflete (modelo): " + cleaned)
                        model_name = sanitize_text(
                            getattr(model, "name", "modelo"), 100) \
                            or "modelo"
                        if model_name.startswith("template"):
                            # Adaptador não se passa por template interno.
                            model_name = "externo:" + model_name
                        reflection_status = \
                            "candidata aguardando aprovação humana"
                    else:
                        model_name = "template (fallback: modelo sem saída)"
                        context_facts = 0
                with db:
                    cur = db.execute(
                        "INSERT OR IGNORE INTO thought_dialogues"
                        "(dialogue_key,at_date,seed_node,speaker_node,"
                        "listener_node,prompt_id,prompt_version,edge_id,"
                        "round,question,reflection,evidence,model_name,"
                        "reflection_status,context_facts,created_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (dialogue_key, at_date, seed_of[speaker_id],
                         speaker_id, listener_id, prompt["id"],
                         prompt["version"], edge["edge_id"], round_no,
                         question, reflection, evidence, model_name,
                         reflection_status, context_facts,
                         schema.now_iso()))
                    if not cur.rowcount:
                        # Idempotente, mas a fronteira avança: rodar depois
                        # com mais rounds alcança as rodadas seguintes.
                        next_frontier.setdefault(listener_id,
                                                 seed_of[speaker_id])
                        continue
                    dialogue_id = cur.lastrowid
                    db.execute(
                        "UPDATE thought_prompts SET uses=uses+1 WHERE id=?",
                        (prompt["id"],))
                    # Convergência: par a dois saltos sem ligação direta
                    # vira hipótese candidata, nunca fato.
                    for other_id, other_edge in convergences:
                        a, b = sorted((speaker_id, other_id))
                        score = (edge["weight"] * other_edge["weight"] /
                                 math.log(2 + degree.get(listener_id, 0)))
                        hcur = db.execute(
                            "INSERT OR IGNORE INTO hypotheses"
                            "(node_a,node_b,bridge,score,evidence,created_at)"
                            " VALUES (?,?,?,?,?,?)",
                            (a, b, listener_id, round(score, 4),
                             sanitize_text(
                                 f"diálogo {speaker_id}->{listener_id}: "
                                 f"{fact} ; {other_edge['src']} "
                                 f"-{other_edge['rel']}-> "
                                 f"{other_edge['dst']}", 500),
                             schema.now_iso()))
                        if hcur.rowcount:
                            hrow = db.execute(
                                "SELECT id FROM hypotheses WHERE node_a=? "
                                "AND node_b=? AND bridge=?",
                                (a, b, listener_id)).fetchone()
                            # Junção N:M: um diálogo pode gerar várias
                            # hipóteses e todas calibram o prompt. Hipótese
                            # pré-existente não dá crédito a este diálogo.
                            db.execute(
                                "INSERT OR IGNORE INTO "
                                "thought_dialogue_hypotheses VALUES (?,?)",
                                (dialogue_id, hrow["id"]))
                            db.execute(
                                "UPDATE thought_dialogues "
                                "SET hypothesis_id=? WHERE id=?",
                                (hrow["id"], dialogue_id))
                            hypotheses.append({
                                "id": hrow["id"], "node_a": a, "node_b": b,
                                "bridge": listener_id,
                                "score": round(score, 4)})
                created.append({
                    "id": dialogue_id, "round": round_no,
                    "speaker": speaker_id, "listener": listener_id,
                    "prompt_id": prompt["id"],
                    "prompt_version": prompt["version"],
                    "question": question, "reflection": reflection,
                    "evidence": evidence, "model": model_name,
                    "reflection_status": reflection_status,
                    "context_facts": context_facts})
                next_frontier.setdefault(listener_id,
                                         seed_of[speaker_id])
            if len(created) >= max_dialogues:
                break
        frontier = sorted(next_frontier)
        seed_of.update(next_frontier)
        if not frontier or len(created) >= max_dialogues:
            break
    return {"dialogos": created, "hipoteses": hypotheses}


def decide_hypothesis(db, hypothesis_id, decision, decided_by):
    """Decisão humana calibra o prompt que gerou a hipótese, uma vez só."""
    ensure(db)
    if decision not in ("aprovada", "rejeitada"):
        raise ValueError("decision deve ser 'aprovada' ou 'rejeitada'")
    hyp = db.execute("SELECT * FROM hypotheses WHERE id=?",
                     (hypothesis_id,)).fetchone()
    if hyp is None:
        raise ValueError("hipótese inexistente")
    if not sanitize_text(decided_by, 100):
        raise ValueError("decided_by vazio: aprovação exige quem decidiu")
    if hyp["status"] in ("aprovada", "rejeitada"):
        if hyp["status"] != decision:
            raise ValueError("hipótese já decidida: decisão conflitante")
        return {"hypothesis_id": hypothesis_id, "status": decision,
                "prompts_calibrados": []}  # repetir não duplica auditoria
    prompt_ids = [r["prompt_id"] for r in db.execute(
        "SELECT DISTINCT d.prompt_id FROM thought_dialogues d "
        "JOIN thought_dialogue_hypotheses j ON j.dialogue_id=d.id "
        "WHERE j.hypothesis_id=?", (hypothesis_id,))]
    calibrated = []
    with db:
        db.execute("UPDATE hypotheses SET status=? WHERE id=?",
                   (decision, hypothesis_id))
        for prompt_id in prompt_ids:
            cur = db.execute(
                "INSERT OR IGNORE INTO thought_feedback"
                "(hypothesis_id,prompt_id,decision,decided_by,decided_at) "
                "VALUES (?,?,?,?,?)",
                (hypothesis_id, prompt_id, decision,
                 sanitize_text(decided_by, 100), schema.now_iso()))
            if not cur.rowcount:
                continue  # feedback repetido não calibra duas vezes
            row = db.execute(
                "SELECT effectiveness FROM thought_prompts WHERE id=?",
                (prompt_id,)).fetchone()
            eff = row["effectiveness"]
            if decision == "aprovada":
                eff = eff + 0.1 * (1 - eff)
                db.execute(
                    "UPDATE thought_prompts SET effectiveness=?,"
                    "approved=approved+1 WHERE id=?", (eff, prompt_id))
            else:
                eff = eff - 0.1 * eff
                db.execute(
                    "UPDATE thought_prompts SET effectiveness=?,"
                    "rejected=rejected+1 WHERE id=?", (eff, prompt_id))
            calibrated.append({"prompt_id": prompt_id,
                               "effectiveness": round(eff, 4)})
        db.execute(
            "INSERT INTO review_decisions(candidate_key,decision,reason,"
            "decided_by,decided_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(candidate_key) DO UPDATE SET "
            "decision=excluded.decision, reason=excluded.reason, "
            "decided_by=excluded.decided_by, decided_at=excluded.decided_at",
            (f"hipotese:{hyp['node_a']}|{hyp['node_b']}|{hyp['bridge']}",
             "aprovado" if decision == "aprovada" else "rejeitado",
             "decisão sobre hipótese de diálogo interno",
             sanitize_text(decided_by, 100), schema.now_iso()))
    return {"hypothesis_id": hypothesis_id, "status": decision,
            "prompts_calibrados": calibrated}


def decide_reflection(db, dialogue_id, decision, decided_by):
    """Decisão humana sobre reflexão candidata de modelo. Uma vez só:
    repetir a mesma decisão é idempotente, conflitante é recusada."""
    ensure(db)
    if decision not in ("aprovada", "rejeitada"):
        raise ValueError("decision deve ser 'aprovada' ou 'rejeitada'")
    if not sanitize_text(decided_by, 100):
        raise ValueError("decided_by vazio: aprovação exige quem decidiu")
    row = db.execute("SELECT reflection_status FROM thought_dialogues "
                     "WHERE id=?", (dialogue_id,)).fetchone()
    if row is None:
        raise ValueError("diálogo inexistente")
    status = row["reflection_status"]
    if status in ("aprovada", "rejeitada"):
        if status != decision:
            raise ValueError("reflexão já decidida: decisão conflitante")
        return {"dialogue_id": dialogue_id, "status": decision}
    if status != "candidata aguardando aprovação humana":
        raise ValueError("reflexão de template não precisa de decisão")
    with db:
        db.execute("UPDATE thought_dialogues SET reflection_status=? "
                   "WHERE id=? AND reflection_status="
                   "'candidata aguardando aprovação humana'",
                   (decision, dialogue_id))
        schema.decide(db, f"reflexao:{dialogue_id}",
                      "aprovado" if decision == "aprovada" else "rejeitado",
                      sanitize_text(decided_by, 100),
                      "decisão sobre reflexão candidata de modelo")
    return {"dialogue_id": dialogue_id, "status": decision}
