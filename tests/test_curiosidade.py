"""Testes da curiosidade. Dados 100% sintéticos."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import curiosidade  # noqa: E402
import schema  # noqa: E402


def base():
    db = schema.connect()
    for nid, cls in [("produto", "Product"), ("preco_a", "Price"),
                     ("preco_b", "Price"), ("regra", "Rule")]:
        schema.add_node(db, nid, nid, cls)
    return db


class TestCuriosidade(unittest.TestCase):
    def test_expirado_sem_sucessor_pergunta(self):
        db = base()
        schema.add_edge(db, "produto", "preco_a", "priceOf",
                        0.9, 0.95, "2026-01-01")
        with db:  # expiração simulada sem sucessor
            db.execute("UPDATE edges SET valid_to='2026-02-01'")
        cands = curiosidade.detect(db, "2026-02-10")
        self.assertEqual(cands[0]["kind"], "expirado")

    def test_com_sucessor_nao_pergunta(self):
        db = base()
        schema.add_edge(db, "produto", "preco_a", "priceOf",
                        0.9, 0.95, "2026-01-01")
        schema.add_edge(db, "produto", "preco_b", "priceOf",
                        0.9, 0.95, "2026-02-01")
        kinds = [c["kind"] for c in curiosidade.detect(db, "2026-02-10")]
        self.assertNotIn("expirado", kinds)

    def test_limiar_fronteiras(self):
        for conf, espera in [(0.69, False), (0.75, True), (0.86, False)]:
            db = base()
            schema.add_edge(db, "produto", "regra", "governedBy",
                            0.9, conf, "2026-01-01")
            kinds = [c["kind"] for c in curiosidade.detect(db, "2026-01-15")]
            self.assertEqual("limiar" in kinds, espera, conf)

    def test_contradicao_importada_topo_da_fila(self):
        db = base()
        schema.add_edge(db, "produto", "preco_a", "priceOf",
                        0.9, 0.95, "2026-01-01")
        with db:  # importação legada simulada, fora do add_edge
            db.execute(
                "INSERT INTO edges(src,dst,rel,weight,confidence,valid_from,"
                "recorded_at) VALUES ('produto','preco_b','priceOf',0.9,0.95,"
                "'2026-01-05','2026-01-05')")
        cands = curiosidade.detect(db, "2026-01-15")
        self.assertEqual(cands[0]["kind"], "contradicao")

    def test_faltando_por_prevalencia(self):
        db = schema.connect()
        for i in range(5):
            schema.add_node(db, f"prod{i}", f"prod{i}", "Product")
            schema.add_node(db, f"preco{i}", f"preco{i}", "Price")
            for j in range(3):
                schema.add_node(db, f"extra{i}_{j}", "x", "Concept")
                schema.add_edge(db, f"prod{i}", f"extra{i}_{j}", "uses",
                                0.8, 0.95, "2026-01-01")
            if i < 4:
                schema.add_edge(db, f"prod{i}", f"preco{i}", "priceOf",
                                0.9, 0.95, "2026-01-01")
        cands = [c for c in curiosidade.detect(db, "2026-01-15")
                 if c["kind"] == "faltando"]
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["src"], "prod4")

    def test_scan_idempotente_rejeitada_nao_volta(self):
        db = base()
        schema.add_edge(db, "produto", "regra", "governedBy",
                        0.9, 0.75, "2026-01-01")
        r1 = curiosidade.scan(db, "2026-01-15")
        self.assertEqual(r1["novas"], 1)
        qid = r1["top"][0]["id"]
        curiosidade.decide_question(db, qid, "rejeitada", "humano",
                                    "2026-01-15")
        r2 = curiosidade.scan(db, "2026-01-16")
        self.assertEqual(r2["top"], [])
        n = db.execute("SELECT COUNT(*) FROM curiosity_questions"
                       ).fetchone()[0]
        self.assertEqual(n, 1)  # histórico preservado, nada apagado

    def test_resolucao_quando_lacuna_fecha(self):
        db = base()
        schema.add_edge(db, "produto", "regra", "governedBy",
                        0.9, 0.75, "2026-01-01")
        curiosidade.scan(db, "2026-01-15")
        with db:  # humano confirmou: confiança sobe fora da banda
            db.execute("UPDATE edges SET confidence=0.95")
        r = curiosidade.scan(db, "2026-01-16")
        self.assertEqual(r["resolvidas"], 1)
        self.assertEqual(r["top"], [])


if __name__ == "__main__":
    unittest.main()
