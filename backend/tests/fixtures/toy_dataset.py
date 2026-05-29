"""
Dataset de juguete para validar el pipeline de transiciones a mano (Tarea 7).

5 preguntas (id 1..5), 5 usuarios sintéticos, 10 sesiones inventadas.

Cada fila de SESSIONS = (user_idx, [(question_id, is_correct), ...]).

Las sesiones se ordenan cronológicamente: la posición en la lista determina
qué sesión se procesa primero para el filtro de primer intento por
(user_id, question_to_id). Los reintentos que llegan después se descartan.

Sesiones:

    U1  S1:  [(1, T), (2, T), (3, F)]
    U1  S2:  [(2, F), (3, T)]            # (2→3) es REINTENTO para U1 (q3 ya destino en S1) → descartado
    U2  S3:  [(1, F), (2, T), (3, T)]
    U3  S4:  [(4, T), (5, F), (1, T)]
    U4  S5:  [(3, T), (4, F)]
    U2  S6:  [(4, F), (5, T)]            # q5 destino primera vez para U2 → (4→5) cuenta
    U3  S7:  [(2, T), (3, T)]            # q3 destino primera vez para U3 → (2→3) cuenta
    U4  S8:  [(1, T), (4, T), (5, T)]    # q4 reintento para U4 → (1→4) descartado; q5 nuevo → (4→5) cuenta
    U5  S9:  [(2, T), (4, F), (3, T)]    # U5 nuevo: ambos pares cuentan
    U5  S10: [(5, T), (3, T)]            # q3 reintento para U5 → (5→3) descartado

Transiciones esperadas en TABLA 1 (después del filtro de primer intento, en orden de sesión):
    S1:  (1→2, T), (2→3, F)
    S2:  ninguna (todos los destinos ya están vistos por U1)
    S3:  (1→2, T), (2→3, T)
    S4:  (4→5, F), (5→1, T)
    S5:  (3→4, F)
    S6:  (4→5, T)
    S7:  (2→3, T)
    S8:  (4→5, T)            # (1→4) descartado: U4 ya vio q4 destino en S5
    S9:  (2→4, F), (4→3, T)
    S10: ninguna (q3 ya destino para U5)

→ 12 filas en TABLA 1.

TABLA 2 (agregada por (Y, X)):
    (1,2): n=2  c=2          ← S1, S3
    (2,3): n=3  c=2          ← S1 (F), S3 (T), S7 (T)
    (4,5): n=3  c=2          ← S4 (F), S6 (T), S8 (T)
    (5,1): n=1  c=1          ← S4
    (3,4): n=1  c=0          ← S5
    (2,4): n=1  c=0          ← S9
    (4,3): n=1  c=1          ← S9

→ 7 aristas en TABLA 2.

Pesos esperados con Laplace (peso = -ln((c+1)/(n+2))):
    (1,2): -ln(3/4)   ≈ 0.28768
    (2,3): -ln(3/5)   ≈ 0.51083
    (4,5): -ln(3/5)   ≈ 0.51083
    (5,1): -ln(2/3)   ≈ 0.40546
    (3,4): -ln(1/3)   ≈ 1.09861
    (2,4): -ln(1/3)   ≈ 1.09861
    (4,3): -ln(2/3)   ≈ 0.40546

Cobertura: filtro de primer intento dentro y entre sesiones, c=0 (Laplace),
varias muestras por arista, ciclo 1→2→3→4→5→1 para Dijkstra y un camino
alternativo 1→2→4→3 que el shortest-path debe descartar por ser más caro.
"""
SESSIONS = [
    # (user_idx, [(question_id, is_correct), ...])
    (1, [(1, True),  (2, True),  (3, False)]),
    (1, [(2, False), (3, True)]),
    (2, [(1, False), (2, True),  (3, True)]),
    (3, [(4, True),  (5, False), (1, True)]),
    (4, [(3, True),  (4, False)]),
    (2, [(4, False), (5, True)]),
    (3, [(2, True),  (3, True)]),
    (4, [(1, True),  (4, True),  (5, True)]),
    (5, [(2, True),  (4, False), (3, True)]),
    (5, [(5, True),  (3, True)]),
]

# Resultado esperado de TABLA 2
EXPECTED_AGG = {
    (1, 2): {'n': 2, 'c': 2},
    (2, 3): {'n': 3, 'c': 2},
    (4, 5): {'n': 3, 'c': 2},
    (5, 1): {'n': 1, 'c': 1},
    (3, 4): {'n': 1, 'c': 0},
    (2, 4): {'n': 1, 'c': 0},
    (4, 3): {'n': 1, 'c': 1},
}

EXPECTED_RAW_COUNT = 12
EXPECTED_UNIQUE_PAIRS = 7
