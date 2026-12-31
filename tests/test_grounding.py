"""Grounding por span exato do extrator. Tudo sintético e rotulado."""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import extrator_revisavel as ext  # noqa: E402

ENTITIES = {"clinica alfa": "clinica-alfa", "clinica beta": "clinica-beta"}
ARQUIVO = "sintetico.md"


def extract(lines):
    return ext.extract_candidates([(ARQUIVO, lines)], ENTITIES)


def by_tipo(candidates, tipo):
    return [c for c in candidates if c["tipo"] == tipo]


class TestGrounding(unittest.TestCase):
    def test_candidato_gerado_tem_span_e_verify_passa(self):
        lines = ["A Clínica Alfa ficou pendente depois da visita de ontem."]
        cands = by_tipo(extract(lines), "status")
        self.assertEqual(len(cands), 1)
        g = cands[0]["grounding"]
        self.assertEqual(g["arquivo"], ARQUIVO)
        self.assertEqual(g["linha"], 1)
        # span cobre entidade e valor, na linha original (com acento)
        self.assertEqual(lines[0][g["inicio"]:g["fim"]],
                         "Clínica Alfa ficou pendente")
        self.assertEqual(g["trecho_redigido"], "Clínica Alfa ficou pendente")
        self.assertTrue(ext.verify_grounding(cands[0], lines))
        self.assertTrue(ext.verify_grounding(cands[0], "\n".join(lines)))

    def test_offsets_corretos_entidade_no_meio_da_linha(self):
        line = ("xx Clínica Alfa e Clínica Beta conversaram sobre "
                "o plano sintético ontem.")
        cands = by_tipo(extract([line]), "coocorrencia")
        self.assertEqual(len(cands), 1)
        g = cands[0]["grounding"]
        self.assertEqual(g["inicio"], line.index("Clínica Alfa"))
        self.assertEqual(g["fim"],
                         line.index("Clínica Beta") + len("Clínica Beta"))
        self.assertEqual(g["trecho_redigido"],
                         "Clínica Alfa e Clínica Beta")
        self.assertTrue(ext.verify_grounding(cands[0], [line]))

    def test_span_adulterado_falha(self):
        lines = ["A Clínica Alfa ficou pendente depois da visita de ontem."]
        cand = by_tipo(extract(lines), "status")[0]

        adulterado = copy.deepcopy(cand)
        adulterado["grounding"]["inicio"] += 1  # offset trocado
        self.assertFalse(ext.verify_grounding(adulterado, lines))

        adulterado = copy.deepcopy(cand)
        adulterado["grounding"]["trecho_redigido"] = "trecho inventado"
        self.assertFalse(ext.verify_grounding(adulterado, lines))

        adulterado = copy.deepcopy(cand)
        adulterado["grounding"]["hash_trecho"] = "0" * 16
        self.assertFalse(ext.verify_grounding(adulterado, lines))

        adulterado = copy.deepcopy(cand)
        adulterado["grounding"]["fim"] = 10_000  # fora da linha
        self.assertFalse(ext.verify_grounding(adulterado, lines))

    def test_sem_span_verificavel_fora_da_fila_afirmavel(self):
        lines = ["A Clínica Alfa ficou pendente depois da visita de ontem."]
        bom = by_tipo(extract(lines), "status")[0]
        sem_span = {"tipo": "status", "src": "clinica-alfa",
                    "rel": "statusHint", "dst": "pendente"}
        linha_errada = copy.deepcopy(bom)
        linha_errada["grounding"]["linha"] = 99

        afirmaveis, sem = ext.partition_grounded(
            [bom, sem_span, linha_errada], {ARQUIVO: lines})
        self.assertEqual(afirmaveis, [bom])
        self.assertEqual(len(sem), 2)
        self.assertTrue(all(c["motivo_sem_grounding"] for c in sem))

    def test_pii_nao_vaza_na_fila_mas_verificacao_continua(self):
        line = ("Clínica Alfa pendente, contato sintetico@exemplo.com "
                "ou (71) 99999-0000 no cadastro sintético.")
        cand = by_tipo(extract([line]), "status")[0]
        fila = json.dumps(cand, ensure_ascii=False)
        self.assertNotIn("sintetico@exemplo.com", fila)
        self.assertNotIn("99999-0000", fila)
        self.assertIn("[e-mail redigido]", cand["trecho"])
        self.assertIn("[telefone redigido]", cand["trecho"])
        # offsets + hash verificam contra a fonte original, sem expor PII
        self.assertTrue(ext.verify_grounding(cand, [line]))

    def test_grounding_sobre_pii_redige_trecho_e_hash_verifica(self):
        line = "contato sintetico@exemplo.com registrado ontem à tarde"
        inicio = line.index("sintetico@exemplo.com")
        fim = inicio + len("sintetico@exemplo.com")
        cand = {"grounding": ext.make_grounding(ARQUIVO, 1, line, inicio, fim)}
        self.assertEqual(cand["grounding"]["trecho_redigido"],
                         "[e-mail redigido]")
        self.assertNotIn("sintetico@exemplo.com",
                         json.dumps(cand, ensure_ascii=False))
        self.assertTrue(ext.verify_grounding(cand, [line]))

    def test_preco_e_data_tambem_grounded(self):
        lines = ["Clínica Beta cobrou R$ 997 no piloto sintético de "
                 "14/01/2027 para teste."]
        cands = extract(lines)
        for tipo in ("preco", "data"):
            cand = by_tipo(cands, tipo)[0]
            self.assertTrue(ext.verify_grounding(cand, lines), tipo)
            g = cand["grounding"]
            self.assertIn("Clínica Beta", lines[0][g["inicio"]:g["fim"]])


    def test_linha_indentada_offsets_na_linha_crua(self):
        # regressão da revisão Gemini: span é na linha crua, não na stripada
        lines = ["  - Clínica Alfa ficou pendente depois da visita."]
        cand = by_tipo(extract(lines), "status")[0]
        g = cand["grounding"]
        self.assertEqual(lines[0][g["inicio"]:g["fim"]],
                         "Clínica Alfa ficou pendente")
        self.assertTrue(ext.verify_grounding(cand, lines))
        # e não derruba a extração quando o span encosta no fim da linha
        curta = ["  - Clínica Alfa ficou pendente"]
        self.assertTrue(by_tipo(extract(curta), "status"))

    def test_email_com_hifen_e_truncado_nao_vazam(self):
        line = ("Clínica Alfa pendente, falar com "
                "maria@sub.clinica-alfa.com.br hoje cedo.")
        cand = by_tipo(extract([line]), "status")[0]
        self.assertNotIn("clinica-alfa", cand["trecho"])
        self.assertNotIn("maria@", json.dumps(cand, ensure_ascii=False))
        # entidade casando dentro do domínio corta o e-mail na borda do span
        line2 = "Status pendente enviado para maria.silva@alfa.com.br ontem."
        cands = ext.extract_candidates([(ARQUIVO, [line2])], {"alfa": "alfa"})
        for cand in cands:
            self.assertNotIn("maria.silva",
                             json.dumps(cand, ensure_ascii=False))

    def test_hash_truncado_abaixo_do_padrao_falha(self):
        lines = ["A Clínica Alfa ficou pendente depois da visita de ontem."]
        cand = by_tipo(extract(lines), "status")[0]
        cand["grounding"]["hash_trecho"] = cand["grounding"]["hash_trecho"][:8]
        self.assertFalse(ext.verify_grounding(cand, lines))

    def test_coocorrencia_dedupe_ordem_invertida(self):
        entities = {"alfa": "a", "beta": "b", "apelido alfa": "a"}
        lines = ["alfa conversou com beta sobre o plano sintético ontem.",
                 "beta conversou com apelido alfa sobre o plano ontem."]
        cands = by_tipo(ext.extract_candidates([(ARQUIVO, lines)], entities),
                        "coocorrencia")
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["ocorrencias"], 2)

    def test_partition_entrada_malformada_nao_quebra(self):
        afirmaveis, sem = ext.partition_grounded(
            [None, {"grounding": {"arquivo": ["a.md"]}}], {ARQUIVO: []})
        self.assertEqual(afirmaveis, [])
        self.assertEqual(len(sem), 2)


if __name__ == "__main__":
    unittest.main()
