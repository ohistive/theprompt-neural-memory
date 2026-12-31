#!/usr/bin/env python3
"""
Extrator revisável da Memória Neural.

Lê as fontes da memória real (somente leitura), propõe fatos candidatos com
confiança e procedência (arquivo:linha) e grava a fila de revisão.
NADA entra no grafo aqui: candidato só vira fato após decisão registrada
em revisao.json e aplicada por aplicar_revisao.py.

Tipos de candidato:
- coocorrência de entidades conhecidas no mesmo item (conf. 0,55)
- entidade + data (conf. 0,70)
- entidade + preço em R$ (conf. 0,65)
- entidade + palavra de status (conf. 0,75)
- entidade nova proposta por padrão nomeado (conf. 0,60)
Trechos são redigidos: e-mails e identificadores longos nunca vão à fila.
"""
import hashlib
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

HOME = Path.home()
LAB = HOME / "workspace/memoria-neural-lab"
SOURCES = [HOME / "MEMORY.md"] + sorted((HOME / "memory/topics").glob("*.md"))
STATUS_WORDS = ["entregue e não lida", "entregue", "sem resposta", "pendente",
                "aguardando", "aprovado", "aprovada", "reprovado", "reprovada",
                "não confirmado", "não lida", "bloqueado", "travado"]
NEW_ENTITY_PATTERNS = []  # descoberta de entidades: ver ROADMAP


def norm(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def redact(text):
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[e-mail redigido]", text)
    text = re.sub(r"\b\d{9,}\b", "[id redigido]", text)
    text = re.sub(r"\(?\d{2}\)?\s?9?\d{4}[- ]\d{4}", "[telefone redigido]", text)
    text = re.sub(r"\d{3}\.\d{3}\.\d{3}-\d{2}", "[cpf redigido]", text)
    text = re.sub(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", "[cnpj redigido]", text)
    return text.strip()[:220]


def entity_dictionary(con):
    entities = {}
    for node_id, label, aliases in con.execute("SELECT id, label, aliases FROM nodes"):
        names = [label] + [a.strip() for a in (aliases or "").split("|") if a.strip()]
        for name in names:
            clean = re.sub(r"\(.*?\)", "", name).strip()
            if len(clean) >= 2:
                entities[norm(clean)] = node_id
    return entities


def candidate_key(c):
    """Chave estável do candidato, mesma do review_decisions."""
    src, dst = c['src'], c['dst']
    if c['rel'] == 'mentionedWith':  # simétrica: ordem canônica
        src, dst = sorted((src, dst))
    return f"extrator:{c['tipo']}:{src}:{c['rel']}:{dst}"


def filter_rejected(candidates, con):
    """Memória de rejeição: candidato rejeitado não volta para a fila.

    Consulta review_decisions (schema unificado) quando a tabela existe;
    sem ela, devolve a fila intacta. Retorna (mantidos, suprimidos)."""
    has = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='review_decisions'").fetchone()
    if not has:
        return candidates, 0
    rejected = {r[0] for r in con.execute(
        "SELECT candidate_key FROM review_decisions "
        "WHERE decision IN ('rejeitado','aprovado')")}
    kept = [c for c in candidates if candidate_key(c) not in rejected]
    return kept, len(candidates) - len(kept)


def main():
    con = sqlite3.connect(LAB / "memoria_derivada.db")
    entities = entity_dictionary(con)
    existing = {(s, d) for s, d in con.execute("SELECT src, dst FROM edges")}
    existing |= {(d, s) for s, d in list(existing)}

    candidates = {}

    def add(kind, src, rel, dst, confidence, source, line_no, excerpt):
        key = (kind, src, rel, dst)
        cid = hashlib.sha256("|".join(map(str, key)).encode()).hexdigest()[:12]
        if cid in candidates:
            candidates[cid]["ocorrencias"] += 1
            return
        candidates[cid] = {
            "id": cid, "tipo": kind, "src": src, "rel": rel, "dst": dst,
            "confianca_extracao": confidence,
            "procedencia": f"{source.name}:{line_no}",
            "trecho": redact(excerpt), "ocorrencias": 1, "status": "pendente",
        }

    for source in SOURCES:
        for line_no, raw in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
            line = raw.strip()
            if len(line) < 25 or line.startswith("#"):
                continue
            text = norm(line)
            found = []
            for name_norm, node_id in entities.items():
                # fronteira de palavra: "promp" não pode casar dentro de "prompt"
                if re.search(r"(?<![a-z0-9])" + re.escape(name_norm) + r"(?![a-z0-9])", text) \
                        and node_id not in found:
                    found.append(node_id)
            # coocorrência
            for i, a in enumerate(found[:5]):
                for b in found[i + 1:5]:
                    if (a, b) not in existing:
                        add("coocorrencia", a, "mentionedWith", b, 0.55, source, line_no, line)
            # data e preço e status por entidade
            dates = re.findall(r"\b\d{2}/\d{2}/\d{4}\b", line)
            prices = re.findall(r"R\$\s?[\d.]+(?:,\d{2})?", line)
            statuses = [w for w in STATUS_WORDS
                        if re.search(r"(?<![a-z0-9])" + re.escape(norm(w)) + r"(?![a-z0-9])", text)]
            for node_id in found[:5]:
                for date in dates[:2]:
                    add("data", node_id, "eventOn", date, 0.70, source, line_no, line)
                for price in prices[:2]:
                    add("preco", node_id, "pricedAs", price.replace(" ", ""), 0.65,
                        source, line_no, line)
                for status in statuses[:2]:
                    add("status", node_id, "statusHint", status, 0.75, source, line_no, line)
            # entidade nova proposta
            for pattern, klass in NEW_ENTITY_PATTERNS:
                if re.search(pattern, line) and norm(pattern.split("|")[0]) not in entities:
                    add("entidade_nova", pattern.split("|")[0], "proposedClass", klass,
                        0.60, source, line_no, line)

    mantidos, suprimidos = filter_rejected(list(candidates.values()), con)
    if suprimidos:
        print(f"Suprimidos por rejeição anterior: {suprimidos}")
    for c in mantidos:
        c["candidate_key"] = candidate_key(c)
    queue = sorted(mantidos,
                   key=lambda c: (-c["confianca_extracao"], -c["ocorrencias"]))
    (LAB / "candidatos.json").write_text(
        json.dumps(queue, ensure_ascii=False, indent=2), encoding="utf-8")

    by_type = {}
    for c in queue:
        by_type[c["tipo"]] = by_type.get(c["tipo"], 0) + 1
    print(f"Candidatos gerados: {len(queue)} | por tipo: {by_type}")
    print("\nTop 25 da fila (confiança, ocorrências):")
    for c in queue[:25]:
        print(f"  [{c['id']}] {c['tipo']} {c['src']} -{c['rel']}-> {c['dst']} "
              f"(conf {c['confianca_extracao']}, x{c['ocorrencias']}, {c['procedencia']})")
    print("\nFila completa em candidatos.json — nada entrou no grafo ainda.")


if __name__ == "__main__":
    main()
