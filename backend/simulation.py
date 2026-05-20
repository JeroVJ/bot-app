"""
Simulación: genera sesiones de quiz sintéticas para bootstrappear el grafo
antes de tener suficientes datos de estudiantes reales.

Modelo del estudiante (logit / Rasch simplificado):
    skill_θ   ~ N(0, 0.7)             (habilidad base del estudiante)
    diff_β(q) = DIFFICULTY_LOGIT[q.difficulty]
    practice(q)= LEARN_PER_PRACTICE * #preguntas_previas_del_mismo_tema
                 (cap en MAX_PRACTICE_BONUS)
    p_correct = sigmoid(θ + practice − β)

Esto hace que:
  - Preguntas fáciles tengan p_correct alto → arista Y→X liviana → atractiva
    como paso para llegar a X.
  - Práctica previa en el tema baja la dificultad efectiva: la arista Y→X,
    si Y y X comparten tema, agrega "práctica" antes de llegar a X y por
    eso su p_correct agregado es mayor que el de saltar de un tema distinto.

Sin esa estructura el Dijkstra es ruido: ver MODULO_GRAFO.md "Modelo de
simulación".

Secuenciación: con probabilidad SAME_THEME_PROB la siguiente pregunta de
la sesión se toma del mismo tema que la anterior. Eso crea clusters
densos de aristas dentro de cada tema, que son los caminos cortos que
Dijkstra debe poder recuperar.

Otras decisiones:
- Un USUARIO SINTÉTICO por sesión (role='simulacion') para que el filtro
  "primer intento por (user_id, question_id)" no descarte casi todas las
  transiciones.
- Tras poblar Answers se invoca graph_pipeline.rebuild_full() para
  reconstruir TABLA 1 y TABLA 2 incluyendo los datos reales que ya hubiera.
- _clear_sim_data borra SOLO sesiones/respuestas de usuarios sim; nunca
  toca datos reales.
"""
import math
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np

N_SESSIONS_DEFAULT = 3000
MIN_PREG = 5
MAX_PREG = 10

SIM_ROLE = 'simulacion'
SIM_USER_PREFIX = 'sim_'   # student_number = sim_0000001, sim_0000002, ...

# Hash placeholder: los usuarios sim nunca hacen login. Saltar bcrypt aquí
# es lo que mantiene la simulación dentro del timeout de gunicorn (3000
# llamadas a bcrypt cost=12 = 10-20 minutos, vs 180s de timeout).
SIM_PASSWORD_HASH = '!sim-account-no-login!'

# Dificultad → desplazamiento en escala logit. Valores calibrados para que
# un estudiante con θ=0 (promedio) tenga ~73% en dificultad 1 y ~23% en
# dificultad 5, dejando margen para que la práctica mueva el resultado.
DIFFICULTY_LOGIT = {1: -1.0, 2: -0.5, 3: 0.0, 4: 0.5, 5: 1.0}

# Probabilidad de quedarse en el mismo tema al elegir la siguiente pregunta.
SAME_THEME_PROB = 0.65

# Ganancia logit por cada pregunta del mismo tema vista antes en la sesión.
LEARN_PER_PRACTICE = 0.12
MAX_PRACTICE_BONUS = 0.70  # cap para que la práctica no domine la dificultad


def _sigmoid(x):
    return 1.0 / (1.0 + math.exp(-x))


def _pick_next_qid(rng, by_theme, q_ids_all, asked, last_theme):
    """
    Elige la siguiente pregunta de la sesión. Con probabilidad SAME_THEME_PROB
    intenta mantenerse en `last_theme`; si ya no quedan preguntas de ese tema
    disponibles, salta a cualquier otro tema. Devuelve None si no hay más.
    """
    remaining = [q for q in q_ids_all if q not in asked]
    if not remaining:
        return None
    if last_theme is not None and rng.random() < SAME_THEME_PROB:
        same = [q for q in by_theme.get(last_theme, []) if q not in asked]
        if same:
            return int(rng.choice(same))
    return int(rng.choice(remaining))


def _clear_sim_data(db, User, QuizSession, Answer):
    """
    Borra todas las QuizSessions y Answers de usuarios con role='simulacion'.
    NO borra a los usuarios sintéticos: se reusan si caben, se crean nuevos
    si faltan.

    RawTransition (TABLA 1) tiene un FK session_id → quiz_sessions, así que
    sus filas de simulación deben borrarse ANTES que las sesiones o Postgres
    rechaza el DELETE con ForeignKeyViolation. QuestionTransition y
    QuestionOutStats no tienen FK y se reconstruyen enteras en rebuild_full().
    """
    from models import RawTransition

    sim_user_ids = [u.id for u in User.query.filter_by(role=SIM_ROLE).all()]
    if not sim_user_ids:
        return 0

    session_ids = [s.id for s in QuizSession.query.filter(
        QuizSession.user_id.in_(sim_user_ids)
    ).all()]
    if not session_ids:
        return 0

    # Orden importante: primero los hijos (Answer, RawTransition) y luego la
    # sesión, para no violar los FK.
    Answer.query.filter(Answer.session_id.in_(session_ids)).delete(synchronize_session=False)
    RawTransition.query.filter(RawTransition.user_id.in_(sim_user_ids)).delete(synchronize_session=False)
    QuizSession.query.filter(QuizSession.id.in_(session_ids)).delete(synchronize_session=False)
    db.session.commit()
    print(f"Deleted {len(session_ids)} old simulation sessions from "
          f"{len(sim_user_ids)} simulation users.")
    return len(session_ids)


def _ensure_sim_users(db, User, n_needed, rng):
    """Asegura que existan al menos n_needed usuarios sintéticos. Reusa los existentes."""
    existing = User.query.filter_by(role=SIM_ROLE).order_by(User.id).all()
    if len(existing) >= n_needed:
        return existing[:n_needed]

    next_idx = len(existing) + 1
    to_create = n_needed - len(existing)
    new_objs = [
        User(
            student_number=f"{SIM_USER_PREFIX}{next_idx + i:07d}",
            role=SIM_ROLE,
            name=f"Sim {next_idx + i}",
            email=f"{SIM_USER_PREFIX}{next_idx + i:07d}@sim.quiz.app",
            password_hash=SIM_PASSWORD_HASH,
        )
        for i in range(to_create)
    ]
    db.session.bulk_save_objects(new_objs)
    db.session.commit()
    print(f"Ensured {n_needed} simulation users "
          f"({len(existing)} reused, {to_create} created).")

    # Re-query para obtener las filas persistidas con su id asignado por la BD.
    return User.query.filter_by(role=SIM_ROLE).order_by(User.id).limit(n_needed).all()


def run_simulation(db, User, Question, QuizSession, Answer,
                   n_sessions=N_SESSIONS_DEFAULT, seed=42, force=False):
    """
    Genera n_sessions sesiones sintéticas y reconstruye el grafo.

    force=True borra sesiones simuladas previas antes de empezar.
    force=False omite la corrida si ya hay sesiones simuladas (idempotente).
    """
    # Guard idempotente
    if not force:
        existing = (db.session.query(QuizSession)
                    .join(User, QuizSession.user_id == User.id)
                    .filter(User.role == SIM_ROLE)
                    .count())
        if existing > 0:
            print(f"Simulation already ran ({existing} sim sessions). "
                  f"Pass force=True to re-run.")
            return existing, 0, 0

    # Limpiar simulación previa (NO toca datos reales)
    _clear_sim_data(db, User, QuizSession, Answer)

    questions = Question.query.all()
    if not questions:
        print("No questions found in DB. Run init_db.py first.")
        return 0, 0, 0
    q_ids = [q.question_id for q in questions]

    # Metadata para el modelo: tema y dificultad de cada pregunta.
    q_theme = {q.question_id: q.theme for q in questions}
    q_diff_logit = {q.question_id: DIFFICULTY_LOGIT.get(q.difficulty, 0.0)
                    for q in questions}
    by_theme = defaultdict(list)
    for qid, theme in q_theme.items():
        by_theme[theme].append(qid)

    rng = np.random.default_rng(seed)

    # Un usuario por sesión: garantiza que el filtro "primer intento" no
    # descarte el cruce cross-tema dentro de la simulación.
    sim_users = _ensure_sim_users(db, User, n_sessions, rng)

    base_time = datetime.utcnow() - timedelta(days=90)

    sessions_created = 0
    answers_created  = 0
    COMMIT_EVERY     = 300

    print(f"Running simulation: {n_sessions} sessions, "
          f"{len(q_ids)} questions, {len(sim_users)} sim users (one per session)...")

    answers_buf = []  # se vuelca con bulk_save_objects cada COMMIT_EVERY sesiones

    for i in range(n_sessions):
        # Habilidad base del estudiante en escala logit (~ ±2σ ⇒ skill ±1.4).
        skill = float(rng.normal(0.0, 0.7))
        session_len = int(np.clip(int(rng.integers(MIN_PREG, MAX_PREG + 1)),
                                  1, len(q_ids)))
        offset_hours = float(rng.uniform(0, 90 * 24))
        started_at   = base_time + timedelta(hours=offset_hours)

        user = sim_users[i]
        session_obj = QuizSession(
            user_id=user.id,
            week=None,
            theme=None,
            difficulty=None,
            started_at=started_at,
            completed_at=started_at + timedelta(minutes=session_len * 2),
            status='completed',
        )
        db.session.add(session_obj)
        db.session.flush()  # necesario: necesitamos session_obj.id para los Answer

        asked = set()
        practice = defaultdict(int)   # tema → #preguntas previas del mismo tema
        last_theme = None
        answered_at = started_at

        for order in range(session_len):
            qid = _pick_next_qid(rng, by_theme, q_ids, asked, last_theme)
            if qid is None:
                break

            theme = q_theme[qid]
            beta  = q_diff_logit[qid]
            bonus = min(LEARN_PER_PRACTICE * practice[theme], MAX_PRACTICE_BONUS)
            p     = _sigmoid(skill + bonus - beta)
            is_correct  = bool(rng.random() < p)
            user_answer = 'a' if is_correct else str(rng.choice(['b', 'c', 'd']))
            answered_at = answered_at + timedelta(seconds=int(rng.uniform(15, 120)))

            answers_buf.append(Answer(
                session_id=session_obj.id,
                question_id=int(qid),
                user_answer=user_answer,
                is_correct=is_correct,
                answered_at=answered_at,
                order_in_session=order,
            ))
            answers_created += 1

            asked.add(qid)
            practice[theme] += 1
            last_theme = theme

        sessions_created += 1

        if sessions_created % COMMIT_EVERY == 0:
            db.session.bulk_save_objects(answers_buf)
            answers_buf.clear()
            db.session.commit()
            print(f"  Committed {sessions_created}/{n_sessions} sessions...")

    if answers_buf:
        db.session.bulk_save_objects(answers_buf)
        answers_buf.clear()
    db.session.commit()

    # Reconstruir TABLA 1 + TABLA 2 incluyendo todos los Answer (sim + reales)
    from graph_pipeline import rebuild_full
    stats = rebuild_full(db)
    print(f"Simulation complete: {sessions_created} sessions, "
          f"{answers_created} answers, "
          f"{stats['raw_transitions']} raw transitions, "
          f"{stats['unique_pairs']} unique pairs.")
    return sessions_created, answers_created, stats['unique_pairs']
