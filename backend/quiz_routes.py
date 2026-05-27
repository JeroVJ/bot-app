from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from models import db, QuizSession, Answer, User, Question
from datetime import datetime
import random
import json

quiz_bp = Blueprint('quiz', __name__, url_prefix='/api/quiz')

def load_questions(questions_data):
    """Deprecated - questions now loaded from database"""
    pass  # Keep for backwards compatibility but doesn't do anything

@quiz_bp.route('/start', methods=['POST'])
@jwt_required()
def start_quiz():
    """Start a new quiz session"""
    try:
        user_id = get_jwt_identity()
        data = request.get_json()

        # Validate required fields
        if not data.get('week'):
            return jsonify({'error': 'Week is required'}), 400

        # Create new session
        session = QuizSession(
            user_id=user_id,
            week=data['week'],
            theme=data.get('theme'),
            difficulty=data.get('difficulty'),
            status='in_progress'
        )

        db.session.add(session)
        db.session.commit()

        return jsonify({
            'message': 'Quiz session started',
            'session': session.to_dict()
        }), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@quiz_bp.route('/question', methods=['POST'])
@jwt_required()
def get_question():
    """Get a quiz question based on filters from database"""
    try:
        from preguntas_loader_simple import get_question_html
        data = request.get_json()

        week = data.get('week')
        themes = data.get('themes', [])  # List of themes
        difficulty = data.get('difficulty')
        exclude_ids = data.get('exclude_ids', [])  # Already answered questions

        # Build query
        query = Question.query

        # Filter by week
        if week:
            query = query.filter(Question.week <= week)

        # Filter by difficulty
        if difficulty:
            query = query.filter(Question.difficulty == difficulty)

        # Filter by themes
        if themes:
            # Use OR condition for themes - any theme matches
            theme_conditions = []
            for theme in themes:
                theme_conditions.append(Question.theme.contains(theme))
            from sqlalchemy import or_
            query = query.filter(or_(*theme_conditions))

        # Exclude already answered questions
        if exclude_ids:
            query = query.filter(~Question.question_id.in_(exclude_ids))

        # Get all matching questions
        filtered_questions = query.all()

        if not filtered_questions:
            return jsonify({
                'message': 'No questions available',
                'question': None,
                'available_count': 0
            }), 200

        # Select a random question
        question = random.choice(filtered_questions)

        # Convert to HTML only now (lazy conversion)
        content_data = json.loads(question.content)
        html_content = get_question_html(content_data)

        return jsonify({
            'question': {
                'id': question.question_id,
                'content': html_content,
                'theme': question.theme,
                'difficulty': question.difficulty,
                'week': question.week
            },
            'available_count': len(filtered_questions)
        }), 200

    except Exception as e:
        print(f"Error getting question: {str(e)}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@quiz_bp.route('/answer', methods=['POST'])
@jwt_required()
def submit_answer():
    """Submit an answer to a question"""
    try:
        user_id = get_jwt_identity()
        data = request.get_json()

        # Validate required fields
        required_fields = ['session_id', 'question_id', 'user_answer']
        if not all(field in data for field in required_fields):
            return jsonify({'error': 'Missing required fields'}), 400

        # Verify session belongs to user
        session = QuizSession.query.filter_by(
            id=data['session_id'],
            user_id=user_id
        ).first()

        if not session:
            return jsonify({'error': 'Session not found'}), 404

        # Find the question in database to check correct answer
        question = Question.query.filter_by(question_id=data['question_id']).first()

        if not question:
            return jsonify({'error': 'Question not found'}), 404

        # Check if answer is correct
        user_answer = data['user_answer'].lower().strip()
        correct_answer = question.correct_answer.lower().strip()
        is_correct = user_answer == correct_answer

        # Compute order_in_session: el siguiente índice contiguo dentro
        # de la sesión. Persistirlo evita tener que reordenar por timestamp
        # en el pipeline del grafo.
        from sqlalchemy import func as sql_func
        next_order = db.session.query(
            sql_func.coalesce(sql_func.max(Answer.order_in_session), -1) + 1
        ).filter(Answer.session_id == data['session_id']).scalar()

        # Create answer record
        answer = Answer(
            session_id=data['session_id'],
            question_id=data['question_id'],
            user_answer=user_answer,
            is_correct=is_correct,
            order_in_session=int(next_order or 0),
        )

        db.session.add(answer)
        db.session.commit()

        return jsonify({
            'message': 'Answer submitted',
            'is_correct': is_correct,
            'correct_answer': correct_answer,
            'answer': answer.to_dict()
        }), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@quiz_bp.route('/session/<int:session_id>/complete', methods=['POST'])
@jwt_required()
def complete_session(session_id):
    """Mark a quiz session as completed"""
    try:
        user_id = get_jwt_identity()

        # Verify session belongs to user
        session = QuizSession.query.filter_by(
            id=session_id,
            user_id=user_id
        ).first()

        if not session:
            return jsonify({'error': 'Session not found'}), 404

        session.status = 'completed'
        session.completed_at = datetime.utcnow()
        db.session.commit()

        # Alimentar el grafo de transiciones con los Answers de esta sesión.
        # Falla silenciosa: si el pipeline rompe, no queremos que tumbe el
        # endpoint de "completar quiz".
        try:
            from graph_pipeline import ingest_session
            ingest_session(db, session_id)
        except Exception as ge:
            print(f"[graph_pipeline] ingest_session({session_id}) failed: {ge}")

        return jsonify({
            'message': 'Session completed',
            'session': session.to_dict()
        }), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@quiz_bp.route('/sessions', methods=['GET'])
@jwt_required()
def get_user_sessions():
    """Get all quiz sessions for current user"""
    try:
        user_id = get_jwt_identity()

        sessions = QuizSession.query.filter_by(user_id=user_id).order_by(
            QuizSession.started_at.desc()
        ).all()

        return jsonify({
            'sessions': [s.to_dict() for s in sessions]
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@quiz_bp.route('/session/<int:session_id>', methods=['GET'])
@jwt_required()
def get_session_details(session_id):
    """Get detailed information about a session"""
    try:
        user_id = get_jwt_identity()

        session = QuizSession.query.filter_by(
            id=session_id,
            user_id=user_id
        ).first()

        if not session:
            return jsonify({'error': 'Session not found'}), 404

        session_dict = session.to_dict()
        session_dict['answers'] = [a.to_dict() for a in session.answers]

        return jsonify({'session': session_dict}), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@quiz_bp.route('/me/skill', methods=['GET'])
@jwt_required()
def my_skill():
    """
    Nivel del estudiante autenticado: p_correct global, por tema y por
    dificultad, en escala probabilidad y logit. Calculado en caliente
    desde los Answer del usuario en sesiones 'completed'.
    """
    try:
        user_id = int(get_jwt_identity())
        from student_skill import compute_student_skill
        return jsonify(compute_student_skill(db, user_id)), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@quiz_bp.route('/count', methods=['POST'])
def count_questions():
    """Count available questions based on filters from database"""
    try:
        data = request.get_json()

        week = data.get('week')
        themes = data.get('themes', [])
        difficulty = data.get('difficulty')

        # Build query
        query = Question.query

        # Filter by week
        if week:
            query = query.filter(Question.week <= week)

        # Filter by difficulty
        if difficulty:
            query = query.filter(Question.difficulty == difficulty)

        # Filter by themes
        if themes:
            # Use OR condition for themes
            theme_conditions = []
            for theme in themes:
                theme_conditions.append(Question.theme.contains(theme))
            from sqlalchemy import or_
            query = query.filter(or_(*theme_conditions))

        count = query.count()

        return jsonify({'count': count}), 200

    except Exception as e:
        print(f"Error counting questions: {str(e)}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@quiz_bp.route('/themes', methods=['GET'])
def get_available_themes():
    """Get all available themes from database"""
    try:
        week = request.args.get('week', type=int)

        # Query questions from database
        query = Question.query
        if week is not None:
            query = query.filter(Question.week <= week)

        questions = query.all()

        themes = set()
        for q in questions:
            question_themes = [t.strip() for t in q.theme.split(',')]
            themes.update(question_themes)

        return jsonify({
            'themes': sorted(list(themes))
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@quiz_bp.route('/difficulties', methods=['GET'])
def get_available_difficulties():
    """Get available difficulties for given themes and week from database"""
    try:
        week = request.args.get('week', type=int)
        themes_param = request.args.get('themes')  # Comma-separated string

        # Query questions from database
        query = Question.query
        if week is not None:
            query = query.filter(Question.week <= week)

        if themes_param:
            # Split themes and filter by any of them
            themes_list = [t.strip() for t in themes_param.split(',')]
            theme_conditions = []
            for theme in themes_list:
                theme_conditions.append(Question.theme.contains(theme))
            from sqlalchemy import or_
            query = query.filter(or_(*theme_conditions))

        questions = query.all()

        difficulties = set()
        for q in questions:
            difficulties.add(q.difficulty)

        return jsonify({
            'difficulties': sorted(list(difficulties))
        }), 200

    except Exception as e:
        print(f"Error getting difficulties: {str(e)}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@quiz_bp.route('/generate', methods=['POST'])
@jwt_required()
def generate_quiz():
    """Generate a quiz with questions from database"""
    try:
        data = request.get_json()
        week = data.get('week')
        theme = data.get('theme')
        difficulty = data.get('difficulty')
        num_questions = data.get('num_questions', 10)

        # Query questions from database
        query = Question.query

        if week:
            query = query.filter(Question.week <= week)
        if theme:
            query = query.filter(Question.theme.contains(theme))
        if difficulty:
            query = query.filter(Question.difficulty == difficulty)

        # Get all matching questions
        all_questions = query.all()

        if len(all_questions) == 0:
            return jsonify({'error': 'No questions found with these criteria'}), 404

        # Randomly select questions
        selected = random.sample(all_questions, min(num_questions, len(all_questions)))

        # Convert to dict with content
        questions_response = []
        for q in selected:
            content_data = json.loads(q.content)
            from preguntas_loader_simple import get_question_html

            questions_response.append({
                'question_id': q.question_id,
                'question_text': get_question_html(content_data),
                'options': content_data.get('opciones', []),
                'correct_answer': q.correct_answer,
                'theme': q.theme,
                'difficulty': q.difficulty,
                'week': q.week
            })

        return jsonify({
            'questions': questions_response,
            'total': len(questions_response)
        }), 200

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@quiz_bp.route('/next', methods=['POST'])
@jwt_required()
def get_next_adaptive():
    """Get next adaptive question using the graph engine."""
    try:
        user_id = get_jwt_identity()
        data = request.get_json(force=True, silent=True) or {}
        session_id = data.get('session_id')
        total_questions = data.get('total_questions', 10)

        if not session_id:
            return jsonify({'error': 'session_id required'}), 400

        session = QuizSession.query.filter_by(id=session_id, user_id=user_id).first()
        if not session:
            return jsonify({'error': 'Session not found'}), 404

        # Get answers ordered by time
        session_answers = Answer.query.filter_by(session_id=session_id).order_by(
            Answer.answered_at, Answer.id
        ).all()

        n_answered = len(session_answers)
        if n_answered >= total_questions:
            return jsonify({'done': True, 'total_answered': n_answered}), 200

        # Get available questions matching session filters
        from sqlalchemy import or_ as sql_or
        query = Question.query
        if session.week:
            query = query.filter(Question.week <= session.week)
        if session.difficulty:
            query = query.filter(Question.difficulty == session.difficulty)
        if session.theme:
            query = query.filter(Question.theme.contains(session.theme))

        asked_ids = [a.question_id for a in session_answers]
        all_matching = query.all()
        available_questions = [q for q in all_matching if q.question_id not in asked_ids]

        if not available_questions:
            return jsonify({'done': True, 'reason': 'No more questions', 'total_answered': n_answered}), 200

        # Calculate performance
        n_correct = sum(1 for a in session_answers if a.is_correct)
        performance = n_correct / n_answered if n_answered > 0 else 0.5

        # Last answered question
        last_answer = session_answers[-1] if session_answers else None
        last_qid = last_answer.question_id if last_answer else None

        # Preguntas falladas y aún no acertadas, en orden cronológico
        # (la más reciente al final): objetivo del loop-back Dijkstra.
        correct_qids = {a.question_id for a in session_answers if a.is_correct}
        wrong_qids = [a.question_id for a in session_answers
                      if not a.is_correct and a.question_id not in correct_qids]

        # Use graph to select next question
        from graph_engine import quiz_graph
        # Bajo gunicorn el grafo NO se construye al arrancar (eso solo pasa en
        # `python app.py`). Construirlo lazy aquí evita que /next caiga al
        # fallback aleatorio en el primer request de cada worker.
        if quiz_graph.G is None:
            quiz_graph.build(db, Question)
        next_qid = quiz_graph.get_next_question(
            last_qid=last_qid,
            asked_ids=set(asked_ids),
            available_qids=[q.question_id for q in available_questions],
            performance=performance,
            wrong_qids=wrong_qids,
        )

        if next_qid is None:
            return jsonify({'done': True, 'reason': 'No question selected', 'total_answered': n_answered}), 200

        next_q = Question.query.filter_by(question_id=next_qid).first()
        if not next_q:
            return jsonify({'error': 'Question not found'}), 404

        from preguntas_loader_simple import get_question_html
        content_data = json.loads(next_q.content)
        html_content = get_question_html(content_data)

        return jsonify({
            'done': False,
            'question': {
                'question_id': next_q.question_id,
                'question_text': html_content,
                'options': content_data.get('opciones', []),
                'theme': next_q.theme,
                'difficulty': next_q.difficulty,
                'week': next_q.week,
            },
            'question_number': n_answered + 1,
            'total': total_questions,
        }), 200

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@quiz_bp.route('/submit', methods=['POST'])
@jwt_required()
def submit_quiz():
    """Submit quiz answers and save session"""
    try:
        user_id = get_jwt_identity()
        data = request.get_json()

        # Create session
        session = QuizSession(
            user_id=user_id,
            week=data.get('week'),
            theme=data.get('theme'),
            difficulty=data.get('difficulty'),
            status='completed',
            completed_at=datetime.utcnow()
        )
        db.session.add(session)
        db.session.flush()  # Get session ID

        # Save answers preservando el orden de llegada
        answers = data.get('answers', [])
        for idx, ans in enumerate(answers):
            answer = Answer(
                session_id=session.id,
                question_id=ans.get('questionId'),
                user_answer=ans.get('answer'),
                is_correct=ans.get('isCorrect', False),
                order_in_session=idx,
            )
            db.session.add(answer)

        db.session.commit()

        # Alimentar grafo (falla silenciosa)
        try:
            from graph_pipeline import ingest_session
            ingest_session(db, session.id)
        except Exception as ge:
            print(f"[graph_pipeline] ingest_session({session.id}) failed: {ge}")

        return jsonify({
            'message': 'Quiz submitted successfully',
            'session': session.to_dict()
        }), 201

    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500