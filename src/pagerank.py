"""Personalized PageRank ponderado como motor de ativação complementar.

Ideia absorvida do HippoRAG (licença MIT): usar Personalized PageRank
sobre o grafo de memória para recuperar nós associados às sementes da
consulta. Só o algoritmo foi absorvido — esta é uma reimplementação
própria em stdlib, sem código copiado e sem o embedder deles. Ver
``docs/pagerank-ativacao.md`` para crédito e limites.

Diferença para ``schema.activate()``:
- ``activate()`` é propagação por saltos com hub damping explícito
  (``1/log(2+grau)``), poda top-K por salto e ganho máximo por nó:
  rápido, local, mas o resultado depende do número de saltos e um nó
  alcançado por vários caminhos não acumula evidência.
- Aqui o resultado é a distribuição estacionária de um passeio
  aleatório com reinício nas sementes: a massa recircula até convergir
  e caminhos múltiplos acumulam. A normalização da transição dilui a
  propagação *através* do hub (cada folha dele recebe pouco), mas não
  pune o hub em si: num grafo não-direcionado a massa das folhas volta
  para ele, então hub ligado tão forte quanto um vizinho comum pode
  vencê-lo — contra dominância do hub, o damping explícito de
  ``activate()`` é mais forte. Custa iterar até a tolerância, mas não
  tem parâmetro de saltos nem poda intermediária.

Regras do repo respeitadas: só fatos afirmáveis propagam (confiança
>= 0,8 e vigentes na data, via ``schema.asserted_edges``); peso é
saliência, nunca verdade; nada é apagado nem escrito — leitura pura.
"""
import math
from collections.abc import Mapping

import schema


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _finite_float(value):
    """float finito ou None (int gigante transborda em float()/isfinite)."""
    if not _is_number(value):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _personalization(db, seeds):
    """Vetor de personalização normalizado a partir das sementes.

    ``seeds`` pode ser um iterável de ids (peso igual; repetições
    acumulam peso) ou um mapeamento ``id -> peso`` positivo. Semente
    inexistente no banco é recusada: personalizar para um nó que não
    existe esconderia erro de digitação/apelido não resolvido.
    """
    if isinstance(seeds, Mapping):
        items = list(seeds.items())
    elif isinstance(seeds, (str, bytes)):
        raise ValueError("seeds deve ser iterável de ids ou mapeamento "
                         "id->peso, não uma string única")
    else:
        try:
            items = [(seed, 1.0) for seed in seeds]
        except TypeError:
            raise ValueError("seeds deve ser iterável de ids ou "
                             "mapeamento id->peso") from None
    weights = {}
    for seed, weight in items:
        if not isinstance(seed, str) or not seed:
            raise ValueError(f"semente inválida: {seed!r}")
        number = _finite_float(weight)
        if number is None or number <= 0:
            raise ValueError(f"peso de semente deve ser finito e > 0: "
                             f"{seed!r}={weight!r}")
        weights[seed] = weights.get(seed, 0.0) + number
    if not weights:
        raise ValueError("pelo menos uma semente é necessária")
    known = {row["id"] for row in db.execute(
        "SELECT id FROM nodes WHERE id IN (%s)"
        % ",".join("?" * len(weights)), tuple(weights))}
    missing = sorted(set(weights) - known)
    if missing:
        raise ValueError(f"semente(s) inexistente(s): {missing}")
    # Escala pelo maior peso antes de somar: pesos como 1e308 + 1e308
    # transbordariam a soma para inf e zerariam o vetor inteiro.
    scale = max(weights.values())
    scaled = {seed: weights[seed] / scale for seed in sorted(weights)}
    total = sum(scaled.values())
    return {seed: weight / total for seed, weight in scaled.items()}


def _validate_params(damping, tol, max_iter, top_k):
    damping = _finite_float(damping)
    if damping is None or not 0.0 < damping < 1.0:
        raise ValueError("damping deve estar no intervalo aberto (0, 1)")
    tol = _finite_float(tol)
    if tol is None or tol <= 0:
        raise ValueError("tol deve ser finita e > 0")
    if not isinstance(max_iter, int) or isinstance(max_iter, bool) \
            or max_iter < 1:
        raise ValueError("max_iter deve ser inteiro >= 1")
    if top_k is not None and (not isinstance(top_k, int)
                              or isinstance(top_k, bool) or top_k < 1):
        raise ValueError("top_k deve ser None ou inteiro >= 1")
    return damping, tol


def _weighted_adjacency(db, at_date, seed_ids):
    """Grafo não-direcionado ponderado só com fatos afirmáveis.

    Peso da aresta é o ``effective_weight`` de ``learning_state`` quando
    existe (aprendizado governado manda na saliência), senão o
    ``weight`` da aresta. Peso efetivo é limitado a [0, 1] — o domínio
    de saliência do schema — e aresta com peso final <= 0 não propaga
    (mas o fato continua no banco; nada é apagado). Arestas paralelas
    entre o mesmo par (relações diferentes) somam.
    """
    edges = schema.asserted_edges(db, at_date)
    learned = {}
    if edges:
        learned = {row["edge_id"]: row["effective_weight"] for row in
                   db.execute("SELECT edge_id, effective_weight "
                              "FROM learning_state")}
    adjacency = {seed: {} for seed in seed_ids}
    # Ordem fixa por edge_id: asserted_edges ordena por peso e empates
    # no SQL não têm ordem garantida; sem isto a soma de arestas
    # paralelas (ponto flutuante não-associativo) variaria entre runs.
    for edge in sorted(edges, key=lambda e: e["edge_id"]):
        raw = _finite_float(learned.get(edge["edge_id"], edge["weight"]))
        if raw is None:
            continue  # peso corrompido não propaga nem quebra o passeio
        weight = min(1.0, max(0.0, raw))
        if weight <= 0.0:
            continue
        src, dst = edge["src"], edge["dst"]
        adjacency.setdefault(src, {})
        adjacency.setdefault(dst, {})
        adjacency[src][dst] = adjacency[src].get(dst, 0.0) + weight
        if dst != src:  # sinapse propaga nos dois sentidos, como activate()
            adjacency[dst][src] = adjacency[dst].get(src, 0.0) + weight
    # Nós e vizinhos em ordem de id: a iteração de potência soma em
    # ponto flutuante, e ordem dependente de set/SQL variaria em 1 ULP
    # entre processos, podendo inverter empates exatos.
    return {node: dict(sorted(adjacency[node].items()))
            for node in sorted(adjacency)}


def personalized_pagerank(db, seeds, at_date, damping=0.85, tol=1e-6,
                          max_iter=100, top_k=None):
    """Ranking por Personalized PageRank a partir das sementes.

    ``seeds``: iterável de ids de nós (peso igual; repetição acumula)
    ou mapeamento ``id -> peso`` positivo; o vetor de personalização é
    normalizado para somar 1. ``at_date`` (``YYYY-MM-DD``) fixa quais
    fatos estão vigentes; só propagam fatos afirmáveis (confiança
    >= 0,8 e vigentes). ``damping`` em (0, 1) é a probabilidade de
    seguir uma sinapse em vez de reiniciar numa semente.

    Iteração de potência até a variação L1 entre iterações ficar
    abaixo de ``tol`` ou bater ``max_iter`` (nesse caso devolve a
    última distribuição, sem fingir convergência). Nó pendente
    (dangling: semente sem sinapse afirmável, ou só com peso zero) não
    vaza massa: a massa dele volta às sementes na proporção da
    personalização, como o reinício.

    Retorna lista de ``(node_id, score)`` ordenada por score
    decrescente, desempate por id — determinística entre execuções.
    Inclui as sementes e os nós com score > 0; nó só ligado por fato
    de baixa confiança ou expirado, ou em componente sem caminho até
    uma semente, fica ausente (score exatamente zero é ruído de
    recuperação, não lembrança). Sem ``top_k``, os scores somam 1
    (a menos do erro de ``tol``).
    """
    damping, tol = _validate_params(damping, tol, max_iter, top_k)
    personalization = _personalization(db, seeds)
    adjacency = _weighted_adjacency(db, at_date, personalization)
    out_weight = {node: sum(neighbors.values())
                  for node, neighbors in adjacency.items()}

    rank = {node: personalization.get(node, 0.0) for node in adjacency}
    for _ in range(max_iter):
        dangling = sum(rank[node] for node in adjacency
                       if out_weight[node] <= 0.0)
        # Reinício + massa pendente voltam às sementes.
        restart = (1.0 - damping) + damping * dangling
        new_rank = {node: restart * personalization.get(node, 0.0)
                    for node in adjacency}
        for node, neighbors in adjacency.items():
            total = out_weight[node]
            if total <= 0.0 or rank[node] == 0.0:
                continue
            share = damping * rank[node] / total
            for neighbor, weight in neighbors.items():
                new_rank[neighbor] += share * weight
        delta = sum(abs(new_rank[node] - rank[node]) for node in adjacency)
        rank = new_rank
        if delta < tol:
            break

    ordered = sorted((item for item in rank.items() if item[1] > 0.0),
                     key=lambda kv: (-kv[1], kv[0]))
    return ordered if top_k is None else ordered[:top_k]
