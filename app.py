import json
import os
import random
import secrets

from dotenv import load_dotenv
from flask import Flask, abort, send_from_directory
from flask_cors import CORS
from flask_pymongo import PyMongo
from flask_socketio import SocketIO, emit, join_room, leave_room, send
from werkzeug.exceptions import NotFound

load_dotenv()
app = Flask(__name__)
app.config['FRONTEND_DIST'] = os.environ.get('FRONTEND_DIST')
app.config['MONGO_URI'] = (
    os.environ.get('MONGO_URI') or os.environ.get('DB_CONNECTION')
    or 'mongodb://127.0.0.1:27017/flaskmath'
)
origins = os.environ.get('CORS_ALLOWED_ORIGINS', '*')
allowed_origins = '*' if origins == '*' else [origin.strip() for origin in origins.split(',')]
CORS(app, origins=allowed_origins)
mongo = PyMongo(app)
socketio = SocketIO(app, async_mode='threading', cors_allowed_origins=allowed_origins)

OPERATIONS = {'addition', 'subtraction', 'multiplication', 'division', 'calculus'}


class Question:
    def __init__(self, operator, num1, num2):
        if operator == 'addition':
            self.rightAnswer = num1 + num2
            self.operand = '+'
        elif operator == 'subtraction':
            self.rightAnswer = num1 - num2
            self.operand = '-'
        elif operator == 'multiplication':
            self.rightAnswer = num1 * num2
            self.operand = '•'
        elif operator == 'division':
            num2 = nonzero_divisor(num2)
            num1 = find_evenly_divisible(num1, num2)
            self.rightAnswer = num1 // num2
            self.operand = '÷'
        self.question = f'What is the result  of {num1} {self.operand} {num2}?'
        self.answerChoices = AnswerChoices(self.rightAnswer)

    def toJSON(self):
        return json.dumps(self, default=lambda o: o.__dict__, sort_keys=True, indent=4)


def nonzero_divisor(num2):
    while num2 == 0:
        num2 = random.randrange(-25, 25)
    return num2


def find_evenly_divisible(num1, num2):
    if num1 % num2 != 0:
        num1 = num2 * random.randint(1, 25)
    return num1


class AnswerChoices:
    def __init__(self, rightAnswer):
        first, second, third = random.sample([*range(-15, 0), *range(1, 15)], 3)
        self.answerChoice1 = rightAnswer + first
        self.answerChoice2 = rightAnswer + second
        self.answerChoice3 = rightAnswer
        self.answerChoice4 = rightAnswer + third


def calculus_quiz():
    questions = []
    for coefficient in random.sample(range(2, 10), 5):
        point = random.randint(2, 5)
        for prompt, answer in (
            (f'What is the derivative of {coefficient}x² at x = {point}?', 2 * coefficient * point),
            (f'What is the integral of {coefficient}x from x = 0 to x = {point}?',
             coefficient * point ** 2 / 2),
        ):
            choices = list(vars(AnswerChoices(answer)).values())
            random.shuffle(choices)
            questions.append({'question': prompt, 'rightAnswer': answer, 'answerChoices': choices})
    return questions


def grade_calculus(quiz, answers):
    if isinstance(answers, dict) and set(answers) == {str(index) for index in range(len(quiz))}:
        answers = [answers[str(index)] for index in range(len(quiz))]
    if not isinstance(answers, list) or len(answers) != len(quiz):
        return None
    if any(type(answer) not in (int, float) or answer not in question['answerChoices']
           for question, answer in zip(quiz, answers)):
        return None
    return sum(answer == question['rightAnswer'] for question, answer in zip(quiz, answers))


@app.route("/")
def rootRoute():
    if app.config['FRONTEND_DIST']:
        return serve_frontend()
    return "This API generates 10 questions for a Math quiz", 200


@app.route('/<path:path>')
def serve_frontend(path=''):
    directory = app.config['FRONTEND_DIST']
    section, _, remainder = path.partition('/')
    if not directory or section in {'joinquiz', 'lobby', 'users', 'socket.io'} or (
        section == 'quiz' and remainder
    ):
        abort(404)
    if path:
        try:
            return send_from_directory(directory, path)
        except NotFound:
            if section == 'assets' or '.' in path.rsplit('/', 1)[-1]:
                raise
    return send_from_directory(directory, 'index.html')


@app.route("/quiz/<operation>")
def createQuiz(operation):
    if operation not in OPERATIONS:
        abort(404)
    if operation == 'calculus':
        return [json.dumps(question) for question in calculus_quiz()]
    allQuestions = []
    for _ in range(10):
        randomNum1 = random.randint(-25, 25)
        randomNum2 = random.randint(-25, 25)
        indivQuestion = Question(operation, randomNum1, randomNum2).toJSON()
        allQuestions.append(indivQuestion)
    return allQuestions


@app.route("/joinquiz/<lobbycode>")
def joinQuiz(lobbycode):
    roomData = mongo.db.Rooms.find_one({'roomId': lobbycode})
    if roomData is None:
        abort(404)
    return roomData['quiz']


@app.route("/lobby/<lobbyCode>")
def lobby_metadata(lobbyCode):
    room = mongo.db.Rooms.find_one({'roomId': lobbyCode}, {'roomId': 1, 'operation': 1})
    if room is None:
        abort(404)
    return {'roomId': room['roomId'], 'topic': room['operation']}


@app.route("/users/<lobbyCode>")
def allusers(lobbyCode):
    roomData = mongo.db.Rooms.find_one({'roomId': lobbyCode})
    if roomData is None:
        abort(404)
    return roomData['users']


@socketio.on('create_room')
def create_room(data):
    user = data['username']
    operation = data['operation']
    if operation not in OPERATIONS:
        return
    room = f'{secrets.token_hex(3)}-{secrets.token_hex(3)}'
    mongo.db.Rooms.insert_one({
        'roomId': room, 'operation': operation,
        'quiz': calculus_quiz() if operation == 'calculus' else {},
        'users': [{'username': user, 'quizSubmitted': 'false'}],
    })
    join_room(room)
    send(f'{user} {room}', to=room)


@socketio.on('quiz_start')
def quiz_start(data):
    quiz = data['quiz']
    roomId = data['msg']
    if not quiz or not quiz[0].get('question'):
        emit('blank_quiz')
        return
    mongo.db.Rooms.update_one(
        {'roomId': roomId, 'operation': {'$ne': 'calculus'}}, {'$set': {'quiz': quiz}},
    )


@socketio.on('existing_room')
def existing_room(data):
    newUser = data['username']
    lobby = data['lobbyCode']
    updated = mongo.db.Rooms.update_one(
        {'roomId': lobby, 'users.username': {'$ne': newUser}},
        {'$push': {'users': {'username': newUser, 'quizSubmitted': 'false'}}},
    )
    if not updated.matched_count and not mongo.db.Rooms.find_one({'roomId': lobby}):
        return
    join_room(lobby)
    if updated.modified_count:
        send(f'{newUser} has joined the room', to=lobby)


@socketio.on('leave')
def on_leave(data):
    username = data['username']
    room = data['room']
    leave_room(room)
    updated = mongo.db.Rooms.update_one(
        {'roomId': room}, {'$pull': {'users': {'username': username}}},
    )
    if updated.modified_count:
        mongo.db.Rooms.delete_one({'roomId': room, 'users': []})
        send(f'{username} has left the room.', to=room)


@socketio.on('submit_quiz')
def submit_quiz(data):
    lobby = data['lobbyCode']
    room = mongo.db.Rooms.find_one({'roomId': lobby})
    if room is None:
        return
    if room['operation'] == 'calculus':
        score = grade_calculus(room['quiz'], data.get('answers'))
        if score is None:
            return
    else:
        score = data['score']
    updated = mongo.db.Rooms.update_one(
        {'roomId': lobby, 'users': {'$elemMatch': {
            'username': data['username'], 'quizSubmitted': 'false'}}},
        {'$set': {'users.$.quizSubmitted': 'true', 'users.$.score': score}},
    )
    if not updated.modified_count:
        return
    room = mongo.db.Rooms.find_one_and_update(
        {'roomId': lobby, 'users.quizSubmitted': {'$ne': 'false'},
         'resultsSent': {'$ne': True}},
        {'$set': {'resultsSent': True}},
    )
    if room is not None:
        users = sorted(room['users'], key=lambda user: user['score'], reverse=True)
        scores = ','.join(f"{user['username']}:{user['score']}" for user in users)
        emit('all_submit', scores, to=lobby)
