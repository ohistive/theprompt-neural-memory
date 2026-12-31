import json
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import ponte
import schema
import tabela
from modelo import FakeModel

DATE = "2027-01-04"


class TestPonte(unittest.TestCase):
    def setUp(self):
        self.db = schema.connect()
        schema.add_node(self.db, "silencio", "Silêncio", "Conceito")
        self.tid = tabela.create_table(self.db, "por que a clínica silencia?")
        tabela.run_round(self.db, self.tid, {
            "mente_a": FakeModel("invisibilidade na busca explica tudo",
                                 name="fake-a"),
            "mente_b": FakeModel("invisibilidade, não desinteresse",
                                 name="fake-b"),
            "mente_c": FakeModel("preço alto afasta", name="fake-c"),
        })

    def harvest(self):
        return ponte.harvest_convergences(self.db, self.tid, 1, "silencio")

    def test_convergencia_vira_hipotese_uma_vez_so(self):
        created = self.harvest()
        terms = {h["term"] for h in created}
        self.assertIn("invisibilidade", terms)
        again = self.harvest()
        self.assertEqual(again, [])  # idempotente
        total = self.db.execute(
            "SELECT COUNT(*) FROM ponte_hipoteses").fetchone()[0]
        self.assertEqual(total, len(created))

    def test_hipotese_nao_afirma_nem_propaga(self):
        self.harvest()
        self.assertEqual(schema.asserted_edges(self.db, DATE), [])
        activation = schema.activate(self.db, ["silencio"], DATE)
        self.assertEqual(set(activation), {"silencio"})
        hyp = self.db.execute(
            "SELECT confidence, status FROM ponte_hipoteses").fetchone()
        self.assertLess(hyp[0], 0.8)
        self.assertEqual(hyp[1], "aguardando aprovação humana")

    def test_procedencia_completa(self):
        hyp = [h for h in self.harvest()
               if h["term"] == "invisibilidade"][0]
        self.assertEqual(hyp["table_id"], self.tid)
        self.assertEqual(hyp["round"], 1)
        self.assertEqual(json.loads(hyp["minds"]), ["mente_a", "mente_b"])
        self.assertEqual(len(json.loads(hyp["cells"])), 2)
        self.assertEqual(hyp["anchor_node"], "silencio")

    def test_aprovacao_cria_sinapse_e_fortalece_sem_tocar_base(self):
        hyp = [h for h in self.harvest()
               if h["term"] == "invisibilidade"][0]
        decided = ponte.decide_ponte(self.db, hyp["id"], "aprovada",
                                     "humano-teste", DATE)
        self.assertEqual(decided["status"], "aprovada")
        edges = schema.asserted_edges(self.db, DATE)
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["rel"], "convergiuSobre")
        self.assertEqual(edges[0]["dst"], "termo:invisibilidade")
        # Segunda aprovação do mesmo termo (outra rodada) fortalece via
        # learning_state, sem tocar o peso-base da aresta.
        tabela.run_round(self.db, self.tid, {
            "mente_a": FakeModel("invisibilidade de novo", name="fake-a"),
            "mente_b": FakeModel("invisibilidade sempre", name="fake-b"),
        }, round_no=2)
        hyp2 = [h for h in ponte.harvest_convergences(
            self.db, self.tid, 2, "silencio")
            if h["term"] == "invisibilidade"][0]
        ponte.decide_ponte(self.db, hyp2["id"], "aprovada",
                           "humano-teste", DATE)
        row = self.db.execute(
            "SELECT base_weight, effective_weight, uses FROM learning_state"
        ).fetchone()
        self.assertEqual(row[0], ponte.NEW_EDGE_WEIGHT)
        self.assertGreater(row[1], row[0])
        self.assertEqual(row[2], 1)
        weight = self.db.execute("SELECT weight FROM edges").fetchone()[0]
        self.assertEqual(weight, ponte.NEW_EDGE_WEIGHT)  # base intacta

    def test_termo_resolve_para_no_existente(self):
        schema.add_node(self.db, "busca_por_ia", "Invisibilidade",
                        "Conceito")
        hyp = [h for h in self.harvest()
               if h["term"] == "invisibilidade"][0]
        ponte.decide_ponte(self.db, hyp["id"], "aprovada",
                           "humano-teste", DATE)
        dst = self.db.execute("SELECT dst FROM edges").fetchone()[0]
        self.assertEqual(dst, "busca_por_ia")  # não criou nó duplicado

    def test_rejeicao_nao_ressuscita(self):
        hyp = [h for h in self.harvest()
               if h["term"] == "invisibilidade"][0]
        ponte.decide_ponte(self.db, hyp["id"], "rejeitada",
                           "humano-teste", DATE)
        self.assertEqual(schema.asserted_edges(self.db, DATE), [])
        self.assertTrue(schema.was_rejected(self.db, hyp["candidate_key"]))
        # Apagar a hipótese e colher de novo: memória de rejeição segura.
        self.db.execute("DELETE FROM ponte_hipoteses WHERE id=?",
                        (hyp["id"],))
        self.db.commit()
        recreated = [h for h in self.harvest()
                     if h["term"] == "invisibilidade"]
        self.assertEqual(recreated, [])

    def test_decisao_unica_e_auditavel(self):
        hyp = self.harvest()[0]
        with self.assertRaises(ValueError):
            ponte.decide_ponte(self.db, hyp["id"], "aprovada", "", DATE)
        ponte.decide_ponte(self.db, hyp["id"], "aprovada",
                           "humano-teste", DATE)
        with self.assertRaises(ValueError):
            ponte.decide_ponte(self.db, hyp["id"], "rejeitada",
                               "humano-teste", DATE)

    def test_ancora_inexistente_recusada(self):
        with self.assertRaises(ValueError):
            ponte.harvest_convergences(self.db, self.tid, 1, "nao_existe")

    def test_juiz_aprovado_vira_hipotese_e_aprovacao_fortalece(self):
        judge = tabela.judge_round(
            self.db, self.tid, 1,
            FakeModel("convergem em invisibilidade", name="fake-juiz"))
        with self.assertRaises(ValueError):  # ainda candidata: não colhe
            ponte.harvest_judgement(self.db, judge["id"], "silencio")
        tabela.decide_judgement(self.db, judge["id"], "aprovada",
                                "humano-teste")
        hyp = ponte.harvest_judgement(self.db, judge["id"], "silencio")
        self.assertEqual(hyp["kind"], "juiz")
        self.assertEqual(schema.asserted_edges(self.db, DATE), [])
        self.assertIsNone(ponte.harvest_judgement(
            self.db, judge["id"], "silencio"))  # idempotente
        ponte.decide_ponte(self.db, hyp["id"], "aprovada",
                           "humano-teste", DATE)
        dsts = {r[0] for r in self.db.execute("SELECT dst FROM edges")}
        self.assertIn("termo:invisibilidade", dsts)

    def test_sem_row_factory_do_chamador(self):
        db = sqlite3.connect(":memory:")  # sem row_factory
        ponte.ensure(db)
        schema.add_node(db, "ancora", "Âncora", "Conceito")
        tid = tabela.create_table(db, "pergunta sintética?")
        tabela.run_round(db, tid, {
            "a": FakeModel("invisibilidade total", name="fa"),
            "b": FakeModel("invisibilidade pura", name="fb"),
        })
        created = ponte.harvest_convergences(db, tid, 1, "ancora")
        self.assertTrue(created)

    def test_termo_rejeitado_nao_ressuscita_via_juiz(self):
        hyp = [h for h in self.harvest()
               if h["term"] == "invisibilidade"][0]
        ponte.decide_ponte(self.db, hyp["id"], "rejeitada",
                           "humano-teste", DATE)
        judge = tabela.judge_round(
            self.db, self.tid, 1,
            FakeModel("convergem em invisibilidade", name="fake-juiz"))
        tabela.decide_judgement(self.db, judge["id"], "aprovada",
                                "humano-teste")
        jhyp = ponte.harvest_judgement(self.db, judge["id"], "silencio")
        with self.assertRaises(ValueError):  # só termo era o rejeitado
            ponte.decide_ponte(self.db, jhyp["id"], "aprovada",
                               "humano-teste", DATE)
        self.assertEqual(schema.asserted_edges(self.db, DATE), [])

    def test_mesma_evidencia_nao_conta_duas_vezes(self):
        hyp = [h for h in self.harvest()
               if h["term"] == "invisibilidade"][0]
        ponte.decide_ponte(self.db, hyp["id"], "aprovada",
                           "humano-teste", DATE)
        judge = tabela.judge_round(
            self.db, self.tid, 1,
            FakeModel("convergem em invisibilidade", name="fake-juiz"))
        tabela.decide_judgement(self.db, judge["id"], "aprovada",
                                "humano-teste")
        jhyp = ponte.harvest_judgement(self.db, judge["id"], "silencio")
        ponte.decide_ponte(self.db, jhyp["id"], "aprovada",
                           "humano-teste", DATE)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM learning_state").fetchone()[0], 0)

    def test_segunda_ancora_tem_hipotese_propria(self):
        schema.add_node(self.db, "busca", "Busca", "Conceito")
        self.harvest()
        other = ponte.harvest_convergences(self.db, self.tid, 1, "busca")
        self.assertTrue(other)
        self.assertTrue(all(h["anchor_node"] == "busca" for h in other))


if __name__ == "__main__":
    unittest.main()
