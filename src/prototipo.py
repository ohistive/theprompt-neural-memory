#!/usr/bin/env python3
"""
Memória Neural ThePrompt — prova de laboratório v0 (dados 100% sintéticos).

Ideia: nó = neurônio (entidade tipada); aresta = sinapse (relação tipada com
peso, confiança, validade temporal e procedência). Sobre o grafo rodam quatro
mecanismos inspirados em cérebro, todos auditáveis em SQL/Python stdlib:

1. Ativação propagada  — lembrar por associação, não só por palavra-chave.
2. Reforço hebbiano    — sinapse usada junto fica mais forte.
3. Decaimento          — sinapse sem uso enfraquece; fato não é apagado.
4. Consolidação        — episódios repetidos viram candidato a regra ("sono").
5. Tempo bitemporal    — valid_from/valid_to + recorded_at; contradição encerra.
6. Inferência rotulada — transitiva/inversa marcada como DERIVADA, nunca fato.
"""
import sqlite3
from collections import defaultdict
from datetime import date

DB = ":memory:"


def build():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        CREATE TABLE nodes (
            id TEXT PRIMARY KEY, label TEXT, class TEXT
        );
        CREATE TABLE edges (
            id INTEGER PRIMARY KEY,
            src TEXT, rel TEXT, dst TEXT,
            weight REAL, confidence REAL,
            valid_from TEXT, valid_to TEXT, recorded_at TEXT,
            provenance TEXT, derived INTEGER DEFAULT 0
        );
        CREATE TABLE events (
            id INTEGER PRIMARY KEY, day TEXT, pattern TEXT, detail TEXT
        );
        """
    )
    nodes = [
        ("fundadora", "Fundadora Exemplo", "Person"),
        ("empresa", "Empresa Exemplo", "Organization"),
        ("hub", "Hub/SaaS ThePrompt", "Project"),
        ("piloto", "Piloto B2B 14 dias", "Project"),
        ("sistema", "Sistema Exemplo", "Project"),
        ("dot", "Dot", "AIAgent"),
        ("muse", "Muse", "AIAgent"),
        ("sqlite", "SQLite", "Tool"),
        ("whatsapp", "WhatsApp Business", "Tool"),
        ("numero", "Número oficial confirmado", "Requirement"),
        ("falha_home", "Home genérica reprovada", "Failure"),
        ("regra_ref", "Reference-first + QA independente", "Rule"),
        ("clinica_a", "Clínica A (sintética)", "Organization"),
        ("preco_997", "Piloto R$ 997 (3 primeiros)", "Offer"),
        ("preco_1497", "Piloto R$ 1.497", "Offer"),
        ("memoria_neural", "Memória Neural (lab)", "Project"),
    ]
    con.executemany("INSERT INTO nodes VALUES (?,?,?)", nodes)

    # src, rel, dst, weight, confidence, valid_from, valid_to, recorded_at, provenance
    edges = [
        ("fundadora", "founded", "empresa", 1.0, 1.0, "2025-12-03", None, "2026-12-23", "sintético"),
        ("empresa", "worksOn", "hub", 0.95, 1.0, "2025-12-03", None, "2026-12-23", "sintético"),
        ("empresa", "worksOn", "piloto", 0.95, 1.0, "2026-12-26", None, "2026-12-26", "sintético"),
        ("fundadora", "worksOn", "sistema", 0.9, 1.0, "2026-12-26", None, "2026-12-26", "sintético"),
        ("dot", "assistantOf", "sistema", 0.9, 1.0, "2026-12-26", None, "2026-12-26", "sintético"),
        ("muse", "assistantOf", "fundadora", 0.95, 1.0, "2026-12-23", None, "2026-12-23", "sintético"),
        ("piloto", "dependsOn", "whatsapp", 0.9, 0.95, "2026-12-26", None, "2026-12-26", "sintético"),
        ("whatsapp", "dependsOn", "numero", 0.85, 0.95, "2026-12-26", None, "2026-12-26", "sintético"),
        ("falha_home", "causedBy", "hub", 0.7, 0.8, "2026-12-29", None, "2026-12-29", "sintético"),
        ("falha_home", "preventedBy", "regra_ref", 0.95, 0.9, "2026-12-29", None, "2026-12-29", "sintético"),
        ("regra_ref", "appliesTo", "hub", 0.9, 0.95, "2026-12-29", None, "2026-12-29", "sintético"),
        ("clinica_a", "evaluates", "piloto", 0.8, 0.9, "2026-12-29", None, "2026-12-29", "sintético"),
        ("memoria_neural", "uses", "sqlite", 0.9, 1.0, "2026-12-30", None, "2026-12-30", "sintético"),
        ("memoria_neural", "partOf", "sistema", 0.8, 0.85, "2026-12-30", None, "2026-12-30", "sintético"),
        # Tempo: oferta promocional encerra, oferta cheia assume. Nada é apagado.
        ("piloto", "pricedAs", "preco_997", 0.9, 1.0, "2026-12-26", "2027-01-10", "2026-12-26", "sintético"),
        ("piloto", "pricedAs", "preco_1497", 0.9, 1.0, "2027-01-11", None, "2026-12-26", "sintético"),
    ]
    con.executemany(
        "INSERT INTO edges (src,rel,dst,weight,confidence,valid_from,valid_to,recorded_at,provenance)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        edges,
    )
    events = [
        ("2026-12-27", "entrega_generica", "peça visual sem referência aplicada (sintético)"),
        ("2026-12-28", "entrega_generica", "post básico reprovado (sintético)"),
        ("2026-12-29", "entrega_generica", "home v6/v7 reprovada (sintético)"),
        ("2026-12-29", "silencio_clinica", "sem resposta à etapa 2 (sintético)"),
    ]
    con.executemany("INSERT INTO events (day,pattern,detail) VALUES (?,?,?)", events)
    con.commit()
    return con


def label(con, node_id):
    return con.execute("SELECT label FROM nodes WHERE id=?", (node_id,)).fetchone()[0]


def activation(con, seed, hops=3, decay=0.65, at="2026-12-30"):
    """Propagação de ativação: lembrar por associação ponderada."""
    scores = {seed: 1.0}
    frontier = {seed: 1.0}
    for _ in range(hops):
        nxt = defaultdict(float)
        for node, act in frontier.items():
            rows = con.execute(
                """SELECT src, dst, weight, confidence FROM edges
                   WHERE (src=? OR dst=?)
                     AND (valid_from IS NULL OR valid_from<=?)
                     AND (valid_to IS NULL OR valid_to>=?)""",
                (node, node, at, at),
            ).fetchall()
            for r in rows:
                other = r["dst"] if r["src"] == node else r["src"]
                direction = 1.0 if r["src"] == node else 0.8  # inversa ativa menos
                gain = act * r["weight"] * r["confidence"] * decay * direction
                if gain > 0.02:
                    nxt[other] = max(nxt[other], gain)
        for node, gain in nxt.items():
            if gain > scores.get(node, 0):
                scores[node] = gain
        frontier = dict(nxt)
        if not frontier:
            break
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    return [(label(con, n), round(s, 3)) for n, s in ranked if n != seed]


def price_at(con, day):
    row = con.execute(
        """SELECT dst FROM edges WHERE src='piloto' AND rel='pricedAs'
           AND valid_from<=? AND (valid_to IS NULL OR valid_to>=?)""",
        (day, day),
    ).fetchone()
    return label(con, row[0]) if row else None


def transitive(con, src, rel):
    """Inferência transitiva via CTE recursiva, sempre rotulada DERIVADA."""
    rows = con.execute(
        """WITH RECURSIVE reach(node, depth) AS (
               SELECT dst, 1 FROM edges WHERE src=? AND rel=?
               UNION ALL
               SELECT e.dst, r.depth+1 FROM edges e JOIN reach r ON e.src=r.node
               WHERE e.rel=?
           ) SELECT node, MIN(depth) d FROM reach GROUP BY node ORDER BY d""",
        (src, rel, rel),
    ).fetchall()
    return [(label(con, r["node"]), r["d"], "explícita" if r["d"] == 1 else "DERIVADA")
            for r in rows]


def hebbian_and_decay(con, used_pair, days_idle=30, half_life=45):
    """Uso conjunto reforça; tempo sem uso enfraquece (sem apagar o fato)."""
    src, rel, dst = used_pair
    con.execute(
        "UPDATE edges SET weight=MIN(1.0, weight + 0.1*(1-weight)) WHERE src=? AND rel=? AND dst=?",
        (src, rel, dst),
    )
    factor = 0.5 ** (days_idle / half_life)
    con.execute(
        "UPDATE edges SET weight=weight*? WHERE NOT (src=? AND rel=? AND dst=?)",
        (factor, src, rel, dst),
    )
    con.commit()
    rows = con.execute(
        "SELECT src, rel, dst, ROUND(weight,3) w FROM edges ORDER BY w DESC LIMIT 3"
    ).fetchall()
    return [(f"{label(con,r['src'])} -{r['rel']}-> {label(con,r['dst'])}", r["w"]) for r in rows]


def consolidation(con, min_repeats=3):
    """'Sono': padrão episódico repetido vira candidato a regra — não lei automática."""
    rows = con.execute(
        """SELECT pattern, COUNT(*) c FROM events GROUP BY pattern
           HAVING c>=? ORDER BY c DESC""",
        (min_repeats,),
    ).fetchall()
    return [(r["pattern"], r["c"], "candidato a regra, aguarda aprovação") for r in rows]


def main():
    con = build()
    print("== 1. Ativação a partir de 'Home genérica reprovada' ==")
    for name, score in activation(con, "falha_home"):
        print(f"   {score:.3f}  {name}")

    print("\n== 2. Tempo bitemporal: preço do piloto ==")
    print("   em 2026-12-30:", price_at(con, "2026-12-30"))
    print("   em 2027-02-01:", price_at(con, "2027-02-01"))

    print("\n== 3. Dependências do piloto (transitiva rotulada) ==")
    for name, depth, kind in transitive(con, "piloto", "dependsOn"):
        print(f"   profundidade {depth} [{kind}] {name}")

    print("\n== 4. Consolidação ('sono') ==")
    for pattern, count, status in consolidation(con):
        print(f"   {pattern}: {count} episódios -> {status}")

    print("\n== 5. Hebbiano + decaimento de 30 dias sem uso ==")
    for edge, w in hebbian_and_decay(con, ("falha_home", "preventedBy", "regra_ref")):
        print(f"   peso {w:.3f}  {edge}")

    # Verificações
    assert price_at(con, "2026-12-30").startswith("Piloto R$ 997")
    assert price_at(con, "2027-02-01").startswith("Piloto R$ 1.497")
    deps = transitive(con, "piloto", "dependsOn")
    assert deps[-1][2] == "DERIVADA"
    assert consolidation(con)[0][1] == 3
    top = activation(con, "falha_home")[0][0]
    print(f"\nOK — associação mais forte da falha: {top}. Todas as verificações passaram.")


if __name__ == "__main__":
    main()
