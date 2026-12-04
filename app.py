from flask import Flask, request, abort
import telebot
from bot import bot, init_db

init_db()
app = Flask(__name__)


@app.route("/webhook", methods=["POST"])
def webhook():
    if request.headers.get("content-type") == "application/json":
        json_string = request.get_data().decode("utf-8")
        update = telebot.types.Update.de_json(json_string)
        bot.process_new_updates([update])
        return "OK", 200
    abort(403)


@app.route("/")
def index():
    return "Скнара працює!", 200
