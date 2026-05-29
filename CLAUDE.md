# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository overview

Two-tier app for a Spanish-language math/logic quiz course:

- `backend/` — Flask + SQLAlchemy REST API (Python 3.9+, JWT auth, gunicorn for prod)
- `frontend/` — React 18 SPA (CRA + Tailwind, dark-themed dashboard)
- `docker-compose.yml` — local PostgreSQL + Adminer for dev

Questions live in `backend/questions_new.tex` (LaTeX, 1100 preguntas — banco activo desde 2026-05-29; `Preguntas.tex` quedó como histórico de 699). El loader (`preguntas_loader_simple.py`) tiene el path hardcodeado al final del archivo. Los IDs originales 10, 16 y 846 estaban duplicados en `questions_new.tex` y se renumeraron a 1101-1103 para no perder contenido; los slots 84, 85 y 913 quedan vacíos. `init_db.py` parsea el archivo y persiste cada pregunta en la tabla `questions`; el body LaTeX se serializa como JSON en `Question.content` y se renderiza a HTML lazy en cada request.

## Commands

### Backend

```bash
cd backend
source venv/bin/activate
pip install -r requirements.txt

# Initialize schema, seed admin/test users, load questions_new.tex → questions table
python init_db.py

# Dev server (binds 0.0.0.0:5000, debug=True)
python app.py

# Prod server (Railway / docker)
gunicorn 'app:create_app()' --bind 0.0.0.0:${PORT:-8080} --workers 2 --timeout 180
```

Env vars (see `backend/.env.example`): `DATABASE_URL` (sqlite default, switch to `postgresql://...` for prod), `JWT_SECRET_KEY`, `SECRET_KEY`, `FLASK_ENV`, `FRONTEND_URL`. `DATABASE_URL` starting with `postgres://` is rewritten to `postgresql://` automatically by `config.py` (Railway compatibility).

Default seeded accounts: teacher `admin` / `admin123`, students `202012341`–`202012343` / `student123`.

### Frontend

```bash
cd frontend
npm install
# .env: REACT_APP_API_URL=http://localhost:5000/api
npm start          # dev server on http://localhost:3000 (proxy → :5000)
npm run build      # production build → build/
```

CRA is launched with `DANGEROUSLY_DISABLE_HOST_CHECK=true` so tunnels/proxies work. `craco.config.js` is present but `react-scripts` is what actually runs.

### Local Postgres (optional, replaces SQLite)

```bash
docker-compose up -d postgres   # postgres:16-alpine on :5432, Adminer on :8080
cp backend/.env.docker backend/.env
cd backend && python init_db.py
```

### Tests

```bash
cd backend && source venv/bin/activate
python -m pytest tests/ -v
```

`tests/test_graph_pipeline.py` cubre el pipeline de grafo end-to-end con un dataset de juguete calculado a mano en `tests/fixtures/toy_dataset.py` (5 preguntas, 5 usuarios, 10 sesiones — 12 filas en TABLA 1, 7 pares únicos en TABLA 2). Si tocas el cálculo del peso, el filtro de primer intento o el agregado, los valores esperados en el fixture tienen que actualizarse.

`npm test` no tiene suite — solo el placeholder de CRA.

## High-level architecture

### Backend (Flask app factory)

`app.py:create_app()` builds the Flask app, wires SQLAlchemy/JWT/CORS/Migrate, and registers four blueprints — each owns one logical domain:

| Blueprint    | File                | Prefix         | Responsibility                                                        |
|--------------|---------------------|----------------|-----------------------------------------------------------------------|
| `auth_bp`    | `auth_routes.py`    | `/api/auth`    | register / login / `/me` / change-password (JWT, bcrypt)              |
| `quiz_bp`    | `quiz_routes.py`    | `/api/quiz`    | Student-facing: start session, fetch question, submit answer, list sessions, themes/difficulties, graph-driven `/next` |
| `teacher_bp` | `teacher_routes.py` | `/api/teacher` | Aggregate stats per student / theme / difficulty + recent-activity feed (teacher role only) |
| `graph_bp`   | `graph_routes.py`   | `/api/graph`   | Build/inspect the question transition graph, run simulations          |

CORS allows the configured `FRONTEND_URL` plus the production domain `pp-bot.com`. JWT identity is stored as a string (`str(user.id)`) — callers convert back with `int(get_jwt_identity())`. Two of the blueprints define their own `check_teacher_role()` helper; do not assume a shared one.

Two LaTeX loaders exist — only `preguntas_loader_simple.py` is in use. `preguntas_loader.py` and `utils.py:convert_latex_to_html` (Pandoc-based) are legacy and not wired into the app. `preguntas_loader_simple.py` parses `Preguntas.tex` at import time, canonicalizes theme names via `THEMES_CANON`, and exposes `get_question_html()` for on-demand LaTeX→HTML conversion with MathJax-friendly `$…$` / `$$…$$` delimiters.

### Question graph engine (key subsystem)

Pipeline de dos tablas. Ver `backend/MODULO_GRAFO.md` para el detalle.

```
Answer (con order_in_session)
   → RawTransition  (TABLA 1, fuente de verdad — filtro de primer intento)
   → QuestionTransition (TABLA 2, agregada, con peso = -ln((c+1)/(n+2)))
   → networkx.DiGraph (in-memory por worker)
```

- **`RawTransition`** (`models.py`): una fila por cada par consecutivo `(Y, X)` observado en una sesión `'completed'`, conservando `user_id`, `session_id`, `order_in_session`. Aplica filtro **primer intento por `(user_id, question_to_id)`** — si el estudiante ya vio X como destino, la transición no se cuenta.
- **`QuestionTransition`** (`models.py`): agregado `(Y, X) → (total_transiciones, total_correctas, peso)` donde `peso = -ln((c+1)/(n+2))` con Laplace. Siempre `>= 0` y finito, sumable como peso de Dijkstra.
- **`QuestionOutStats`**: legacy, solo para `p_transition` en visualización; NO participa del peso.
- **`graph_engine.QuizGraph.build()`** carga `QuestionTransition` y agrega aristas con `weight=peso`, plus atributos secundarios `p_correct`, `p_transition`, `n_transitions`.
- **`get_next_question()`** usa selección Dijkstra **"loop-back a la pregunta fallada"** (Bloque B, implementado — ver más abajo). Ya NO es ε-greedy; `EPSILON`/`W_TRANS`/`W_CORR` fueron eliminadas.
- **`get_shortest_path(src, tgt)`** envuelve `nx.shortest_path(..., weight='weight')`. Usado por `/api/graph/health` y para introspección.

Mantenimiento del grafo:

- **Incremental** (lo normal en producción): `graph_pipeline.ingest_session(db, session_id)` se llama desde `POST /api/quiz/session/:id/complete` y `POST /api/quiz/submit`. Inserta filas nuevas en `RawTransition` y actualiza solo las aristas afectadas en `QuestionTransition`. Invalida el grafo en memoria del worker.
- **Rebuild completo** (manual): `graph_pipeline.rebuild_full(db)` borra TABLA 1 y TABLA 2 y las regenera desde cero leyendo todos los `Answer` de sesiones completadas. Endpoint: `POST /api/graph/rebuild-pipeline` (o el alias `reset-transitions`). El filtro de primer intento se aplica respetando el orden cronológico global por usuario.
- **Simulación**: `simulation.py:run_simulation()` crea **un usuario sintético por sesión** (role `simulacion`, prefijo `sim_NNNNNNN`) — necesario para que el filtro de primer intento no descarte las transiciones cruzadas. `seed-simulation` con `force=True` borra solo sesiones/answers de usuarios `role='simulacion'`, **nunca** datos reales. Tras la simulación llama a `rebuild_full()`.

**Multi-worker gotcha**: cada gunicorn worker tiene su propio `quiz_graph` en memoria, pero el grafo se persiste a `backend/instance/quiz_graph.pkl` después de cada `build()` (Tarea 5). `graph_routes.get_graph()` intenta primero `quiz_graph.load()` (pickle) antes de reconstruir desde la BD — solo el primer worker tras un rebuild paga el costo de DB. `ingest_session` y `rebuild_full` llaman a `_invalidate_graph_cache()`, que borra el pickle + marca `quiz_graph.G = None` para forzar el rebuild en los demás workers en su próximo request. En testing (PYTEST_CURRENT_TEST o app.config['TESTING']) el pickle no se toca, así los tests con sqlite in-memory no contaminan el pickle real. Si agregas un endpoint nuevo que toque el grafo, úsalo a través de `get_graph()`.

**Gotcha del build bajo gunicorn (corregido 2026-05-27)**: `quiz_graph.build()` en `app.py` está dentro del bloque `if __name__ == '__main__'`, así que **solo corre con `python app.py` (dev), nunca bajo gunicorn**. Antes esto hacía que `POST /api/quiz/next` cayera al fallback aleatorio en producción hasta que algún endpoint `/api/graph/*` construyera el grafo. Fix: `quiz_routes.py` `/next` ahora hace `if quiz_graph.G is None: quiz_graph.build(db, Question)` antes de seleccionar. Requiere re-deploy a Railway para tomar efecto.

**Migraciones de schema** (`init_db.py`): `db.create_all()` solo crea tablas nuevas. Las columnas agregadas a tablas existentes (`Answer.order_in_session`, `QuestionTransition.peso`) se aplican con `ALTER TABLE` defensivos en `_ensure_column()`. Idempotente — corre en cada arranque y no falla si ya están.

### Bloque B — selección Dijkstra (IMPLEMENTADO 2026-05-27)

`graph_engine.QuizGraph.get_next_question()` ya no usa ε-greedy. La selección
es **determinista** y se eliminaron `EPSILON`, `W_TRANS`, `W_CORR`.

**Política elegida por el usuario: "loop-back a la pregunta fallada".** Si el
estudiante falló una pregunta y aún no la ha acertado, Dijkstra traza el
camino de menor peso (mayor probabilidad acumulada de acierto) desde
`last_qid` de vuelta hacia esa pregunta, y se devuelve el **primer salto NO
contestado** del camino — la idea es "dar la vuelta" por preguntas intermedias
que preparan al estudiante para reintentar la fallada. Si todos los pasos
intermedios ya se contestaron, se cierra el bucle reintentando la propia
pregunta fallada. Fallback aleatorio solo en cold-start (sin grafo, sin
`last_qid`, o `last_qid` fuera del grafo).

Detalles de implementación:
- `graph_engine.py` — `get_next_question(last_qid, asked_ids, available_qids, performance=0.5, wrong_qids=None)` + helper `_pick_loopback_target`. `performance` queda por compatibilidad de firma, no se usa.
- **Opción B dejada COMENTADA** en `graph_engine.py` (`_next_lookahead`): "shortest-path lookahead" — distancia Dijkstra a cada candidato, elegir el más cercano, devolver el primer salto. Para activarla, reemplazar el cuerpo de `get_next_question`.
- `quiz_routes.py` `/next` calcula `wrong_qids` = preguntas falladas y aún no acertadas, en orden cronológico (más reciente al final), y las pasa al engine.
- Tests: `test_loopback_*` y `test_cold_start_*` en `tests/test_graph_pipeline.py` (12 tests pasan en total).
- Doc: `MODULO_GRAFO.md` sección "Bloque B — selección Dijkstra (IMPLEMENTADO)".

**Quirk conocido (a tener en cuenta):** justo después de fallar una pregunta,
`last_qid` ES esa pregunta. `_pick_loopback_target` salta el objetivo cuando
`q == last_qid` (el shortest-path de un nodo a sí mismo es degenerado), así
que el paso inmediatamente siguiente cae al fallback aleatorio; el loop-back
se activa recién cuando el estudiante se movió a otra pregunta. El "volver a
la fallada" sí ocurre, pero un paso después. Si se quiere un ciclo completo
desde la misma pregunta, habría que implementar shortest-cycle (no hecho).

**Verificación end-to-end:** `backend/verify_loopback.py` ejercita las rutas
reales vía test client sobre sqlite temporal e imprime pesos + camino + cierre
del bucle. `python verify_loopback.py`.

### Rediseño frontend con skill `impeccable` (HECHO 2026-05-27)

Auditoría + rediseño completo del frontend con `/impeccable`. Decisiones del
usuario en la entrevista `teach`: registro **product**, estética **SaaS refinado
tipo Linear**, **tema claro único** (se eliminó el dark mode), anti-referencias
"plantilla admin genérica" e "infantil/gamificado". Contexto persistido en
`PRODUCT.md` y `DESIGN.md` en la raíz del repo (leerlos antes de tocar UI).

**Sistema de diseño nuevo (token-based):**
- Tokens OKLCH como CSS variables en `src/index.css` (`--canvas`, `--surface`,
  `--sunken`, `--line`, `--ink`/`--body`/`--muted`/`--faint`, `--accent` índigo,
  semánticos `--success`/`--danger`/`--warning` con variantes `-soft`/`-ink`).
  Expuestos a Tailwind en `tailwind.config.js` como `bg-surface`, `text-ink`,
  `border-line`, `bg-accent`, `bg-success-soft text-success-ink`, etc.
- **Dark mode eliminado por completo**: se borró `ThemeContext.js`, el toggle de
  `Layout`/`Settings`, `darkMode:'class'` de Tailwind, la capa `html:not(.dark)`
  de overrides en `index.css`, y el theme-init script de `public/index.html`.
- Primitivos `components/ui/*` reescritos a tokens. `Stat` ya no usa chips de
  icono (evita el template hero-metric). `Progress` corrige un bug viejo de
  `style` (usaba `height` en vez de `width`).
- Surfaces migradas: `Login`, `Register`, `Layout`, `Settings`, `ChatQuiz`,
  `StudentDashboard`, `TeacherDashboard`, `BayesianNetworkTab`.
- `BayesianNetworkTab`: el SVG/canvas tenía hex oscuros hardcodeados. Ahora usa
  un objeto `T` con sRGB aprox de los tokens + paleta categórica `TOPIC_COLORS`
  apta para fondo claro. La lógica del grafo (layout, draw, pan/zoom) no cambió.
- `ChatQuiz`: copy sin emojis decorativos; feedback correcto/incorrecto con icono
  + color (no solo color, a11y). Columna de lectura `max-w-3xl`.
- Build verificado (`react-scripts build` compila; solo quedan warnings
  `exhaustive-deps` preexistentes, ninguno introducido por el rediseño).

### Data model (`models.py`)

`User` ─< `QuizSession` ─< `Answer`. `Question` is independent (matched by `question_id`, an integer that is _not_ the primary key — the PK is autoincrement `id`). `QuestionTransition` and `QuestionOutStats` are statistical aggregates with no FK constraints to `Question` — be defensive about missing question IDs when reading them.

`User.role` is a free-form string: `'student'`, `'teacher'`, or `'simulacion'` (the synthetic data user `student_number='sim_data'`). The simulation user must remain excluded from teacher dashboard counts — current routes filter by `role='student'`.

### Frontend (React)

Single `App.js` defines all routes. `AuthContext` (`context/AuthContext.js`) wraps the app and exposes `login` / `register` / `logout` / `isAuthenticated` / `isTeacher` / `isStudent`. Tokens are stored in **sessionStorage** (not localStorage) so they clear on browser close; the axios interceptor falls back to localStorage for migration. A 401 from any endpoint triggers a hard redirect to `/login` and clears storage.

Routing model:
- `/` → `HomeRedirect` (sends students to `/student/quiz`, teachers to `/teacher/dashboard`)
- `/student/quiz` → `ChatQuiz` (conversational quiz UI driving the `/api/quiz/*` endpoints)
- `/student/dashboard` → student's own history/stats
- `/teacher/dashboard` → `TeacherDashboard`, which internally tab-switches to `BayesianNetworkTab` for graph visualisations (SVG-based, no D3/vis.js)

All API calls go through `services/api.js`. Three grouped clients: `authAPI`, `quizAPI`, `teacherAPI`, `graphAPI`. Add new endpoints there rather than calling `axios` ad-hoc.

UI uses Tailwind (`darkMode: 'class'`) + a small ad-hoc primitives library in `components/ui/` (`Button`, `Card`, `Badge`, `Progress`, `Table`, `Spinner`, `Stat`, `Input`). `cn()` from `lib/utils.js` merges classes (`clsx` + `tailwind-merge`). Lucide icons.

MathJax is loaded in `public/index.html`; after every message update `ChatQuiz` calls `window.MathJax.typesetPromise()` to re-typeset rendered HTML containing `$…$` / `$$…$$`.

## Working with the question bank

Question metadata follows this LaTeX format (parsed by `preguntas_loader_simple.py`):

```latex
\begin{question}{ID}{tema1, tema2}{difficulty}{correct_answer}{week}{
\textbf{Statement}
\begin{enumerate}
    \item a) ...
    \item b) ...
    ...
\end{enumerate}
}\end{question}
```

After editing `Preguntas.tex`:
1. Restart the backend (it parses on import) OR
2. If questions are already in the DB, manually delete them or drop the table — `init_db.py` only loads when `Question.query.count() == 0`.

`THEMES_CANON` normalises tema spelling/accents. Add new variants there if a new tema doesn't show up under the right canonical name.

## Conventions / things to know

- All user-facing strings are Spanish; preserve that voice when adding UI.
- Question content is stored as a JSON-serialised dict in `Question.content`, not raw LaTeX. Use `json.loads(q.content)` then `get_question_html()`.
- Don't reintroduce Pandoc — the simple regex loader is intentional (no system dependency, faster cold-start).
- When changing the schema, `Flask-Migrate` is wired up but no migrations are committed; in dev `db.create_all()` runs in `app.py`. For prod use `flask db migrate` / `flask db upgrade`.
- Production deploy targets are Railway (backend, see `Procfile` and `railway.json`) and Vercel (frontend, see `vercel.json`).
