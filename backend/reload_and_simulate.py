"""
Script one-off: recargar el banco de preguntas desde questions_new.tex,
borrar la simulación previa y correr una nueva simulación de 15.000 sesiones
para sobrepasar el doble de transiciones (>= 34k) sobre el nuevo banco
de 1100 preguntas.

Uso:
    cd backend && source venv/bin/activate && python reload_and_simulate.py
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Forzar la BD SQLite local (donde está el histórico). El .env apunta a Postgres
# por defecto pero esa instancia no está corriendo y los 19.542 raw transitions
# previos vivían en instance/quiz_app.db. Esto debe pasar ANTES de importar app.
_SQLITE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'instance', 'quiz_app.db'
)
os.environ['DATABASE_URL'] = f'sqlite:///{_SQLITE_PATH}'

from app import create_app
from models import (db, Question, User, QuizSession, Answer,
                    RawTransition, QuestionTransition, QuestionOutStats)
from preguntas_loader_simple import Preguntas
from simulation import run_simulation
from graph_engine import quiz_graph, DEFAULT_GRAPH_PATH


N_SESSIONS = 15000


def main():
    app = create_app(os.getenv('FLASK_ENV', 'development'))

    with app.app_context():
        t0 = time.time()

        # 0. Borrar pickle stale si existe
        if os.path.exists(DEFAULT_GRAPH_PATH):
            os.remove(DEFAULT_GRAPH_PATH)
            print(f"[0] Pickle viejo borrado: {DEFAULT_GRAPH_PATH}")

        # 1. Recargar el banco de preguntas desde questions_new.tex.
        #    Borrar la tabla preguntas + las tablas derivadas (que
        #    pueden referenciar question_ids que ya no existen).
        before_q = Question.query.count()
        print(f"[1] Recargando banco. Preguntas actuales en BD: {before_q}")
        RawTransition.query.delete(synchronize_session=False)
        QuestionTransition.query.delete(synchronize_session=False)
        QuestionOutStats.query.delete(synchronize_session=False)
        Question.query.delete(synchronize_session=False)
        db.session.commit()

        loaded = 0
        for qid, data in Preguntas.items():
            db.session.add(Question(
                question_id=qid,
                theme=data['tema'],
                difficulty=data['dif'],
                correct_answer=data['res'][0] if data['res'] else 'a',
                week=data['week'],
                content=json.dumps(data),
            ))
            loaded += 1
            if loaded % 200 == 0:
                db.session.commit()
        db.session.commit()
        print(f"[1] {loaded} preguntas cargadas desde questions_new.tex")

        # 2. Correr simulación. force=True borra las sesiones simuladas
        #    previas (NO toca a estudiantes reales). Al final llama
        #    rebuild_full() internamente.
        print(f"[2] Lanzando simulación: n_sessions={N_SESSIONS}")
        t_sim = time.time()
        sessions, answers, unique_pairs = run_simulation(
            db, User, Question, QuizSession, Answer,
            n_sessions=N_SESSIONS, force=True,
        )
        dt_sim = time.time() - t_sim
        print(f"[2] Simulación OK en {dt_sim/60:.1f} min:")
        print(f"    sesiones simuladas:  {sessions}")
        print(f"    answers creados:     {answers}")
        print(f"    pares únicos (TAB2): {unique_pairs}")

        # 3. Sanity: contar TABLA 1 directamente
        raw_count = RawTransition.query.count()
        qt_count  = QuestionTransition.query.count()
        print(f"[3] TABLA 1 (RawTransition) total: {raw_count}")
        print(f"[3] TABLA 2 (QuestionTransition) total: {qt_count}")

        # 4. Construir grafo y persistir pickle
        quiz_graph.G = None
        quiz_graph.build(db, Question)
        print(f"[4] Grafo construido. Pickle: {DEFAULT_GRAPH_PATH}")
        print(f"    existe en disco: {os.path.exists(DEFAULT_GRAPH_PATH)}")

        # 5. Health del grafo
        h = quiz_graph.get_health()
        print("[5] Health del grafo:")
        print(json.dumps(h, indent=2, default=str))

        # 6. Veredicto
        objetivo = 34000
        ok = raw_count >= objetivo
        print()
        print("=" * 64)
        print(f"OBJETIVO: >= {objetivo} transiciones en TABLA 1")
        print(f"ACTUAL:   {raw_count} transiciones  → {'CUMPLIDO ✓' if ok else 'NO CUMPLIDO ✗'}")
        print(f"Tiempo total: {(time.time()-t0)/60:.1f} min")
        print("=" * 64)
        return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
