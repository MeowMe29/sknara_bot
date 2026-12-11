import json
import urllib.error
import urllib.request

URL = "https://MeowMe29.eu.pythonanywhere.com/mono_webhook_9f3k8x2m7q"
token = input("Token: ").strip()

try:
    req1 = urllib.request.Request(
        "https://api.monobank.ua/personal/client-info",
        headers={"X-Token": token},
    )
    with urllib.request.urlopen(req1, timeout=15) as r:
        info = json.loads(r.read().decode())
    print("Before:", info.get("webHookUrl"))

    req2 = urllib.request.Request(
        "https://api.monobank.ua/personal/webhook",
        data=json.dumps({"webHookUrl": URL}).encode(),
        headers={"X-Token": token, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req2, timeout=15) as r:
        print("Set:", r.read().decode())
except urllib.error.HTTPError as e:
    print("Error:", e.code, e.read().decode())
