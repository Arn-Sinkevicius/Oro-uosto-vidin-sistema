"""Redis užrakto demonstracija: du „dispečeriai“ vienu metu bando priskirti tuos pačius vartus.

Paleidimas (kad užraktas būtų laikomas 2 s):
    LOCK_DEMO_HOLD_MS=2000 docker compose up -d api      (PowerShell: $env:LOCK_DEMO_HOLD_MS=2000; docker compose up -d api)
    python scripts/lock_demo.py
Laukiamas rezultatas: viena užklausa 200 (arba 409 dėl verslo konflikto), kita - 409 „Resursą šiuo metu redaguoja...“.
"""
import datetime
import json
import sys
import threading
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000/api"


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


token = call("POST", "/auth/login", {"username": "dispecer", "password": "dispecer123"})[1]["token"]
day = (datetime.date.today() + datetime.timedelta(days=2)).isoformat()
flights = [f for f in call("GET", f"/flights?day={day}&direction=departure", token=token)[1] if not f["gate_id"]]
gate = call("GET", "/gates?status=open", token=token)[1][-1]
print(f"Vartai {gate['code']}; reisai {flights[0]['flight_number']} ir {flights[1]['flight_number']}")

results = {}


def assign(flight):
    results[flight["flight_number"]] = call("PUT", f"/flights/{flight['id']}/gate", {"gate_id": gate["id"]}, token)


threads = [threading.Thread(target=assign, args=(f,)) for f in flights[:2]]
for t in threads:
    t.start()
for t in threads:
    t.join()
for num, (status, body) in results.items():
    print(num, status, body.get("detail") or f"priskirta {body['gate_code']}")
