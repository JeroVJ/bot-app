"""
Nivel del estudiante a partir de su histórico de Answer.

Modelo: p_correct con suavizado de Laplace (mismo esquema que el peso del
grafo), expresado además en escala logit para que sea comparable con el
DIFFICULTY_LOGIT usado por la simulación.

Usos previstos:
  - Feedback al estudiante en el dashboard (p_correct global y por tema).
  - Entrada futura al motor Dijkstra: cuando se busque el camino para que
    el estudiante vuelva a una pregunta que falló, el peso efectivo de
    cada arista puede ajustarse por (skill_student − dificultad_destino),
    de forma análoga al modelo de la simulación.

El cálculo es barato (una sola query con JOIN) — se puede llamar en
caliente desde un endpoint sin caché.
"""
import math
from collections import defaultdict


LAPLACE_NUM = 1.0
LAPLACE_DEN = 2.0


def _logit(p):
    """logit(p) = ln(p / (1-p)). Clipea para evitar ±inf."""
    p = max(min(p, 1.0 - 1e-9), 1e-9)
    return math.log(p / (1.0 - p))


def compute_student_skill(db, user_id):
    """
    Devuelve:
        {
          'n_answered': int,
          'global': {'p_correct': float, 'logit': float},
          'by_theme': {
              tema: {'n': int, 'p_correct': float, 'logit': float},
              ...
          },
          'by_difficulty': {
              dificultad: {'n': int, 'p_correct': float},
              ...
          }
        }
    """
    from models import Answer, QuizSession, Question

    rows = (
        db.session.query(Answer.is_correct, Question.theme, Question.difficulty)
        .join(QuizSession, Answer.session_id == QuizSession.id)
        .join(Question, Question.question_id == Answer.question_id)
        .filter(QuizSession.user_id == user_id)
        .filter(QuizSession.status == 'completed')
        .all()
    )

    n_total = len(rows)
    c_total = sum(1 for ok, _, _ in rows if ok)
    p_global = (c_total + LAPLACE_NUM) / (n_total + LAPLACE_DEN)

    by_t = defaultdict(lambda: {'n': 0, 'c': 0})
    by_d = defaultdict(lambda: {'n': 0, 'c': 0})
    for ok, theme, diff in rows:
        if theme:
            d = by_t[theme]
            d['n'] += 1
            if ok:
                d['c'] += 1
        if diff is not None:
            d = by_d[diff]
            d['n'] += 1
            if ok:
                d['c'] += 1

    by_theme_out = {}
    for theme, d in by_t.items():
        p = (d['c'] + LAPLACE_NUM) / (d['n'] + LAPLACE_DEN)
        by_theme_out[theme] = {
            'n': d['n'],
            'p_correct': round(p, 4),
            'logit': round(_logit(p), 4),
        }

    by_diff_out = {}
    for diff, d in by_d.items():
        p = (d['c'] + LAPLACE_NUM) / (d['n'] + LAPLACE_DEN)
        by_diff_out[int(diff)] = {
            'n': d['n'],
            'p_correct': round(p, 4),
        }

    return {
        'n_answered': n_total,
        'global': {
            'p_correct': round(p_global, 4),
            'logit': round(_logit(p_global), 4),
        },
        'by_theme': by_theme_out,
        'by_difficulty': by_diff_out,
    }
