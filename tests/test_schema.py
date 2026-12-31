"""Testes do schema unificado. Dados 100% sintéticos.

Rodar: python3 -m unittest discover -s tests -p 'test_*.py'
"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import schema  # noqa: E402


def fresh():
    db = schema.connect()
    for nid, label, cls in [
            ("produto", "Produto Exemplo", "Product"),
            ("preco_997", "R$ 997", "Price"),
            ("preco_1497", "R$ 1.497", "Price"),
            ("regra", "Regra Exemplo", "Rule"),
            ("hub", "Neurônio Hub", "Concept")]:
        schema.add_node(db, nid, label, cls)
    return db


class TestSchema(unittest.TestCase):
    def test_fk_barra_aresta_orfa(self):
        db = fresh()
        with self.assertRaises(sqlite3.IntegrityError):
            schema.add_edge(db, "produto", "nao_existe", "priceOf",
                            0.9, 0.95, "2026-01-01")

    def test_contradicao_encerra_antigo_sem_apagar(self):
        db = fresh()
        old = schema.add_edge(db, "produto", "preco_997", "priceOf",
                              0.9, 0.95, "2026-01-01")
        new = schema.add_edge(db, "produto", "preco_1497", "priceOf",
                              0.9, 0.95, "2026-02-01")
        row = db.execute("SELECT valid_to, superseded_by FROM edges "
                         "WHERE edge_id=?", (old,)).fetchone()
        self.assertEqual(row["valid_to"], "2026-02-01")
        self.assertEqual(row["superseded_by"], new)
        jan = [e["dst"] for e in schema.asserted_edges(db, "2026-01-15")]
        fev = [e["dst"] for e in schema.asserted_edges(db, "2026-02-15")]
        self.assertEqual(jan, ["preco_997"])   # passado continua consultável
        self.assertEqual(fev, ["preco_1497"])  # uma verdade vigente só

    def test_confianca_baixa_nao_e_afirmada(self):
        db = fresh()
        schema.add_edge(db, "produto", "regra", "governedBy",
                        1.0, 0.5, "2026-01-01")
        self.assertEqual(schema.asserted_edges(db, "2026-01-15"), [])

    def test_evidencia_um_para_muitos(self):
        db = fresh()
        eid = schema.add_edge(db, "produto", "regra", "governedBy",
                              0.9, 0.95, "2026-01-01",
                              evidence=[("doc-a.md:10", "trecho"),
                                        ("doc-b.md:3", "outro trecho")])
        n = db.execute("SELECT COUNT(*) c FROM evidence WHERE edge_id=?",
                       (eid,)).fetchone()["c"]
        self.assertEqual(n, 2)

    def test_rejeicao_tem_memoria(self):
        db = fresh()
        schema.decide(db, "cand-1", "rejeitado", "humano", "sem contexto")
        self.assertTrue(schema.was_rejected(db, "cand-1"))
        self.assertFalse(schema.was_rejected(db, "cand-2"))

    def test_ativacao_com_hub_damping_e_poda(self):
        db = fresh()
        for i in range(30):
            schema.add_node(db, f"folha{i}", f"Folha {i}", "Concept")
            schema.add_edge(db, "hub", f"folha{i}", "mentionedWith",
                            0.9, 0.95, "2026-01-01")
        schema.add_edge(db, "produto", "regra", "governedBy",
                        0.9, 0.95, "2026-01-01")
        act = schema.activate(db, ["produto", "hub"], "2026-01-15",
                              hops=2, top_k=5)
        # regra (grau baixo) lembra mais forte que folha de hub
        self.assertGreater(act["regra"], act.get("folha0", 0))
        self.assertLessEqual(len([k for k in act if k.startswith("folha")]), 5)


    def test_baixa_confianca_nao_encerra_vigente(self):
        # Achado crítico da revisão cruzada do Gemini neste PR.
        db = fresh()
        schema.add_edge(db, "produto", "preco_997", "priceOf",
                        0.9, 0.95, "2026-01-01")
        schema.add_edge(db, "produto", "preco_1497", "priceOf",
                        0.9, 0.40, "2026-02-01")
        fev = [e["dst"] for e in schema.asserted_edges(db, "2026-02-15")]
        self.assertEqual(fev, ["preco_997"])

    def test_escrita_fora_de_ordem_nao_corrompe(self):
        db = fresh()
        schema.add_edge(db, "produto", "preco_1497", "priceOf",
                        0.9, 0.95, "2026-02-01")
        schema.add_edge(db, "produto", "preco_997", "priceOf",
                        0.9, 0.95, "2026-01-01")
        jan = [e["dst"] for e in schema.asserted_edges(db, "2026-01-15")]
        fev = [e["dst"] for e in schema.asserted_edges(db, "2026-02-15")]
        self.assertEqual(jan, ["preco_997"])
        self.assertEqual(fev, ["preco_1497"])

    def test_reingestao_mesmo_fato_nao_duplica(self):
        db = fresh()
        a = schema.add_edge(db, "produto", "preco_997", "priceOf",
                            0.9, 0.95, "2026-01-01")
        b = schema.add_edge(db, "produto", "preco_997", "priceOf",
                            0.9, 0.95, "2026-02-01")
        self.assertEqual(a, b)
        self.assertEqual(len(schema.asserted_edges(db, "2026-02-15")), 1)

    def test_data_fora_do_contrato_e_recusada(self):
        db = fresh()
        with self.assertRaises(ValueError):
            schema.add_edge(db, "produto", "preco_997", "priceOf",
                            0.9, 0.95, "2026-01-01T10:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
