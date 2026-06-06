"""
Verificación end-to-end del loop-back de la red bayesiana.

Qué prueba (todo contra las rutas REALES de quiz_routes.py vía test client):

  1. Que el grafo se construye y los pesos Laplace son correctos.
  2. Que /api/quiz/next NO devuelve preguntas al azar cuando hay grafo
     (incluido el fix del lazy-build bajo gunicorn).
  3. Que, tras fallar una pregunta, Dijkstra traza la "vuelta" de menor
     peso de regreso a ella y /next devuelve el primer salto del camino.
  4. Que el bucle CIERRA: cuando ya se recorrieron los pasos intermedios,
     /next vuelve a presentar la propia pregunta fallada.

Es autocontenido: usa una BD sqlite temporal (NO toca producción). Corre con:

    cd backend && source venv/bin/activate && python verify_loopback.py
"""
import os
import json
import tempfile

# La BD temporal debe fijarse ANTES de importar app/config (config lee
# os.environ al importarse). Así no tocamos quiz_app.db ni Railway.
_TMP_DB = os.path.join(tempfile.gettempdir(), "verify_loopback.db")
if os.path.exists(_TMP_DB):
    os.remove(_TMP_DB)
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DB}"
os.environ.setdefault("JWT_SECRET_KEY", "verify-loopback-secret")

# `app` a nivel de módulo se crea con config 'production' (igual que gunicorn):
# NO construye el grafo al arrancar. Eso es justo lo que queremos ejercitar.
from app import app                                    # noqa: E402
from models import db, User, Question, QuestionTransition  # noqa: E402
from graph_pipeline import edge_weight                 # noqa: E402
from graph_engine import quiz_graph                    # noqa: E402

STUDENT_NUMBER = "loopback_student"
PASSWORD = "test123"

# Grafo de juguete: ciclo 1 -> 2 -> 3 -> 4 -> 5 -> 1.
# (from, to): (n total_transiciones, c total_correctas)  -- mismos valores
# que el fixture tests/fixtures/toy_dataset.py.
TOY_EDGES = {
    (1, 2): (2, 2),
    (2, 3): (2, 1),
    (3, 4): (1, 0),
    (4, 5): (1, 0),
    (5, 1): (1, 1),
}


def hr(title):
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def seed():
    """Estudiante + 5 preguntas + TABLA 2 (transiciones agregadas con peso)."""
    db.drop_all()
    db.create_all()

    student = User(student_number=STUDENT_NUMBER, role="student", name="Loopback Test")
    student.set_password(PASSWORD)
    db.session.add(student)

    for qid in range(1, 6):
        body = (f"Enunciado de la pregunta {qid}."
                "\\begin{enumerate}\\item a) correcta\\item b) incorrecta\\end{enumerate}")
        db.session.add(Question(
            question_id=qid, theme="test", difficulty=1,
            correct_answer="a", week=1, content=json.dumps({"body_latex": body}),
        ))

    # TABLA 2: una fila por arista, con peso = -ln((c+1)/(n+2)) (función real).
    for (y, x), (n, c) in TOY_EDGES.items():
        db.session.add(QuestionTransition(
            question_from_id=y, question_to_id=x,
            total_transiciones=n, total_correctas=c, peso=edge_weight(c, n),
        ))
    db.session.commit()


def print_weights():
    hr("TAREA 4 — Pesos de las aristas (Laplace, -ln((c+1)/(n+2)))")
    quiz_graph.G = None
    quiz_graph.build(db, Question)
    print(f"Grafo: {quiz_graph._node_count} nodos, {quiz_graph._edge_count} aristas\n")
    for (y, x), (n, c) in sorted(TOY_EDGES.items()):
        peso = quiz_graph.G[y][x]["weight"]
        assert peso >= 0, "PESO NEGATIVO — bug"
        print(f"  {y} -> {x}:  n={n} c={c}  p=(c+1)/(n+2)={ (c+1)/(n+2):.4f}  peso={peso:.5f}")
    print("\n  Todos los pesos >= 0  ✓")


def show_dijkstra(src, tgt):
    """Imprime el camino de menor peso src->tgt con desglose por arista."""
    res = quiz_graph.get_shortest_path(src, tgt)
    if not res["found"]:
        print(f"  (sin camino {src} -> {tgt})")
        return res
    path = res["path"]
    print(f"  Camino Dijkstra {src} -> {tgt}: {' -> '.join(map(str, path))}")
    for a, b in zip(path, path[1:]):
        print(f"      arista {a}->{b}  peso={quiz_graph.G[a][b]['weight']:.5f}")
    print(f"  Peso total acumulado = {res['total_weight']:.5f}")
    return res


def auth_headers(client):
    r = client.post("/api/auth/login",
                    json={"student_number": STUDENT_NUMBER, "password": PASSWORD})
    assert r.status_code == 200, f"login falló: {r.status_code} {r.get_json()}"
    return {"Authorization": f"Bearer {r.get_json()['access_token']}"}


def answer(client, headers, sid, qid, letter):
    r = client.post("/api/quiz/answer", headers=headers,
                    json={"session_id": sid, "question_id": qid, "user_answer": letter})
    assert r.status_code == 201, f"/answer falló: {r.status_code} {r.get_json()}"
    return r.get_json()["is_correct"]


def next_q(client, headers, sid):
    r = client.post("/api/quiz/next", headers=headers,
                    json={"session_id": sid, "total_questions": 10})
    assert r.status_code == 200, f"/next falló: {r.status_code} {r.get_json()}"
    return r.get_json()


def main():
    with app.app_context():
        seed()
        print_weights()

        client = app.test_client()
        # IMPORTANTE: simulamos gunicorn — invalidamos el grafo en memoria para
        # comprobar que /next lo reconstruye lazy y no cae al fallback random.
        quiz_graph.G = None

        headers = auth_headers(client)
        sid = client.post("/api/quiz/start", headers=headers,
                          json={"week": 1}).get_json()["session"]["id"]

        hr("FLUJO DEL ESTUDIANTE — falla q3 a propósito")
        c1 = answer(client, headers, sid, 1, "a")   # correcta
        c3 = answer(client, headers, sid, 3, "b")   # INCORRECTA (correcta es 'a')
        c5 = answer(client, headers, sid, 5, "a")   # correcta
        print(f"  q1 -> {'correcta' if c1 else 'incorrecta'}")
        print(f"  q3 -> {'correcta' if c3 else 'INCORRECTA  <-- pregunta fallada'}")
        print(f"  q5 -> {'correcta' if c5 else 'incorrecta'}  (posición actual: last_qid=5)")
        print("  wrong_qids que la ruta calcula = [3]   (fallada y no acertada)")

        hr("PASO 1 — /next debe dar el primer salto de la vuelta a q3")
        assert quiz_graph.G is None, "el grafo no debería estar construido aún"
        print("  Grafo en memoria antes de /next: None  (estado de un worker recién arrancado)")
        resp = next_q(client, headers, sid)
        got = resp["question"]["question_id"]
        assert quiz_graph.G is not None, "el grafo no se reconstruyó: /next iría al fallback random"
        print("  -> /next reconstruyó el grafo lazy (NO usó el fallback aleatorio)  ✓\n")
        show_dijkstra(5, 3)
        print("  (q1 ya fue contestada -> el primer salto NUEVO del camino es q2)\n")
        print(f"  /api/quiz/next devolvió question_id = {got}")
        ok1 = (got == 2)
        print("  Esperado 2  ->  " + ("PASS ✓" if ok1 else f"FAIL ✗ (devolvió {got})"))

        # El estudiante responde q2 (el paso intermedio de la vuelta).
        answer(client, headers, sid, 2, "a")

        hr("PASO 2 — el bucle CIERRA: /next reintenta la pregunta fallada q3")
        print("  Estado: contestadas {1,2,3,5}, last_qid=2, wrong_qids=[3]")
        show_dijkstra(2, 3)
        print("  (todos los pasos intermedios ya contestados -> se cierra el bucle en q3)\n")
        resp2 = next_q(client, headers, sid)
        got2 = resp2["question"]["question_id"]
        print(f"  /api/quiz/next devolvió question_id = {got2}")
        ok2 = (got2 == 3)
        print("  Esperado 3 (la fallada)  ->  " + ("PASS ✓" if ok2 else f"FAIL ✗ (devolvió {got2})"))

        hr("RESULTADO")
        if ok1 and ok2:
            print("  ✓ La red bayesiana NO está sacando preguntas al azar.")
            print("  ✓ El loop-back de Dijkstra y su cierre operan correctamente.")
        else:
            print("  ✗ Algo falló — revisar arriba.")
        print()
        return 0 if (ok1 and ok2) else 1


if __name__ == "__main__":
    raise SystemExit(main())
