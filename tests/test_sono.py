"""Testes do sono que sonha. Dados 100% sintéticos."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import schema  # noqa: E402
import sono  # noqa: E402


def fresh():
    db = schema.connect()
    for nid in ["clinica", "silencio", "busca_ia", "diagnostico", "ruido"]:
        schema.add_node(db, nid, nid, "Concept")
    # clinica - silencio - busca_ia: sem ligação direta clinica<->busca_ia
    schema.add_edge(db, "clinica", "silencio", "showsSignal",
                    0.9, 0.95, "2026-01-01")
    schema.add_edge(db, "busca_ia", "silencio", "explains",
                    0.85, 0.95, "2026-01-01")
    # ligação direta existente não vira hipótese
    schema.add_edge(db, "diagnostico", "silencio", "addresses",
                    0.8, 0.95, "2026-01-01")
    schema.add_edge(db, "diagnostico", "clinica", "targets",
                    0.8, 0.95, "2026-01-01")
    # ponte de baixa confiança não sonha
    schema.add_edge(db, "ruido", "silencio", "mentionedWith",
                    1.0, 0.4, "2026-01-01")
    return db


class TestSono(unittest.TestCase):
    def test_sonho_recombina_dois_saltos(self):
        db = fresh()
        hyps = sono.dream(db, "2026-01-15")
        pares = {(h["node_a"], h["node_b"]) for h in hyps}
        self.assertIn(("busca_ia", "clinica"), pares)
        self.assertNotIn(("clinica", "diagnostico"), pares)  # já ligados
        self.assertTrue(all("ruido" not in p for p in pares))  # baixa conf.

    def test_hipotese_nasce_aguardando_aprovacao(self):
        db = fresh()
        sono.dream(db, "2026-01-15")
        status = {r["status"] for r in
                  db.execute("SELECT status FROM hypotheses")}
        self.assertEqual(status, {"aguardando aprovação humana"})

    def test_sonho_repetido_nao_duplica(self):
        db = fresh()
        sono.dream(db, "2026-01-15")
        segunda = sono.dream(db, "2026-01-16")
        self.assertEqual(segunda, [])

    def test_replay_fortalece_e_e_idempotente(self):
        db = fresh()
        with db:
            db.execute(
                "INSERT INTO episodes(title,happened_at,pattern,node_ids) "
                "VALUES ('ep','2026-01-10','teste','[\"clinica\",\"silencio\"]')")
        r1 = sono.replay(db, "2026-01-15")
        self.assertEqual(r1["sinapses_fortalecidas"], 1)
        peso = db.execute(
            "SELECT effective_weight FROM learning_state").fetchone()[0]
        self.assertGreater(peso, 0.9)
        r2 = sono.replay(db, "2026-01-15")
        self.assertEqual(r2["episodios"], 0)

    def test_poda_respeita_piso(self):
        db = fresh()
        for _ in range(200):
            sono.prune(db, "2026-01-15")
        rows = db.execute(
            "SELECT base_weight, effective_weight FROM learning_state"
        ).fetchall()
        for r in rows:
            self.assertGreaterEqual(r["effective_weight"],
                                    0.25 * r["base_weight"] - 1e-9)


if __name__ == "__main__":
    unittest.main()
