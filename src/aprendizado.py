#!/usr/bin/env python3
"""
Aprendizado da Memória Neural sobre a camada derivada real.

Três mecanismos, com governança:
- Reforço hebbiano: neurônios coativados num episódio real fortalecem a
  sinapse entre eles. O peso-base curado nunca é alterado; o aprendizado
  vive em learning_state (peso efetivo), reversível e auditável.
- Decaimento: sinapse sem uso perde força com o tempo, com piso — o fato
  nunca é apagado, só lembrado com menos prioridade. Confiança não decai.
- Consolidação ("sono"): padrão repetido em 3+ episódios vira candidato a
  regra aguardando aprovação humana. Nunca vira lei sozinho.

Episódios semeados são eventos reais documentados na memória, com data e
procedência. Rodar de novo não duplica episódio nem reforço.
"""
import math
import sqlite3
from pathlib import Path

LAB = Path(__file__).parent
LR = 0.12            # taxa de aprendizado do reforço
DECAY_LAMBDA = 0.01  # decaimento diário
FLOOR_RATIO = 0.25   # piso: 25% do peso-base

EPISODES = [
    # Exemplos sintéticos. Em produção, episódios vêm de eventos reais
    # documentados, com data e procedência, nunca de dados pessoais no repo.
    ("Entrega genérica reprovada (exemplo 1)", "2026-01-01", "entrega_generica",
     ["falha_generica", "regra_qualidade"], "exemplo sintético"),
    ("Entrega genérica reprovada (exemplo 2)", "2026-01-02", "entrega_generica",
     ["falha_generica", "regra_qualidade"], "exemplo sintético"),
    ("Entrega genérica reprovada (exemplo 3)", "2026-01-03", "entrega_generica",
     ["falha_generica", "regra_qualidade"], "exemplo sintético"),
]

RULE_TEXT = {
    "entrega_generica": "Entrega sem referência aplicada tende a ser reprovada; "
                        "aplicar reference-first + QA independente antes de mostrar.",
}


def main():
    con = sqlite3.connect(LAB / "memoria_derivada.db")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS learning_state(
        src TEXT, rel TEXT, dst TEXT, base_weight REAL, effective_weight REAL,
        uses INTEGER DEFAULT 0, last_used TEXT, PRIMARY KEY(src, rel, dst));
    CREATE TABLE IF NOT EXISTS episodes(
        title TEXT PRIMARY KEY, date TEXT, pattern TEXT, nodes TEXT, provenance TEXT);
    CREATE TABLE IF NOT EXISTS rule_candidates(
        pattern TEXT PRIMARY KEY, rule TEXT, evidence_count INTEGER,
        status TEXT DEFAULT 'aguardando aprovação');
    """)
    for src, rel, dst, weight in con.execute("SELECT src, rel, dst, weight FROM edges"):
        con.execute("INSERT OR IGNORE INTO learning_state VALUES (?,?,?,?,?,0,'2026-12-30')",
                    (src, rel, dst, weight, weight))

    new_episodes = 0
    strengthened = []
    for title, date, pattern, nodes, provenance in EPISODES:
        cur = con.execute("INSERT OR IGNORE INTO episodes VALUES (?,?,?,?,?)",
                          (title, date, pattern, ",".join(nodes), provenance))
        if cur.rowcount == 0:
            continue
        new_episodes += 1
        # reforço: toda sinapse existente entre neurônios coativados fortalece
        for i, a in enumerate(nodes):
            for b in nodes[i + 1:]:
                for src, dst in ((a, b), (b, a)):
                    for rel, w in con.execute(
                            "SELECT l.rel, l.effective_weight FROM learning_state l "
                            "JOIN edges e ON e.src=l.src AND e.rel=l.rel AND e.dst=l.dst "
                            "WHERE l.src=? AND l.dst=? AND e.confidence>=0.8 "
                            "AND (e.valid_to IS NULL OR e.valid_to>=?)",
                            (src, dst, date)).fetchall():
                        new_w = min(0.99, w + LR * (1 - w))
                        con.execute(
                            "UPDATE learning_state SET effective_weight=?, "
                            "uses=uses+1, last_used=MAX(last_used, ?) "
                            "WHERE src=? AND rel=? AND dst=?",
                            (new_w, date, src, rel, dst))
                        strengthened.append((src, rel, dst, w, new_w))

    # consolidação: padrão com 3+ episódios vira candidato a regra
    candidates = []
    for pattern, count in con.execute(
            "SELECT pattern, COUNT(*) FROM episodes GROUP BY pattern HAVING COUNT(*)>=3"):
        if pattern in RULE_TEXT:
            con.execute(
                "INSERT INTO rule_candidates VALUES (?,?,?,'aguardando aprovação') "
                "ON CONFLICT(pattern) DO UPDATE SET rule=excluded.rule, "
                "evidence_count=excluded.evidence_count",  # status/aprovação preservados
                (pattern, RULE_TEXT[pattern], count))
            candidates.append((pattern, count, RULE_TEXT[pattern]))
    con.commit()

    def label(node_id):
        row = con.execute("SELECT label FROM nodes WHERE id=?", (node_id,)).fetchone()
        return row[0] if row else node_id

    print(f"Episódios novos processados: {new_episodes} "
          f"(total {con.execute('SELECT COUNT(*) FROM episodes').fetchone()[0]})")
    print("\nSinapses fortalecidas pelo uso (peso-base intacto, efetivo sobe):")
    seen = {}
    for src, rel, dst, old, new in strengthened:
        seen[(src, rel, dst)] = (old, new)
    for (src, rel, dst), (old, new) in sorted(seen.items(), key=lambda kv: -kv[1][1]):
        base = con.execute("SELECT base_weight, uses FROM learning_state "
                           "WHERE src=? AND rel=? AND dst=?", (src, rel, dst)).fetchone()
        print(f"  {label(src)} -{rel}-> {label(dst)}: base {base[0]:.2f} "
              f"efetivo {new:.3f} ({base[1]} usos)")

    # Identidade não esquece: relação de identidade decai 10x mais devagar.
    protected = {"founded", "partnerOf", "characterOf", "assistantOf"}
    print("\nSIMULAÇÃO de decaimento (30 dias sem uso, piso de 25% do base; "
          "identidade decai 10x mais devagar):")
    for src, rel, dst, base, eff in con.execute(
            "SELECT src, rel, dst, base_weight, effective_weight FROM learning_state "
            "WHERE uses=0 ORDER BY base_weight DESC LIMIT 4"):
        lam = DECAY_LAMBDA / 10 if rel in protected else DECAY_LAMBDA
        decayed = max(base * FLOOR_RATIO, eff * math.exp(-lam * 30))
        print(f"  {label(src)} -{rel}-> {label(dst)}: {eff:.2f} -> {decayed:.2f} "
              f"(fato preservado, só perde prioridade)")

    print("\nConsolidação — candidatos a regra (aguardando aprovação, nada vira lei sozinho):")
    for pattern, count, rule in candidates:
        print(f"  [{pattern} x{count}] {rule}")

    report = ["# Aprendizado da Memória Neural", "",
              "Reforço hebbiano, decaimento com piso e consolidação com aprovação,",
              "sobre episódios reais documentados. Peso-base curado intacto;",
              "aprendizado vive em `learning_state` e é reversível.", "",
              "## Sinapses fortalecidas", ""]
    for src, rel, dst, eff, uses in con.execute(
            "SELECT src, rel, dst, effective_weight, uses FROM learning_state "
            "WHERE uses>0 ORDER BY effective_weight DESC"):
        report.append(f"- {label(src)} -{rel}-> {label(dst)}: efetivo {eff:.3f} ({uses} usos)")
    report += ["", "## Candidatos a regra (aguardando aprovação)", ""]
    for pattern, count, rule in candidates:
        report.append(f"- [{pattern} x{count}] {rule}")
    (LAB / "aprendizado-relatorio.md").write_text("\n".join(report) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
