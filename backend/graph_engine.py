"""
Graph-based question selection engine.

The question graph is built from the QuestionTransition table (TABLA 2),
which is populated by graph_pipeline.rebuild_full() / ingest_session() from
RawTransition (TABLA 1, fuente de verdad).

Each directed edge  Y → X  carries:
  - weight       : peso de Dijkstra = -ln((c+1)/(n+2))  (Laplace smoothing)
                   Es la columna 'peso' de QuestionTransition.
                   Siempre >= 0 y finito; sumable como peso de aristas.
  - p_correct    : P(correct at X | came from Y) = c / n
  - p_transition : P(X | Y) = n / total_salidas(Y)  (informativo, NO usado
                   como peso; viene de QuestionOutStats, una tabla legacy
                   mantenida solo para visualización)
  - n_transitions, n_correct : raw counts (= total_transiciones, total_correctas)

Selección de la siguiente pregunta (get_next_question), Bloque B:

  Política ACTIVA — "loop-back a la pregunta fallada". Si el estudiante
  falló una pregunta, Dijkstra traza el camino de menor peso (= mayor
  probabilidad acumulada de acierto) desde donde está de vuelta hacia esa
  pregunta fallada, y devolvemos el PRIMER salto del camino. La intención
  es "dar la vuelta" por preguntas intermedias que lo preparan para
  reintentar la fallada y esta vez acertarla. Es determinista (sin ε-greedy);
  solo cae a un fallback aleatorio en cold-start o si no hay camino.

  Política ALTERNATIVA (opción B, dejada COMENTADA) — "shortest-path
  lookahead": para cada candidato no contestado, distancia Dijkstra desde
  last_qid; se elige el más cercano y se devuelve el primer salto. Ver el
  bloque comentado en get_next_question / _next_lookahead.
"""
import os
import pickle
import random
import numpy as np
from collections import defaultdict

try:
    import networkx as nx
    NETWORKX_AVAILABLE = True
except ImportError:
    NETWORKX_AVAILABLE = False
    print("WARNING: networkx not installed. pip install networkx numpy")

# Minimum number of observed transitions for an edge to be included in the graph.
# With random selection across ~500 questions, most Y→X pairs appear only once —
# setting this to 1 keeps all observed transitions and gives a fully cross-theme graph.
MIN_TRANSITIONS = 1

# Default path para serialización en disco (Tarea 5). instance/ existe junto a
# la BD sqlite y queda fuera del repo por .gitignore en proyectos Flask.
DEFAULT_GRAPH_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'instance', 'quiz_graph.pkl'
)


def _in_testing():
    """True si corremos dentro de pytest (PYTEST_CURRENT_TEST se setea por test)
    o si la Flask app activa tiene TESTING=True. Evita que tests con sqlite
    in-memory escriban su grafo de juguete sobre el pickle real."""
    if os.environ.get('PYTEST_CURRENT_TEST'):
        return True
    try:
        from flask import current_app
        return bool(current_app.config.get('TESTING'))
    except Exception:
        return False


class QuizGraph:
    def __init__(self):
        self.G = None
        self._node_count = 0
        self._edge_count = 0
        self._transition_rows_used = 0

    # ------------------------------------------------------------------
    # Build
    # ------------------------------------------------------------------

    def build(self, db, Question, QuizSession=None, Answer=None):
        """
        Build the question graph from QuestionTransition / QuestionOutStats tables.

        Parameters QuizSession and Answer are kept for API compatibility but
        are no longer needed — the transition tables are the source of truth.
        """
        if not NETWORKX_AVAILABLE:
            print("networkx not available, skipping graph build")
            return False

        from models import QuestionTransition, QuestionOutStats

        transitions = QuestionTransition.query.all()
        if len(transitions) < MIN_TRANSITIONS:
            print(f"Not enough transition data ({len(transitions)} rows, "
                  f"need >= {MIN_TRANSITIONS}). Run seed-simulation first.")
            return False

        # Build a fast lookup: question_id → total_salidas
        out_stats = {
            row.question_id: row.total_salidas
            for row in QuestionOutStats.query.all()
        }

        # Load question metadata for node attributes
        questions = {q.question_id: q for q in Question.query.all()}

        G = nx.DiGraph()
        for qid, q in questions.items():
            G.add_node(qid, tema=q.theme, dificultad=q.difficulty, semana=q.week)

        edges_added = 0
        for t in transitions:
            if t.total_transiciones < MIN_TRANSITIONS:
                continue
            y = t.question_from_id
            x = t.question_to_id
            if y not in G or x not in G:
                continue

            total_salidas = out_stats.get(y, 0)
            p_transition  = (t.total_transiciones / total_salidas
                             if total_salidas > 0 else 0.0)
            p_correct     = (t.total_correctas / t.total_transiciones
                             if t.total_transiciones > 0 else 0.0)

            G.add_edge(
                y, x,
                weight        = t.peso,            # Dijkstra-ready
                n_transitions = t.total_transiciones,
                n_correct     = t.total_correctas,
                p_transition  = round(p_transition, 4),
                p_correct     = round(p_correct, 4),
            )
            edges_added += 1

        self.G = G
        self._node_count = G.number_of_nodes()
        self._edge_count = G.number_of_edges()
        self._transition_rows_used = len(transitions)
        print(f"Graph built: {self._node_count} nodes, {self._edge_count} edges "
              f"from {self._transition_rows_used} transition rows.")
        # Persistir a disco (Tarea 5). Falla silenciosa si no se puede escribir.
        # No persistir en testing: los tests reconstruyen sobre sqlite in-memory
        # y no deben sobrescribir el pickle compartido de instance/.
        if not _in_testing():
            try:
                self.save()
            except Exception as e:
                print(f"WARNING: graph pickle no se pudo guardar: {e}")
        return True

    # ------------------------------------------------------------------
    # Serialización a disco (Tarea 5)
    # ------------------------------------------------------------------

    def save(self, path=DEFAULT_GRAPH_PATH):
        """
        Serializa el grafo a pickle. Guarda G más los contadores de status
        para que un proceso que cargue desde disco no tenga que reconstruir.
        """
        if self.G is None:
            raise RuntimeError("No graph to save (build it first).")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        payload = {
            'G': self.G,
            'node_count': self._node_count,
            'edge_count': self._edge_count,
            'transition_rows_used': self._transition_rows_used,
        }
        # Escritura atómica: tmp + rename para no dejar pickle corrupto
        # si el proceso se mata a la mitad.
        tmp = path + '.tmp'
        with open(tmp, 'wb') as f:
            pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
        return path

    def load(self, path=DEFAULT_GRAPH_PATH):
        """
        Carga el grafo serializado. True si tuvo éxito, False si el archivo
        no existe o está corrupto.
        """
        if not os.path.exists(path):
            return False
        try:
            with open(path, 'rb') as f:
                payload = pickle.load(f)
            self.G = payload['G']
            self._node_count = payload.get('node_count',
                                           self.G.number_of_nodes())
            self._edge_count = payload.get('edge_count',
                                           self.G.number_of_edges())
            self._transition_rows_used = payload.get('transition_rows_used', 0)
            return True
        except Exception as e:
            print(f"WARNING: graph pickle corrupto en {path}: {e}")
            self.G = None
            return False

    # ------------------------------------------------------------------
    # Next-question selection (no IRT)
    # ------------------------------------------------------------------

    def get_next_question(self, last_qid, asked_ids, available_qids,
                          performance=0.5, wrong_qids=None):
        """
        Selecciona la siguiente pregunta — política "loop-back a la fallada".

        wrong_qids: lista de question_ids que el estudiante falló y todavía no
            ha acertado, en orden cronológico (la más reciente al final).

        Estrategia (determinista):
          1. Cold-start (sin grafo, sin last_qid, o last_qid fuera del grafo)
             → elección aleatoria de las preguntas que quedan.
          2. Si hay una pregunta fallada alcanzable desde last_qid, Dijkstra
             traza el camino de menor peso last_qid → fallada y se devuelve el
             primer salto NO contestado (preparación). Si todo el camino ya se
             contestó salvo el objetivo, se cierra el bucle reintentando la
             pregunta fallada.
          3. Si no hay fallada con camino → fallback aleatorio de lo que quede.

        El parámetro `performance` queda por compatibilidad de firma; no se usa.
        """
        asked_set = set(asked_ids)
        remaining = [q for q in available_qids if q not in asked_set]

        # 1. Cold-start / sin información de grafo para last_qid.
        if self.G is None or last_qid is None or last_qid not in self.G:
            return random.choice(remaining) if remaining else None

        # 2. Loop-back Dijkstra hacia la pregunta fallada.
        target = self._pick_loopback_target(last_qid, wrong_qids)
        if target is not None:
            try:
                path = nx.shortest_path(self.G, source=last_qid,
                                        target=target, weight='weight')
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                path = None
            if path and len(path) >= 2:
                # Primer salto nuevo que prepara para reintentar la fallada.
                for nxt in path[1:]:
                    if nxt not in asked_set:
                        return nxt
                # Todo el camino ya fue contestado: cerrar el bucle reintentando
                # la pregunta fallada.
                return target

        # 3. Sin fallada alcanzable → fallback.
        return random.choice(remaining) if remaining else None

    def _pick_loopback_target(self, last_qid, wrong_qids):
        """
        Elige a qué pregunta fallada volver: la más reciente (último elemento
        de wrong_qids) que sea un nodo distinto de last_qid y alcanzable en el
        grafo desde last_qid.
        """
        if not wrong_qids or self.G is None:
            return None
        for q in reversed(list(wrong_qids)):
            if q != last_qid and q in self.G and nx.has_path(self.G, last_qid, q):
                return q
        return None

    # ------------------------------------------------------------------
    # OPCIÓN B (alternativa, DEJADA COMENTADA) — shortest-path lookahead
    # ------------------------------------------------------------------
    # Para activarla, reemplazar el cuerpo de get_next_question por una llamada
    # a _next_lookahead (y quitar la política loop-back de arriba).
    #
    # def _next_lookahead(self, last_qid, asked_ids, available_qids):
    #     """
    #     Para cada candidato X no contestado, distancia Dijkstra desde last_qid.
    #     Se elige el X de menor distancia (mayor probabilidad acumulada de
    #     acierto) y se devuelve el PRIMER salto del camino hacia él. Aprovecha
    #     transitividad cuando (last_qid → X) directo no existe pero hay un
    #     camino intermedio.
    #     """
    #     asked_set = set(asked_ids)
    #     remaining = [q for q in available_qids if q not in asked_set]
    #     if not remaining:
    #         return None
    #     if self.G is None or last_qid is None or last_qid not in self.G:
    #         return random.choice(remaining)
    #
    #     # Distancias de last_qid a todos los nodos alcanzables (un solo Dijkstra).
    #     dist, paths = nx.single_source_dijkstra(self.G, last_qid, weight='weight')
    #     best_qid, best_dist = None, float('inf')
    #     for x in remaining:
    #         d = dist.get(x)
    #         if d is not None and d < best_dist:
    #             best_qid, best_dist = x, d
    #     if best_qid is None:
    #         return random.choice(remaining)        # ningún candidato alcanzable
    #     path = paths[best_qid]                      # last_qid → ... → best_qid
    #     return path[1] if len(path) >= 2 else best_qid

    # ------------------------------------------------------------------
    # Status / introspection
    # ------------------------------------------------------------------

    def get_status(self):
        return {
            'built':               self.G is not None,
            'nodes':               self._node_count,
            'edges':               self._edge_count,
            'transition_rows_used': self._transition_rows_used,
        }

    # ------------------------------------------------------------------
    # Shortest path (Dijkstra) — usado por health check y futuro Bloque B
    # ------------------------------------------------------------------

    def get_shortest_path(self, source, target):
        """
        Camino más corto de source a target usando 'weight' (= peso Laplace).
        Devuelve dict con keys: path (lista), total_weight (float), found (bool).
        """
        if not self.G or source not in self.G or target not in self.G:
            return {'found': False, 'path': [], 'total_weight': None}
        try:
            path = nx.shortest_path(self.G, source=source, target=target,
                                    weight='weight')
            total = nx.shortest_path_length(self.G, source=source, target=target,
                                            weight='weight')
            return {'found': True, 'path': list(path), 'total_weight': float(total)}
        except nx.NetworkXNoPath:
            return {'found': False, 'path': [], 'total_weight': None}
        except nx.NodeNotFound:
            return {'found': False, 'path': [], 'total_weight': None}

    # ------------------------------------------------------------------
    # Health: aislados, distribución de grado, prueba de Dijkstra
    # ------------------------------------------------------------------

    def get_health(self, sample_dijkstra=True):
        if not self.G:
            return {'built': False}

        G = self.G
        in_deg  = [d for _, d in G.in_degree()]
        out_deg = [d for _, d in G.out_degree()]
        isolated = [n for n in G.nodes()
                    if G.in_degree(n) == 0 and G.out_degree(n) == 0]

        weights = [d.get('weight', 0.0) for _, _, d in G.edges(data=True)]
        weight_stats = {}
        if weights:
            weight_stats = {
                'min':  round(float(min(weights)), 4),
                'max':  round(float(max(weights)), 4),
                'mean': round(float(np.mean(weights)), 4),
                'any_negative':   any(w < 0 for w in weights),
                'any_non_finite': any(not np.isfinite(w) for w in weights),
            }

        dijkstra_probe = None
        if sample_dijkstra and G.number_of_edges() > 0:
            # Pick a random connected (source, target) pair: source is any node
            # with outgoing edges, target is one of its reachable descendants.
            sources_with_out = [n for n in G.nodes() if G.out_degree(n) > 0]
            if sources_with_out:
                src = random.choice(sources_with_out)
                reachable = set(nx.descendants(G, src))
                reachable.discard(src)
                if reachable:
                    tgt = random.choice(list(reachable))
                    dijkstra_probe = {
                        'source': src,
                        'target': tgt,
                        **self.get_shortest_path(src, tgt),
                    }

        def _stat(arr):
            if not arr:
                return {'min': 0, 'max': 0, 'mean': 0.0}
            return {'min': int(min(arr)), 'max': int(max(arr)),
                    'mean': round(float(np.mean(arr)), 2)}

        return {
            'built': True,
            'nodes': G.number_of_nodes(),
            'edges': G.number_of_edges(),
            'isolated_nodes': {
                'count': len(isolated),
                'sample': isolated[:20],
            },
            'in_degree':  _stat(in_deg),
            'out_degree': _stat(out_deg),
            'weight_stats': weight_stats,
            'dijkstra_probe': dijkstra_probe,
        }

    # ------------------------------------------------------------------
    # Visualization helpers (unchanged API)
    # ------------------------------------------------------------------

    def get_viz_data(self, max_edges=800):
        if not self.G:
            return {'nodes': [], 'edges': [], 'total_edges': 0}

        nodes = [
            {'id': n, 'tema': d.get('tema', ''),
             'dificultad': d.get('dificultad', 1), 'semana': d.get('semana', 0)}
            for n, d in self.G.nodes(data=True)
        ]
        all_edges = [
            {'source': u, 'target': v,
             'n_transitions': d.get('n_transitions', 0),
             'n_correct':     d.get('n_correct', 0),
             'p_correct':     d.get('p_correct', 0),
             'p_transition':  d.get('p_transition', 0)}
            for u, v, d in self.G.edges(data=True)
        ]
        all_edges.sort(key=lambda e: e['n_transitions'], reverse=True)
        return {'nodes': nodes, 'edges': all_edges[:max_edges], 'total_edges': len(all_edges)}

    def get_topic_graph(self):
        if not self.G:
            return {'nodes': [], 'edges': []}

        topic_agg  = defaultdict(lambda: {'n': 0, 'n_correct': 0})
        topic_sizes = defaultdict(int)

        for n, d in self.G.nodes(data=True):
            t = d.get('tema')
            if t:
                topic_sizes[t] += 1

        for u, v, d in self.G.edges(data=True):
            tu = self.G.nodes[u].get('tema')
            tv = self.G.nodes[v].get('tema')
            if tu and tv:
                topic_agg[(tu, tv)]['n']         += d.get('n_transitions', 0)
                topic_agg[(tu, tv)]['n_correct'] += d.get('n_correct', 0)

        nodes = [{'id': t, 'size': topic_sizes[t]} for t in sorted(topic_sizes)]
        edges = [
            {'source': tu, 'target': tv,
             'n_transitions': agg['n'],
             'p_correct': round(agg['n_correct'] / agg['n'], 3) if agg['n'] > 0 else 0}
            for (tu, tv), agg in topic_agg.items() if agg['n'] > 0
        ]
        return {'nodes': nodes, 'edges': edges}

    def get_transition_matrix(self):
        if not self.G:
            return {'matrix': [], 'labels': []}

        diffs = sorted(set(
            d.get('dificultad') for _, d in self.G.nodes(data=True)
            if d.get('dificultad') is not None
        ))
        counts = defaultdict(lambda: defaultdict(int))
        for u, v, d in self.G.edges(data=True):
            du = self.G.nodes[u].get('dificultad')
            dv = self.G.nodes[v].get('dificultad')
            if du is not None and dv is not None:
                counts[du][dv] += d.get('n_transitions', 0)

        matrix = []
        for d_from in diffs:
            total = sum(counts[d_from].values())
            row = [
                round(counts[d_from][d_to] / total, 3) if total > 0 else 0
                for d_to in diffs
            ]
            matrix.append(row)
        return {'matrix': matrix, 'labels': [str(d) for d in diffs]}

    def get_topic_stats(self):
        if not self.G:
            return []

        topics = defaultdict(list)
        for n, d in self.G.nodes(data=True):
            t = d.get('tema')
            if t:
                topics[t].append(n)

        stats = []
        for tema, nodes in topics.items():
            subG    = self.G.subgraph(nodes)
            n_nodes = subG.number_of_nodes()
            n_edges = subG.number_of_edges()
            density = nx.density(subG) if n_nodes > 1 else 0
            p_corrects = [d.get('p_correct', 0) for _, _, d in subG.edges(data=True)]
            avg_p_correct = round(float(np.mean(p_corrects)), 3) if p_corrects else 0
            stats.append({
                'tema': tema, 'n_nodes': n_nodes, 'n_edges': n_edges,
                'density': round(float(density), 4), 'avg_p_correct': avg_p_correct,
            })
        stats.sort(key=lambda x: x['density'], reverse=True)
        return stats

    def get_node_neighborhood(self, question_id, top_k=10):
        if not self.G or question_id not in self.G:
            return []

        neighbors = [
            {'question_id': v,
             'n_transitions': d.get('n_transitions', 0),
             'n_correct':     d.get('n_correct', 0),
             'p_transition':  d.get('p_transition', 0),
             'p_correct':     d.get('p_correct', 0),
             'dificultad':    self.G.nodes[v].get('dificultad'),
             'tema':          self.G.nodes[v].get('tema')}
            for _, v, d in self.G.out_edges(question_id, data=True)
        ]
        neighbors.sort(key=lambda x: x['p_transition'], reverse=True)
        return neighbors[:top_k]

    def get_question_network(self, week=None, tema=None, difficulty=None, max_edges=100000):
        if not self.G:
            return {'nodes': [], 'edges': [], 'total_nodes': 0, 'total_edges': 0}

        filtered = [
            n for n, d in self.G.nodes(data=True)
            if (week       is None or d.get('semana')     == week)
            and (tema      is None or d.get('tema')       == tema)
            and (difficulty is None or d.get('dificultad') == difficulty)
        ]
        filtered_set = set(filtered)

        nodes = [
            {'id': n,
             'tema':      self.G.nodes[n].get('tema', ''),
             'dificultad': self.G.nodes[n].get('dificultad', 1),
             'semana':    self.G.nodes[n].get('semana', 0),
             'degree':    self.G.degree(n)}
            for n in filtered
        ]
        all_edges = [
            {'source': u, 'target': v,
             'n_transitions': d.get('n_transitions', 0),
             'n_correct':     d.get('n_correct', 0),
             'p_correct':     d.get('p_correct', 0),
             'p_transition':  d.get('p_transition', 0)}
            for u, v, d in self.G.edges(data=True)
            if u in filtered_set and v in filtered_set
        ]
        all_edges.sort(key=lambda e: e['n_transitions'], reverse=True)

        return {
            'nodes':       nodes,
            'edges':       all_edges[:max_edges],
            'total_nodes': len(nodes),
            'total_edges': len(all_edges),
        }


# Module-level singleton used by routes and quiz engine
quiz_graph = QuizGraph()
