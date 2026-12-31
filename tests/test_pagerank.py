"""Testes do Personalized PageRank. Dados 100% sintéticos e rotulados.

Rodar: python3 -m unittest discover -s tests -p 'test_*.py'
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import pagerank  # noqa: E402
import schema  # noqa: E402

DATE = "2026-01-15"


def fresh(*node_ids):
    db = schema.connect()
    for nid in node_ids:
        schema.add_node(db, nid, f"Nó sintético {nid}", "Concept")
    return db


def link(db, src, dst, weight=0.9, confidence=0.95, rel="relatedTo",
         valid_from="2026-01-01"):
    return schema.add_edge(db, src, dst, rel, weight, confidence,
                           valid_from, source="teste-sintetico")


def scores(result):
    return dict(result)


class TestPagerank(unittest.TestCase):
    def test_hub_de_grau_alto_nao_domina_vizinho_forte(self):
        # Semente ligada forte ao vizinho (1.0) e fraca ao hub (0.2),
        # que tem 30 folhas: vizinho forte fica acima do hub apesar do
        # grau dele. O que a normalização garante de verdade é diluir
        # a propagação ATRAVÉS do hub: folha via hub (2 saltos) recebe
        # muito menos que alvo via ponte de grau baixo com os mesmos
        # pesos de caminho. Limite honesto (revisão Gemini): hub
        # ligado tão forte quanto o vizinho venceria, porque a massa
        # das folhas volta para ele — PPR puro não pune o hub em si.
        db = fresh("semente", "vizinho_forte", "hub", "ponte", "alvo")
        link(db, "semente", "vizinho_forte", weight=1.0)
        link(db, "semente", "hub", weight=0.2)
        link(db, "semente", "ponte", weight=0.2)
        link(db, "ponte", "alvo", weight=1.0)
        for i in range(30):
            schema.add_node(db, f"folha{i}", f"Folha sintética {i}",
                            "Concept")
            link(db, "hub", f"folha{i}", weight=1.0)
        result = pagerank.personalized_pagerank(db, ["semente"], DATE)
        rank = scores(result)
        self.assertGreater(rank["vizinho_forte"], rank["hub"])
        self.assertGreater(rank["alvo"], rank["folha0"] * 5)
        order = [node for node, _ in result]
        self.assertLess(order.index("vizinho_forte"), order.index("hub"))

    def test_trocar_semente_muda_o_topo(self):
        db = fresh("alfa", "alfa_vizinho", "beta", "beta_vizinho")
        link(db, "alfa", "alfa_vizinho", weight=1.0)
        link(db, "beta", "beta_vizinho", weight=1.0)
        link(db, "alfa_vizinho", "beta_vizinho", weight=0.05)
        from_alfa = pagerank.personalized_pagerank(db, ["alfa"], DATE)
        from_beta = pagerank.personalized_pagerank(db, ["beta"], DATE)
        # Melhor não-semente muda com a semente: personalização manda.
        self.assertEqual(from_alfa[1][0], "alfa_vizinho")
        self.assertEqual(from_beta[1][0], "beta_vizinho")
        self.assertGreater(scores(from_alfa)["alfa_vizinho"],
                           scores(from_alfa)["beta_vizinho"])
        self.assertGreater(scores(from_beta)["beta_vizinho"],
                           scores(from_beta)["alfa_vizinho"])

    def test_baixa_confianca_nao_propaga(self):
        db = fresh("semente", "confiavel", "duvidoso")
        link(db, "semente", "confiavel", weight=0.9, confidence=0.95)
        link(db, "semente", "duvidoso", weight=1.0, confidence=0.79)
        rank = scores(pagerank.personalized_pagerank(db, ["semente"], DATE))
        self.assertIn("confiavel", rank)
        # Só ligado por fato < 0,8: ausente, score efetivamente zero.
        self.assertNotIn("duvidoso", rank)

    def test_fato_expirado_nao_propaga(self):
        db = fresh("produto", "preco_velho", "preco_novo")
        link(db, "produto", "preco_velho", rel="priceOf",
             valid_from="2026-01-01")
        link(db, "produto", "preco_novo", rel="priceOf",
             valid_from="2026-02-01")  # encerra o antigo, sem apagar
        antes = scores(pagerank.personalized_pagerank(
            db, ["produto"], "2026-01-15"))
        depois = scores(pagerank.personalized_pagerank(
            db, ["produto"], "2026-02-15"))
        self.assertIn("preco_velho", antes)
        self.assertNotIn("preco_velho", depois)
        self.assertIn("preco_novo", depois)

    def test_determinismo_soma_e_desempate_por_id(self):
        db = fresh("semente", "zeta", "alfa")  # inserção fora de ordem
        link(db, "semente", "zeta", weight=0.8)
        link(db, "semente", "alfa", weight=0.8)
        first = pagerank.personalized_pagerank(db, ["semente"], DATE)
        second = pagerank.personalized_pagerank(db, ["semente"], DATE)
        self.assertEqual(first, second)
        self.assertAlmostEqual(sum(s for _, s in first), 1.0, places=6)
        # Scores iguais desempatam por id, não por ordem de inserção.
        self.assertEqual([n for n, _ in first[1:]], ["alfa", "zeta"])
        self.assertAlmostEqual(first[1][1], first[2][1], places=12)

    def test_peso_efetivo_do_learning_state_influencia(self):
        db = fresh("semente", "x", "y")
        edge_x = link(db, "semente", "x", weight=0.5)
        link(db, "semente", "y", weight=0.5)
        before = scores(pagerank.personalized_pagerank(db, ["semente"],
                                                       DATE))
        self.assertAlmostEqual(before["x"], before["y"], places=12)
        with db:
            db.execute("INSERT INTO learning_state(edge_id, base_weight, "
                       "effective_weight) VALUES (?, 0.5, 0.05)",
                       (edge_x,))
        after = scores(pagerank.personalized_pagerank(db, ["semente"],
                                                      DATE))
        # Saliência aprendida baixa tira x do empate; peso-base intacto.
        self.assertLess(after["x"], after["y"])
        self.assertLess(after["x"], before["x"])

    def test_sementes_multiplas_e_ponderadas(self):
        db = fresh("alfa", "alfa_vizinho", "beta", "beta_vizinho")
        link(db, "alfa", "alfa_vizinho", weight=1.0)
        link(db, "beta", "beta_vizinho", weight=1.0)
        both = scores(pagerank.personalized_pagerank(
            db, ["alfa", "beta"], DATE))
        self.assertAlmostEqual(sum(both.values()), 1.0, places=6)
        self.assertAlmostEqual(both["alfa_vizinho"],
                               both["beta_vizinho"], places=12)
        weighted = scores(pagerank.personalized_pagerank(
            db, {"alfa": 3.0, "beta": 1.0}, DATE))
        self.assertGreater(weighted["alfa_vizinho"],
                           weighted["beta_vizinho"])

    def test_semente_pendente_nao_vaza_massa(self):
        db = fresh("isolada", "outra", "vizinha")
        link(db, "outra", "vizinha", weight=1.0)
        solo = pagerank.personalized_pagerank(db, ["isolada"], DATE)
        self.assertEqual([n for n, _ in solo], ["isolada"])
        self.assertAlmostEqual(solo[0][1], 1.0, places=9)
        # Com semente pendente ao lado de semente conectada, a massa
        # total continua 1 (volta às sementes, não some).
        mixed = pagerank.personalized_pagerank(db, ["isolada", "outra"],
                                               DATE)
        self.assertAlmostEqual(sum(s for _, s in mixed), 1.0, places=6)
        self.assertGreater(scores(mixed)["isolada"], 0.0)

    def test_top_k_e_validacao_de_entradas(self):
        db = fresh("semente", "a", "b")
        link(db, "semente", "a")
        link(db, "semente", "b")
        top = pagerank.personalized_pagerank(db, ["semente"], DATE,
                                             top_k=2)
        self.assertEqual(len(top), 2)
        self.assertEqual(top[0][0], "semente")
        bad_calls = [
            lambda: pagerank.personalized_pagerank(db, [], DATE),
            lambda: pagerank.personalized_pagerank(db, ["fantasma"], DATE),
            lambda: pagerank.personalized_pagerank(db, "semente", DATE),
            lambda: pagerank.personalized_pagerank(
                db, {"semente": 0.0}, DATE),
            lambda: pagerank.personalized_pagerank(
                db, ["semente"], DATE, damping=0.0),
            lambda: pagerank.personalized_pagerank(
                db, ["semente"], DATE, damping=1.0),
            lambda: pagerank.personalized_pagerank(
                db, ["semente"], DATE, damping=1.5),
            lambda: pagerank.personalized_pagerank(
                db, ["semente"], DATE, tol=0.0),
            lambda: pagerank.personalized_pagerank(
                db, ["semente"], DATE, max_iter=0),
            lambda: pagerank.personalized_pagerank(
                db, ["semente"], DATE, top_k=0),
        ]
        for call in bad_calls:
            with self.assertRaises(ValueError):
                call()

    def test_regressoes_da_revisao_gemini(self):
        db = fresh("a", "b", "futuro")
        link(db, "a", "b", weight=1.0)
        link(db, "a", "futuro", weight=1.0, valid_from="2026-10-01")
        # Data sem zero à esquerda vazaria o fato futuro pela
        # comparação lexicográfica no SQL: recusada, não interpretada.
        for bad_date in ("2026-2-5", None, "15/01/2026"):
            with self.assertRaises(ValueError):
                pagerank.personalized_pagerank(db, ["a"], bad_date)
        self.assertNotIn("futuro", scores(
            pagerank.personalized_pagerank(db, ["a"], DATE)))
        # Pesos de semente enormes não transbordam a normalização.
        huge = scores(pagerank.personalized_pagerank(
            db, {"a": 1e308, "b": 1e308}, DATE))
        self.assertAlmostEqual(sum(huge.values()), 1.0, places=6)
        with self.assertRaises(ValueError):
            pagerank.personalized_pagerank(db, {"a": 10 ** 400}, DATE)
        # Ordem das sementes (set vs lista invertida) não muda nada,
        # nem em 1 ULP: somas em ordem fixa por id.
        as_set = pagerank.personalized_pagerank(db, {"b", "a"}, DATE)
        as_list = pagerank.personalized_pagerank(db, ["b", "a"], DATE)
        self.assertEqual(as_set, as_list)


if __name__ == "__main__":
    unittest.main()
