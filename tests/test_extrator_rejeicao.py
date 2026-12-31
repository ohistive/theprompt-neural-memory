"""Memória de rejeição do extrator. Sintético."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import extrator_revisavel as ext  # noqa: E402
import schema  # noqa: E402


class TestRejeicao(unittest.TestCase):
    def test_rejeitado_nao_volta(self):
        db = schema.connect()
        cands = [{"tipo": "status", "src": "a", "rel": "statusOf",
                  "dst": "pendente"},
                 {"tipo": "preco", "src": "a", "rel": "priceOf",
                  "dst": "r997"}]
        schema.decide(db, ext.candidate_key(cands[0]), "rejeitado", "humano")
        kept, suprimidos = ext.filter_rejected(cands, db)
        self.assertEqual(suprimidos, 1)
        self.assertEqual(kept[0]["tipo"], "preco")


if __name__ == "__main__":
    unittest.main()
