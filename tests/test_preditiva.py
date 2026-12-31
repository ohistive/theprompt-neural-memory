"""Testes da memória preditiva. Dados 100% sintéticos."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import preditiva  # noqa: E402
import schema  # noqa: E402


def fresh():
    db = schema.connect()
    for nid in ["abordagem", "responde", "ignora", "canal"]:
        schema.add_node(db, nid, nid, "Concept")
    schema.add_edge(db, "abordagem", "responde", "leadsTo",
                    0.9, 0.95, "2026-01-01")
    schema.add_edge(db, "abordagem", "ignora", "leadsTo",
                    0.3, 0.85, "2026-01-01")
    return db


class TestPreditiva(unittest.TestCase):
    def test_preve_o_mais_forte_com_probabilidade(self):
        db = fresh()
        dist = preditiva.predict(db, "abordagem", "leadsTo", "2026-01-15")
        self.assertEqual(dist[0]["dst"], "responde")
        self.assertGreater(dist[0]["probability"], 0.7)
        self.assertAlmostEqual(sum(d["probability"] for d in dist), 1.0,
                               places=3)

    def test_sem_base_nao_preve(self):
        db = fresh()
        self.assertEqual(
            preditiva.predict(db, "canal", "leadsTo", "2026-01-15"), [])
        self.assertIsNone(
            preditiva.record_prediction(db, "canal", "leadsTo", "2026-01-15"))

    def test_acerto_sobe_confianca_e_brier_baixo(self):
        db = fresh()
        pid = preditiva.record_prediction(db, "abordagem", "leadsTo",
                                          "2026-01-15")
        antes = db.execute("SELECT confidence FROM edges WHERE dst='responde'"
                           ).fetchone()[0]
        r = preditiva.resolve(db, pid, "responde", "2026-01-16")
        depois = db.execute("SELECT confidence FROM edges WHERE dst='responde'"
                            ).fetchone()[0]
        self.assertTrue(r["correct"])
        self.assertLess(r["brier"], 0.1)
        self.assertGreater(depois, antes)

    def test_erro_repetido_derruba_abaixo_do_piso(self):
        db = fresh()
        for i in range(30):
            pid = preditiva.record_prediction(db, "abordagem", "leadsTo",
                                              "2026-01-15")
            if pid is None:
                break
            preditiva.resolve(db, pid, "ignora", "2026-01-16")
        conf = db.execute("SELECT confidence FROM edges WHERE dst='responde'"
                          ).fetchone()[0]
        self.assertLess(conf, 0.8)  # para de ser afirmado, sem apagar

    def test_resolver_duas_vezes_e_idempotente(self):
        db = fresh()
        pid = preditiva.record_prediction(db, "abordagem", "leadsTo",
                                          "2026-01-15")
        preditiva.resolve(db, pid, "responde", "2026-01-16")
        self.assertIsNone(preditiva.resolve(db, pid, "ignora", "2026-01-17"))

    def test_relatorio_calibracao(self):
        db = fresh()
        for actual in ["responde", "responde", "ignora"]:
            pid = preditiva.record_prediction(db, "abordagem", "leadsTo",
                                              "2026-01-15")
            preditiva.resolve(db, pid, actual, "2026-01-16")
        rep = preditiva.calibration_report(db)
        self.assertEqual(rep["resolvidas"], 3)
        self.assertAlmostEqual(rep["acuracia"], 2 / 3, places=3)
        self.assertIn("faixas", rep)


if __name__ == "__main__":
    unittest.main()
