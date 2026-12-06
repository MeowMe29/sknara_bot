from flask import Flask, request, abort
import telebot
from bot import bot, init_db, process_monobank_event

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


@app.route("/mono_webhook_9f3k8x2m7q", methods=["GET", "POST"])
def mono_webhook():
    if request.method == "GET":
        return "OK", 200
    data = request.get_json(silent=True)
    if data:
        process_monobank_event(data)
    return "OK", 200


@app.route("/")
def index():
    return "Скнара працює!", 200
