# Guía de instalación — Quiz App

Esta guía te lleva de **clonar el repositorio** a **tener la app corriendo en tu
computador**, paso a paso. Funciona en **macOS** y **Windows**. No necesitas
saber programar: solo copia y pega los comandos en el orden en que aparecen.

La aplicación tiene dos partes que corren a la vez:

- **Backend** (Python / Flask) → la API y la base de datos. Corre en `http://localhost:5000`.
- **Frontend** (React) → la página web que ves. Corre en `http://localhost:3000`.

Vas a abrir **dos terminales**: una para el backend y otra para el frontend.

---

## 1. Requisitos previos

Necesitas tener instalados **tres programas**. Instálalos una sola vez.

| Programa | Versión mínima | Para qué sirve |
|----------|----------------|----------------|
| **Python** | 3.9 o superior | Correr el backend |
| **Node.js** | 18 o superior | Correr el frontend |
| **Git** | cualquiera | Descargar el proyecto |

### Cómo instalarlos

**macOS** — la forma más simple es con [Homebrew](https://brew.sh):

```bash
# Si no tienes Homebrew, instálalo con la línea de su web. Luego:
brew install python node git
```

**Windows** — descarga e instala cada uno desde su página oficial:

- Python: <https://www.python.org/downloads/> → **importante:** en el
  instalador marca la casilla **"Add Python to PATH"** antes de darle *Install*.
- Node.js: <https://nodejs.org/> → descarga la versión **LTS**.
- Git: <https://git-scm.com/download/win> → instálalo con las opciones por defecto.

### Verifica que quedaron instalados

Abre una terminal (en Windows usa **PowerShell**) y corre:

```bash
python --version      # En macOS puede ser: python3 --version
node --version
git --version
```

Cada comando debe imprimir un número de versión. Si alguno dice *"command not
found"* o *"no se reconoce"*, ese programa no quedó instalado o no está en el
PATH — reinstálalo (en Windows, asegúrate de marcar *Add to PATH*) y cierra y
vuelve a abrir la terminal.

> **Nota sobre `python` vs `python3`:** en macOS el comando suele ser `python3`.
> En Windows suele ser `python`. Usa el que funcione en tu máquina; en esta guía
> los bloques de macOS usan `python3` y los de Windows usan `python`.

---

## 2. Descargar el proyecto

En la terminal, ubícate donde quieras guardar el proyecto (por ejemplo el
Escritorio) y clónalo:

```bash
git clone <URL_DEL_REPOSITORIO>
cd quiz-app
```

> Reemplaza `<URL_DEL_REPOSITORIO>` por la URL real del repo (el botón verde
> **Code** en GitHub). Si descargaste un `.zip`, descomprímelo y entra a la
> carpeta `quiz-app` con `cd`.

---

## 3. Configurar y arrancar el backend (Terminal 1)

Entra a la carpeta del backend:

```bash
cd backend
```

### 3.1 Crear el entorno virtual de Python

Un *entorno virtual* es una carpeta aislada donde se instalan las librerías de
Python sin ensuciar el resto del sistema.

**macOS / Linux:**

```bash
python3 -m venv venv
source venv/bin/activate
```

**Windows (PowerShell):**

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
```

> Si en Windows PowerShell te aparece un error de *"ejecución de scripts está
> deshabilitada"*, corre una vez este comando y vuelve a activar:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
> (o usa **CMD** en vez de PowerShell: `venv\Scripts\activate.bat`).

Si la activación funcionó, verás `(venv)` al inicio de la línea de la terminal.
**Mantén esta terminal abierta y con el `venv` activado** para todos los pasos
del backend.

### 3.2 Instalar las dependencias

```bash
pip install -r requirements.txt
```

Esto descarga Flask y las demás librerías. Tarda uno o dos minutos. Debe
terminar sin errores rojos.

> El driver de PostgreSQL (`psycopg2`) **no** se instala en local: la app usa
> **SQLite** por defecto, que no requiere instalar ninguna base de datos. No
> necesitas Postgres para correr el proyecto en tu computador.

### 3.3 Crear la base de datos y cargar las preguntas

```bash
python init_db.py      # En Windows también es: python init_db.py
```

Esto crea la base de datos, los usuarios de prueba y carga las ~1100 preguntas.
Al final debe imprimir:

```
✓ Database initialization complete!
Default accounts:
  Teacher: admin / admin123
  Students: 202012341-3 / student123
```

> Solo necesitas correr `init_db.py` **una vez**. Si más adelante quieres
> empezar de cero, borra el archivo `backend/instance/quiz_app.db` y vuelve a
> correrlo.

### 3.4 (Opcional) Variables de entorno

Para desarrollo local **no necesitas configurar nada**: el proyecto trae valores
por defecto. Si quieres personalizar las claves secretas, copia la plantilla:

- macOS/Linux: `cp .env.example .env`
- Windows: `copy .env.example .env`

…y edita el archivo `.env`. Es opcional.

### 3.5 Arrancar el servidor del backend

```bash
python app.py
```

Verás algo como `Running on http://0.0.0.0:5000`. **Deja esta terminal abierta**
— mientras el backend corre, esta ventana queda "ocupada". Para detenerlo más
tarde, presiona `Ctrl + C`.

> Verifica que funciona abriendo <http://localhost:5000/api/quiz/themes> en el
> navegador: debe devolver texto (JSON), no un error de conexión.

### 3.6 Si el puerto 5000 está ocupado (cambiar a 5001)

A veces el puerto **5000 está ocupado** por otra aplicación. En **macOS** lo más
común es el *Receptor AirPlay* del sistema; también puede pasar si dejaste otra
copia del backend corriendo. El síntoma es un error al arrancar parecido a:

```
OSError: [Errno 48] Address already in use      (macOS)
Port 5000 is in use by another program          (mensaje de Flask)
```

La forma más simple de resolverlo es **mover el backend al puerto 5001**. Para
eso hay que tocar **exactamente dos archivos** (el backend y el punto donde el
frontend lo busca). Cambia `5000` por `5001` en ambos:

| # | Archivo | Qué función / línea cambiar | Cambio |
|---|---------|-----------------------------|--------|
| 1 | `backend/app.py` | Bloque de arranque local `if __name__ == '__main__':`, la línea `port = int(os.getenv('PORT', 5000))` (la que pasa el puerto a `app.run(...)`) | `5000` → `5001` |
| 2 | `frontend/src/services/api.js` | La constante `API_URL` (línea 3): `process.env.REACT_APP_API_URL \|\| 'http://localhost:5000/api'` | `5000` → `5001` |

Cómo queda cada uno:

**Archivo 1 — `backend/app.py`** (la función de arranque que levanta el servidor):

```python
# Run app
port = int(os.getenv('PORT', 5001))   # antes: 5000
app.run(host='0.0.0.0', port=port, debug=True)
```

**Archivo 2 — `frontend/src/services/api.js`** (la constante que le dice al
frontend a qué dirección pedirle los datos al backend):

```javascript
const API_URL = process.env.REACT_APP_API_URL || 'http://localhost:5001/api';  // antes: 5000
```

Después de guardar los dos archivos, vuelve a arrancar el backend
(`python app.py`) — ahora dirá `Running on http://0.0.0.0:5001` — y el frontend
(`npm start`). Ambos deben quedar apuntando al **mismo** puerto 5001; si cambias
solo uno, el frontend mostrará *"Network Error"* al iniciar sesión.

> **Nota:** el archivo `frontend/package.json` tiene una línea
> `"proxy": "http://localhost:5000"`. No hace falta tocarla, porque el frontend
> usa la URL absoluta de `api.js` (los dos archivos de la tabla son suficientes).
> Si de todas formas quieres dejarlo consistente, también puedes cambiar ahí
> `5000` → `5001`.

---

## 4. Configurar y arrancar el frontend (Terminal 2)

**Abre una segunda terminal** (deja la del backend corriendo). Desde la raíz del
proyecto, entra al frontend:

```bash
cd quiz-app/frontend     # ajusta la ruta según dónde clonaste
```

### 4.1 Instalar las dependencias

```bash
npm install
```

Tarda unos minutos la primera vez (descarga muchos paquetes). Los *warnings*
amarillos son normales; solo importan los errores.

### 4.2 (Opcional) Variables de entorno

El frontend ya apunta a `http://localhost:5000/api` por defecto, así que **no
necesitas crear ningún archivo**. Solo si quieres cambiar la URL del backend:

- macOS/Linux: `cp .env.example .env`
- Windows: `copy .env.example .env`

### 4.3 Arrancar el frontend

```bash
npm start
```

Después de unos segundos se abrirá solo el navegador en
<http://localhost:3000>. Si no se abre, ábrelo tú a mano. **Deja esta terminal
abierta** también.

---

## 5. Entrar a la aplicación

Con **las dos terminales corriendo** (backend en :5000, frontend en :3000), ve a
<http://localhost:3000> e inicia sesión con una cuenta de prueba:

| Rol | Usuario | Contraseña |
|-----|---------|------------|
| Profesor | `admin` | `admin123` |
| Estudiante | `202012341` | `student123` |
| Estudiante | `202012342` | `student123` |
| Estudiante | `202012343` | `student123` |

¡Listo!

---

## 6. Cómo volver a arrancar la app (las siguientes veces)

No tienes que repetir la instalación. Solo arranca los dos servidores:

**Terminal 1 — backend:**

```bash
cd quiz-app/backend
source venv/bin/activate        # Windows: venv\Scripts\Activate.ps1
python app.py
```

**Terminal 2 — frontend:**

```bash
cd quiz-app/frontend
npm start
```

---

## 7. Solución de problemas frecuentes

| Síntoma | Causa probable | Solución |
|---------|----------------|----------|
| `python: command not found` (macOS) | El comando se llama `python3` | Usa `python3` en vez de `python` |
| `'python' no se reconoce…` (Windows) | Python no quedó en el PATH | Reinstala Python marcando **"Add Python to PATH"** |
| `pip install` falla compilando `psycopg2` | Estás en una versión de Python muy nueva | Ya está resuelto: el `requirements.txt` lo omite en local. Asegúrate de tener la última versión del repo (`git pull`) |
| La activación del `venv` falla en PowerShell | Política de ejecución de scripts | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, o usa CMD: `venv\Scripts\activate.bat` |
| El frontend carga pero dice *"Network Error"* al iniciar sesión | El backend no está corriendo | Revisa que la Terminal 1 muestre `Running on http://0.0.0.0:5000` |
| `Port 5000 is in use` / `Address already in use` | El "AirPlay Receiver" de macOS (u otra app) usa el 5000 | Desactiva AirPlay en *Ajustes del Sistema → General → AirDrop y Handoff → Receptor AirPlay*, **o** cambia el backend al puerto 5001 siguiendo el paso **3.6** |
| `npm start` falla con error de OpenSSL | Node muy nuevo con build antiguo | Corre `npm install` de nuevo; si persiste, usa Node 18 o 20 LTS |
| Cambiaste preguntas y no aparecen | La BD solo se carga una vez | Borra `backend/instance/quiz_app.db` y vuelve a correr `python init_db.py` |

Si nada de esto resuelve el problema, copia el **mensaje de error completo** de
la terminal — ahí casi siempre dice exactamente qué falta.

---

## 8. (Opcional) Correr las pruebas del backend

Para verificar que la lógica del grafo de preguntas funciona:

```bash
cd backend
source venv/bin/activate        # Windows: venv\Scripts\Activate.ps1
python -m pytest tests/ -v
```
