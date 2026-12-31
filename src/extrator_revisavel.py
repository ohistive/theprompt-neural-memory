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

Grounding por span exato (desenho inspirado no LangExtract do Google,
Apache-2.0; reimplementação stdlib própria, sem código copiado — ver
docs/grounding-extrator.md): cada candidato carrega `grounding` com arquivo,
linha (1-based), offsets `inicio`/`fim` em caracteres Unicode dentro da
linha crua da fonte (sem o newline, `fim` exclusivo, semântica de slicing
Python), o trecho redigido e o hash sha256 truncado (16 hex) do trecho
original. O span cobre as menções que sustentam o candidato (as duas
entidades na coocorrência; entidade e valor nos demais). A fila principal
(candidatos.json) só recebe candidato cujo grounding verifica contra a
fonte; o resto vai para candidatos_sem_grounding.json com o motivo.
Span prova origem, não verdade.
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
HASH_TRECHO_LEN = 16  # hex de sha256 (64 bits): verificação, não prova forte


def norm(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def norm_with_map(text):
    """norm() + mapa índice-normalizado -> índice-original.

    Casar entidade/status no texto normalizado (sem acento/caixa) e ainda
    assim apontar offsets exatos na linha original exige o mapa: NFKD pode
    expandir um caractere em vários. Retorna (normalizado, mapa)."""
    chars, index_map = [], []
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKD", ch.lower()):
            if not unicodedata.combining(c):
                chars.append(c)
                index_map.append(i)
    return "".join(chars), index_map


def _original_span(index_map, line, start, end):
    """Span [start, end) no texto normalizado -> span na linha original."""
    orig_start = index_map[start]
    orig_end = index_map[end - 1] + 1
    # acento decomposto na fonte ("a" + combinante): inclui o combinante
    while orig_end < len(line) and unicodedata.combining(line[orig_end]):
        orig_end += 1
    return orig_start, orig_end


def redact(text):
    text = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[e-mail redigido]", text)
    # e-mail cortado na borda do span (sem domínio completo) também não vaza
    text = re.sub(r"[\w.+-]+@[\w.-]*", "[e-mail redigido]", text)
    text = re.sub(r"\b\d{9,}\b", "[id redigido]", text)
    text = re.sub(r"\(?\d{2}\)?\s?9?\d{4}[- ]\d{4}", "[telefone redigido]", text)
    text = re.sub(r"\d{3}\.\d{3}\.\d{3}-\d{2}", "[cpf redigido]", text)
    text = re.sub(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", "[cnpj redigido]", text)
    return text.strip()[:220]


def make_grounding(arquivo, linha, line_text, inicio, fim):
    """Grounding verificável de um span da linha original.

    O que vai à fila é o trecho REDIGIDO + offsets + hash do trecho
    original: dá para verificar contra a fonte sem expor PII na fila."""
    if not (0 <= inicio < fim <= len(line_text)):
        raise ValueError(f"span inválido: [{inicio}, {fim}) em linha de "
                         f"{len(line_text)} caracteres")
    trecho_original = line_text[inicio:fim]
    return {
        "arquivo": arquivo,
        "linha": linha,
        "inicio": inicio,
        "fim": fim,
        "trecho_redigido": redact(trecho_original),
        "hash_trecho": hashlib.sha256(
            trecho_original.encode("utf-8")).hexdigest()[:HASH_TRECHO_LEN],
    }


def grounding_problem(candidate, source):
    """None se o grounding verifica contra a fonte; senão o motivo.

    `source` é o texto inteiro da fonte (str) ou suas linhas (list[str],
    sem newline, como str.splitlines()). A verificação roda sobre a fonte
    original: confere bounds, hash do trecho nos offsets e que o trecho
    redigido da fila é exatamente redact() daquele trecho."""
    g = candidate.get("grounding") if isinstance(candidate, dict) else None
    if not isinstance(g, dict):
        return "sem grounding"
    linha, inicio, fim = g.get("linha"), g.get("inicio"), g.get("fim")
    hash_trecho, trecho = g.get("hash_trecho"), g.get("trecho_redigido")
    if not all(isinstance(v, int) and not isinstance(v, bool)
               for v in (linha, inicio, fim)):
        return "grounding incompleto: linha/inicio/fim ausentes ou não inteiros"
    if not isinstance(hash_trecho, str) or len(hash_trecho) != HASH_TRECHO_LEN or \
            not re.fullmatch(r"[0-9a-f]+", hash_trecho):
        return "grounding incompleto: hash_trecho ausente ou inválido"
    if not isinstance(trecho, str):
        return "grounding incompleto: trecho_redigido ausente"
    lines = source.splitlines() if isinstance(source, str) else list(source)
    if not 1 <= linha <= len(lines):
        return "linha fora da fonte"
    line = lines[linha - 1]
    if not 0 <= inicio < fim <= len(line):
        return "span fora da linha"
    trecho_original = line[inicio:fim]
    digest = hashlib.sha256(trecho_original.encode("utf-8")).hexdigest()
    if digest[:len(hash_trecho)] != hash_trecho:
        return "hash do trecho não confere nos offsets"
    if redact(trecho_original) != trecho:
        return "trecho redigido não confere com o span"
    return None


def verify_grounding(candidate, source):
    """True só se o span do candidato é exatamente o trecho esperado."""
    return grounding_problem(candidate, source) is None


def partition_grounded(candidates, sources):
    """Separa (afirmáveis, sem_grounding) verificando cada candidato.

    `sources`: dict nome do arquivo -> texto ou linhas da fonte. Só entra
    na fila afirmável quem verifica; o resto é cópia com
    `motivo_sem_grounding`, nunca descartado em silêncio."""
    afirmaveis, sem_grounding = [], []
    for c in candidates:
        g = c.get("grounding") if isinstance(c, dict) else None
        arquivo = g.get("arquivo") if isinstance(g, dict) else None
        if not isinstance(arquivo, str) or arquivo not in sources:
            problem = "fonte do grounding não localizada"
        else:
            problem = grounding_problem(c, sources[arquivo])
        if problem is None:
            afirmaveis.append(c)
        else:
            base = c if isinstance(c, dict) else {"candidato": c}
            sem_grounding.append({**base, "motivo_sem_grounding": problem})
    return afirmaveis, sem_grounding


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


def extract_candidates(sources, entities, existing=frozenset()):
    """Função pura de extração (testável sem banco nem disco).

    `sources`: iterável de (nome_do_arquivo, linhas) com linhas cruas, sem
    newline. `entities`: dict nome_normalizado -> node_id, como devolve
    entity_dictionary(). `existing`: pares (src, dst) já no grafo, nas duas
    direções. Devolve candidatos deduplicados (primeira ocorrência define
    procedência e grounding; repetições somam `ocorrencias`)."""
    candidates = {}

    def add(kind, src, rel, dst, confidence, arquivo, line_no, line, span):
        if rel == "mentionedWith":  # simétrica: mesma ordem de candidate_key
            src, dst = sorted((src, dst))
        key = (kind, src, rel, dst)
        cid = hashlib.sha256("|".join(map(str, key)).encode()).hexdigest()[:12]
        if cid in candidates:
            candidates[cid]["ocorrencias"] += 1
            return
        candidates[cid] = {
            "id": cid, "tipo": kind, "src": src, "rel": rel, "dst": dst,
            "confianca_extracao": confidence,
            "procedencia": f"{arquivo}:{line_no}",
            "trecho": redact(line), "ocorrencias": 1, "status": "pendente",
            "grounding": make_grounding(arquivo, line_no, line, span[0], span[1]),
        }

    def cover(span_a, span_b):
        """Span que cobre as duas menções que sustentam o candidato."""
        return (min(span_a[0], span_b[0]), max(span_a[1], span_b[1]))

    for arquivo, lines in sources:
        for line_no, raw in enumerate(lines, 1):
            line = raw.strip()
            if len(line) < 25 or line.startswith("#"):
                continue
            text, index_map = norm_with_map(raw)
            found = []  # (node_id, span na linha crua), ordem do dicionário
            for name_norm, node_id in entities.items():
                if node_id in [n for n, _ in found]:
                    continue
                # fronteira de palavra: "promp" não pode casar dentro de "prompt"
                m = re.search(r"(?<![a-z0-9])" + re.escape(name_norm) +
                              r"(?![a-z0-9])", text)
                if m:
                    found.append((node_id,
                                  _original_span(index_map, raw, *m.span())))
            # coocorrência
            for i, (a, span_a) in enumerate(found[:5]):
                for b, span_b in found[i + 1:5]:
                    if (a, b) not in existing:
                        add("coocorrencia", a, "mentionedWith", b, 0.55,
                            arquivo, line_no, raw, cover(span_a, span_b))
            # data e preço e status por entidade
            dates = [(m.group(), m.span())
                     for m in re.finditer(r"\b\d{2}/\d{2}/\d{4}\b", raw)]
            prices = [(m.group(), m.span())
                      for m in re.finditer(r"R\$\s?[\d.]+(?:,\d{2})?", raw)]
            statuses = []
            for w in STATUS_WORDS:
                m = re.search(r"(?<![a-z0-9])" + re.escape(norm(w)) +
                              r"(?![a-z0-9])", text)
                if m:
                    statuses.append((w, _original_span(index_map, raw, *m.span())))
            for node_id, span_e in found[:5]:
                for date, span_v in dates[:2]:
                    add("data", node_id, "eventOn", date, 0.70,
                        arquivo, line_no, raw, cover(span_e, span_v))
                for price, span_v in prices[:2]:
                    add("preco", node_id, "pricedAs", price.replace(" ", ""),
                        0.65, arquivo, line_no, raw, cover(span_e, span_v))
                for status, span_v in statuses[:2]:
                    add("status", node_id, "statusHint", status, 0.75,
                        arquivo, line_no, raw, cover(span_e, span_v))
            # entidade nova proposta
            for pattern, klass in NEW_ENTITY_PATTERNS:
                m = re.search(pattern, raw)
                if m and norm(pattern.split("|")[0]) not in entities:
                    add("entidade_nova", pattern.split("|")[0], "proposedClass",
                        klass, 0.60, arquivo, line_no, raw, m.span())

    return list(candidates.values())


def main():
    con = sqlite3.connect(LAB / "memoria_derivada.db")
    entities = entity_dictionary(con)
    existing = {(s, d) for s, d in con.execute("SELECT src, dst FROM edges")}
    existing |= {(d, s) for s, d in list(existing)}

    sources = [(source.name,
                source.read_text(encoding="utf-8").splitlines())
               for source in SOURCES]
    candidates = extract_candidates(sources, entities, existing)

    mantidos, suprimidos = filter_rejected(candidates, con)
    if suprimidos:
        print(f"Suprimidos por rejeição anterior: {suprimidos}")
    # fila principal só com grounding verificável contra a fonte
    afirmaveis, sem_grounding = partition_grounded(
        mantidos, {nome: linhas for nome, linhas in sources})
    if sem_grounding:
        print(f"Sem grounding verificável (fora da fila): {len(sem_grounding)}")
    (LAB / "candidatos_sem_grounding.json").write_text(
        json.dumps(sem_grounding, ensure_ascii=False, indent=2),
        encoding="utf-8")
    for c in afirmaveis:
        c["candidate_key"] = candidate_key(c)
    queue = sorted(afirmaveis,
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
