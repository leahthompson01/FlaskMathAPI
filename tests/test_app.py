import json
import operator
import re

import mongomock
import pytest

import app as backend


@pytest.fixture
def rooms(monkeypatch):
    db = mongomock.MongoClient().flaskmath
    monkeypatch.setattr(backend.mongo, 'db', db)
    return db.Rooms


@pytest.fixture
def http():
    return backend.app.test_client()


@pytest.fixture
def sockets(http):
    clients = []

    def connect():
        client = backend.socketio.test_client(backend.app, flask_test_client=http)
        clients.append(client)
        return client

    yield connect
    for client in clients:
        client.disconnect()


@pytest.mark.parametrize(
    'operation, left, right, symbol, expected',
    [
        ('addition', -8, 3, '+', -5),
        ('subtraction', -8, -3, '-', -5),
        ('multiplication', -8, 3, '•', -24),
        ('division', -12, -3, '÷', 4),
    ],
)
def test_question_answer(operation, left, right, symbol, expected):
    question = backend.Question(operation, left, right)
    assert question.rightAnswer == expected
    assert question.operand == symbol
    assert question.question.endswith(f'{left} {symbol} {right}?')
    choices = vars(question.answerChoices)
    assert len(set(choices.values())) == 4
    assert choices['answerChoice3'] == expected


def test_division_adjusts_zero_divisor_and_uneven_dividend(monkeypatch):
    monkeypatch.setattr(backend.random, 'randrange', lambda *_: -4)
    monkeypatch.setattr(backend.random, 'randint', lambda *_: 3)
    question = backend.Question('division', 7, 0)
    assert question.question.endswith('-12 ÷ -4?')
    assert question.rightAnswer == 3


@pytest.mark.parametrize(
    'operation, symbol, calculate',
    [
        ('addition', '+', operator.add),
        ('subtraction', '-', operator.sub),
        ('multiplication', '•', operator.mul),
        ('division', '÷', operator.floordiv),
    ],
)
def test_quiz_returns_ten_correct_questions_as_json_strings(http, operation, symbol, calculate):
    response = http.get(f'/quiz/{operation}')
    assert response.status_code == 200
    assert len(response.json) == 10
    for raw in response.json:
        question = json.loads(raw)
        left, shown_symbol, right = re.search(r'(-?\d+) (\S+) (-?\d+)\?$', question['question']).groups()
        assert shown_symbol == question['operand'] == symbol
        if operation == 'division':
            assert int(right) != 0
            assert int(left) % int(right) == 0
        assert question['rightAnswer'] == calculate(int(left), int(right))
        choices = question['answerChoices']
        assert len(set(choices.values())) == 4
        assert choices['answerChoice3'] == question['rightAnswer']


def test_root_and_missing_resources(http, rooms):
    assert http.get('/').text == 'This API generates 10 questions for a Math quiz'
    for route in ('/quiz/invalid', '/joinquiz/missing', '/users/missing'):
        assert http.get(route).status_code == 404


def test_optional_frontend_serves_assets_and_client_routes(http, rooms, monkeypatch, tmp_path):
    monkeypatch.setitem(backend.app.config, 'FRONTEND_DIST', str(tmp_path))
    (tmp_path / 'index.html').write_text('<html>MathApp</html>')
    assets = tmp_path / 'assets'
    assets.mkdir()
    (assets / 'app.js').write_text('console.log("MathApp")')

    for route in ('/', '/choiceScreen', '/quiz', '/MathApp/quiz'):
        assert http.get(route).text == '<html>MathApp</html>'
    assert http.get('/assets/app.js').text == 'console.log("MathApp")'
    assert len(http.get('/quiz/addition').json) == 10
    assert http.get('/socket.io/?EIO=4&transport=polling').text.startswith('0{')
    for route in ('/assets/missing.js', '/quiz/fake', '/joinquiz/missing', '/users/missing'):
        assert http.get(route).status_code == 404


def test_multiplayer_quiz_from_room_creation_to_results(http, rooms, sockets):
    host, guest, outsider = sockets(), sockets(), sockets()
    host.emit('create_room', {'username': 'host', 'operation': 'division'})
    message, = host.get_received()
    assert message['name'] == 'message'
    username, lobby = message['args'].split()
    assert username == 'host'
    assert re.fullmatch(r'[\da-f]{6}-[\da-f]{6}', lobby)
    assert rooms.find_one({'roomId': lobby})['operation'] == 'division'
    assert http.get(f'/users/{lobby}').json == [{'username': 'host', 'quizSubmitted': 'false'}]

    host.emit('quiz_start', {'msg': lobby, 'quiz': [{'question': ''}]})
    assert [event['name'] for event in host.get_received()] == ['blank_quiz']
    quiz = [json.loads(raw) for raw in http.get('/quiz/division').json]
    host.emit('quiz_start', {'msg': lobby, 'quiz': quiz})
    assert http.get(f'/joinquiz/{lobby}').json == quiz

    guest.emit('existing_room', {'username': 'guest', 'lobbyCode': lobby})
    for client in (host, guest):
        assert [event['args'] for event in client.get_received()] == ['guest has joined the room']
    assert len(http.get(f'/users/{lobby}').json) == 2
    guest.emit('existing_room', {'username': 'guest', 'lobbyCode': lobby})
    outsider.emit('existing_room', {'username': 'outsider', 'lobbyCode': 'missing'})
    assert len(http.get(f'/users/{lobby}').json) == 2

    host.emit('submit_quiz', {'lobbyCode': lobby, 'username': 'host', 'score': 2})
    assert not host.get_received()
    guest.emit('submit_quiz', {'lobbyCode': lobby, 'username': 'guest', 'score': 10})
    for client in (host, guest):
        results, = client.get_received()
        assert results['name'] == 'all_submit'
        assert results['args'] == ['guest:10,host:2']
    assert not outsider.get_received()
    assert all(user['quizSubmitted'] == 'true' for user in http.get(f'/users/{lobby}').json)
    guest.emit('submit_quiz', {'lobbyCode': lobby, 'username': 'guest', 'score': 0})
    assert not host.get_received()

    guest.emit('leave', {'username': 'guest', 'room': lobby})
    left, = host.get_received()
    assert left['args'] == 'guest has left the room.'
    assert not guest.get_received()
    assert [user['username'] for user in http.get(f'/users/{lobby}').json] == ['host']
    host.emit('leave', {'username': 'host', 'room': lobby})
    assert http.get(f'/users/{lobby}').status_code == 404
