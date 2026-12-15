# FlaskMathAPI
Flask and Socket.IO backend for [MathApp](https://github.com/leahthompson01/MathApp). It generates ten-question arithmetic and calculus quizzes and stores multiplayer lobbies in MongoDB.

For multiplayer calculus, both players fetch the room's server-generated questions at `/joinquiz/<lobbyCode>` after the host receives the room code. For `submit_quiz`, send `lobbyCode`, `username`, and numeric `answers` (either a list in question order or an object keyed by zero-based index). The server ignores client-reported scores for calculus.

`GET /joinquiz/<lobbyCode>` returns the room's questions directly, or an empty object until an arithmetic host starts the quiz. `GET /lobby/<lobbyCode>` returns `{"roomId": "<lobbyCode>", "topic": "<operation>"}`. Topics are `addition`, `subtraction`, `multiplication`, `division`, or `calculus`. Both endpoints return HTTP 404 for an unknown lobby.

## Run locally

With Python 3.12 and MongoDB running:

```sh
python -m venv venv
. venv/bin/activate
python -m pip install -r requirements.txt
gunicorn --workers 1 --threads 20 --bind "0.0.0.0:${PORT:-8000}" app:app
```

- Set `MONGO_URI` (or the legacy `DB_CONNECTION`) to a MongoDB URI that includes a database name. It defaults to `mongodb://127.0.0.1:27017/flaskmath`. The app also reads a local `.env` file, with exported environment variables taking precedence over the same keys in that file.
- Set `CORS_ALLOWED_ORIGINS` to the comma-separated frontend origins for HTTP and Socket.IO. The default is `*` for local development; specify the exact frontend origin for a hosted preview.
- Run a single threaded Gunicorn worker so connected Socket.IO clients share the same room state.
- To serve the browser app and API on the same origin, build MathApp with `VITE_API_URL=/ npm run build -- --base=/` and set `FRONTEND_DIST` to the absolute path of its generated `dist` directory.

## Test and audit

No running MongoDB instance is needed for the tests.

```sh
python -m pip install -r requirements-dev.txt
python -m pip_audit -r requirements-dev.txt
python -m pytest --cov=app --cov-report=term-missing --cov-fail-under=80
```
