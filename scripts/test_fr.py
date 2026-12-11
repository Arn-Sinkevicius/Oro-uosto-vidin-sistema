"""Funkcinių reikalavimų FR1–FR11 patikrinimas per API.

Paleidimas (kai sistema veikia, iš projekto aplanko):
    python scripts/test_fr.py
Testas sukuria bandomųjų duomenų (aviakompanija ZZ, terminalas TZ, darbuotojas „Testas Testauskas“).
Jie išsivalo sugeneravus duomenis iš naujo: docker compose exec api python -m app.seed
"""
import datetime as dt
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
B = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000/api"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = []


def callh(method, path, body=None, token=None):
    req = urllib.request.Request(B + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or "null"), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        txt = e.read()
        try:
            return e.code, json.loads(txt), dict(e.headers)
        except Exception:
            return e.code, txt.decode(), dict(e.headers)


def call(*a, **k):
    r = callh(*a, **k)
    return r[0], r[1]


def check(fr, name, cond, info=""):
    RESULTS.append((fr, name, bool(cond)))
    print(f"[{'OK ' if cond else 'FAIL'}] {fr} {name}" + (f"  -> {info}" if not cond and info else ""))


def redis(*args):
    return subprocess.run(["docker", "compose", "exec", "-T", "redis", "redis-cli", *args],
                          capture_output=True, text=True, cwd=ROOT).stdout.strip()


def login(u, p):
    s, b, _ = callh("POST", "/auth/login", {"username": u, "password": p})
    return s, b


# ---------- FR1 ----------
tok = {}
for u, p, role in [("admin", "admin123", "admin"), ("dispecer", "dispecer123", "dispatcher"),
                   ("personalas", "personalas123", "hr"), ("prekyba", "prekyba123", "retail"),
                   ("analitikas", "analitikas123", "analyst")]:
    s, b = login(u, p)
    tok[role] = b.get("token") if isinstance(b, dict) else None
    me = call("GET", "/auth/me", token=tok[role])[1]
    check("FR1", f"prisijungia {u} (rolė {role})", s == 200 and me.get("role") == role, (s, b))
check("FR1", "blogas slaptažodis atmetamas", login("admin", "blogas")[0] == 401)
check("FR1", "sesija laikoma Redis (session:<token>, TTL)", int(redis("TTL", f"session:{tok['analyst']}")) > 0)
check("FR1", "analitikas negali kurti aviakompanijos (403)",
      call("POST", "/airlines", {"code": "QQ", "name": "x", "country": "LT"}, tok["analyst"])[0] == 403)
check("FR1", "prekyba negali keisti reisų (403)", call("POST", "/schedules", {}, tok["retail"])[0] in (403, 422))
s, b = login("analitikas", "analitikas123")
call("POST", "/auth/logout", token=b["token"])
check("FR1", "po atsijungimo sesija nebegalioja (401)", call("GET", "/auth/me", token=b["token"])[0] == 401)

A, D, H, R = tok["admin"], tok["dispatcher"], tok["hr"], tok["retail"]

# ---------- FR2 ----------
s, al = call("POST", "/airlines", {"code": "ZZ", "name": "Testo Avialinijos", "country": "LT"}, D)
if s != 201:  # jau yra iš ankstesnio paleidimo
    al = next(x for x in call("GET", "/airlines", token=D)[1] if x["code"] == "ZZ")
check("FR2", "aviakompanijos sukūrimas", al.get("id"), (s, al))
s, al2 = call("POST", "/airlines", {"code": "ZY", "name": "Kita Testo", "country": "LV"}, D)
if s != 201:
    al2 = next(x for x in call("GET", "/airlines", token=D)[1] if x["code"] == "ZY")
regs = []
for i in range(3):
    s, ac = call("POST", "/aircraft", {"registration": f"LY-ZZ{i}", "airline_id": al["id"], "model": "A320",
                                       "capacity": 180}, D)
    if s != 201:
        ac = next(x for x in call("GET", f"/aircraft?airline_id={al['id']}", token=D)[1]
                  if x["registration"] == f"LY-ZZ{i}")
    regs.append(ac)
check("FR2", "orlaivio registravimas", all(r.get("id") for r in regs))
s, ac_other = call("POST", "/aircraft", {"registration": "YL-ZY0", "airline_id": al2["id"], "model": "A320",
                                         "capacity": 180}, D)
if s != 201:
    ac_other = call("GET", f"/aircraft?airline_id={al2['id']}", token=D)[1][0]
day = dt.date.today() + dt.timedelta(days=3)
s, m = call("POST", f"/aircraft/{regs[2]['id']}/maintenance",
            {"type": "A-check", "start": f"{day}T00:00:00", "end": f"{day}T23:59:00"}, D)
check("FR2", "techninės priežiūros planavimas", s == 201, (s, m))
s, b = call("POST", "/airports", {"iata": "ZZZ", "name": "Testo oro uostas", "city": "Testas", "country": "LT"}, D)
check("FR2", "krypties (oro uosto) pridėjimas", s in (201, 409), (s, b))
s, b = call("POST", "/terminals", {"code": "TZ", "name": "Testo terminalas"}, D)
check("FR2", "terminalo sukūrimas", s in (201, 409), (s, b))
gates = []
for code in ("Z1", "Z2"):
    s, g = call("POST", "/gates", {"code": code, "terminal_code": "TZ"}, D)
    if s != 201:
        g = next(x for x in call("GET", "/gates?terminal=TZ", token=D)[1] if x["code"] == code)
    gates.append(g)
check("FR2", "vartų sukūrimas", all(g.get("id") for g in gates))
s, b = call("PATCH", f"/gates/{gates[1]['id']}/status?status=closed", None, D)
check("FR2", "vartų uždarymas", s == 200 and b.get("status") == "closed", (s, b))

# ---------- FR3 ----------
sched = {}
for num, t in (("ZZ100", "10:00"), ("ZZ200", "10:20")):
    s, sc = call("POST", "/schedules", {"flight_number": num, "airline_id": al["id"], "direction": "departure",
                                       "other_airport": "ZZZ", "time": t, "days_of_week": [1, 2, 3, 4, 5, 6, 7],
                                       "valid_from": str(dt.date.today()),
                                       "valid_to": str(dt.date.today() + dt.timedelta(days=30))}, D)
    check("FR3", f"tvarkaraščio {num} sukūrimas", s == 201, (s, sc))
    s, g = call("POST", f"/schedules/{sc['id']}/generate",
                {"date_from": str(day - dt.timedelta(days=1)), "date_to": str(day)}, D)
    check("FR3", f"reisų generavimas iš {num}", s in (200, 201), (s, g))
    sched[num] = sc
fl = {f["flight_number"]: f for f in call("GET", f"/flights?day={day}&direction=departure", token=D)[1]
      if f["flight_number"] in ("ZZ100", "ZZ200")}
check("FR3", "sugeneruoti reisai matomi sąraše", len(fl) == 2, list(fl))
f1, f2 = fl["ZZ100"], fl["ZZ200"]
s, b = call("PATCH", f"/flights/{f1['id']}/status", {"status": "delayed",
                                                    "estimated_time": f"{day}T10:30:00"}, D)
check("FR3", "būsenos keitimas (vėluoja)", s == 200 and b.get("status") == "delayed", (s, b))
s, b = call("PATCH", f"/flights/{f1['id']}/status", {"status": "scheduled"}, D)
s, b = call("GET", f"/flights/{f1['id']}", token=D)
check("FR3", "būsenų istorija kaupiama", len(b.get("status_history", [])) >= 2, b.get("status_history"))
s, b = call("PATCH", f"/flights/{f1['id']}/status", {"status": "landed"}, D)
check("FR3", "netinkama būsena išvykimui atmetama", s in (400, 409, 422), (s, b))

# ---------- FR4 ----------
s, b = call("PUT", f"/flights/{f1['id']}/gate", {"gate_id": gates[0]["id"]}, D)
check("FR4", "vartų priskyrimas", s == 200 and b.get("gate_code") == "Z1", (s, b))
s, b = call("PUT", f"/flights/{f2['id']}/gate", {"gate_id": gates[0]["id"]}, D)
check("FR4", "persidengimas aptinkamas (409)", s == 409, (s, b))
s, b = call("PUT", f"/flights/{f2['id']}/gate", {"gate_id": gates[1]["id"]}, D)
check("FR4", "uždarų vartų priskirti negalima (409)", s == 409, (s, b))
redis("SET", f"lock:gate:{gates[0]['id']}", "kitas", "PX", "5000")
s, b = call("PUT", f"/flights/{f1['id']}/gate", {"gate_id": gates[0]["id"]}, D)
redis("DEL", f"lock:gate:{gates[0]['id']}")
check("FR4", "Redis užraktas blokuoja lygiagretų priskyrimą (409)", s == 409 and "redaguoja" in str(b), (s, b))

# ---------- FR5 ----------
s, b = call("PUT", f"/flights/{f1['id']}/aircraft", {"aircraft_id": regs[0]["id"]}, D)
check("FR5", "orlaivio priskyrimas", s == 200 and b.get("aircraft_registration") == "LY-ZZ0", (s, b))
s, b = call("PUT", f"/flights/{f2['id']}/aircraft", {"aircraft_id": regs[0]["id"]}, D)
check("FR5", "tas pats orlaivis dviem reisams vienu metu (409)", s == 409, (s, b))
s, b = call("PUT", f"/flights/{f2['id']}/aircraft", {"aircraft_id": regs[2]["id"]}, D)
check("FR5", "orlaivis techninėje priežiūroje (409)", s == 409, (s, b))
s, b = call("PUT", f"/flights/{f2['id']}/aircraft", {"aircraft_id": ac_other["id"]}, D)
check("FR5", "kitos aviakompanijos orlaivis (409)", s == 409, (s, b))
call("PATCH", f"/aircraft/{regs[1]['id']}/status?status=retired", None, D)
s, b = call("PUT", f"/flights/{f2['id']}/aircraft", {"aircraft_id": regs[1]["id"]}, D)
check("FR5", "neaktyvus orlaivis (409)", s == 409, (s, b))
call("PATCH", f"/aircraft/{regs[1]['id']}/status?status=active", None, D)

# ---------- FR6 ----------
stamp = dt.datetime.now().strftime("%H%M%S")
s, e = call("POST", "/employees", {"first_name": "Testas", "last_name": "Testauskas", "birth_date": "1990-01-01",
                                   "email": f"testas{stamp}@airport.example", "department": "flight_crew",
                                   "position": "Skrydžio palydovas",
                                   "employer": {"type": "airline", "id": al["id"], "name": al["name"]}}, H)
check("FR6", "darbuotojo įdarbinimas", s == 201, (s, e))
s, b = call("POST", f"/employees/{e['id']}/certifications",
            {"type": "CABIN_CREW", "number": "CAB-1", "issued_at": "2024-01-01", "expires_at": "2030-01-01"}, H)
check("FR6", "sertifikato pridėjimas", s == 201, (s, b))
s, b = call("POST", f"/employees/{e['id']}/certifications",
            {"type": "FIRST_AID", "number": "FA-1", "issued_at": "2020-01-01",
             "expires_at": str(dt.date.today() + dt.timedelta(days=10))}, H)
s, b = call("GET", "/employees/expiring-certifications?days=30", token=H)
check("FR6", "baigiantys galioti sertifikatai randami", any(x.get("id") == e["id"] or x.get("employee_id") == e["id"]
                                                          for x in (b if isinstance(b, list) else b.get("items", []))), b if not isinstance(b, list) else len(b))
now = dt.datetime.utcnow().replace(microsecond=0, second=0)
s1 = (now - dt.timedelta(hours=1)).isoformat()
e1 = (now + dt.timedelta(hours=7)).isoformat()
s, sh = call("POST", "/shifts", {"employee_id": e["id"], "start": s1, "end": e1, "location": "T1"}, H)
check("FR6", "pamainos suplanavimas", s == 201, (s, sh))
s, b = call("POST", "/shifts", {"employee_id": e["id"], "start": (now + dt.timedelta(hours=5)).isoformat(),
                                "end": (now + dt.timedelta(hours=10)).isoformat(), "location": "T1"}, H)
check("FR6", "persidengianti pamaina atmetama (409)", s == 409, (s, b))
s, b = call("POST", "/shifts", {"employee_id": e["id"], "start": (now + dt.timedelta(hours=12)).isoformat(),
                                "end": (now + dt.timedelta(hours=18)).isoformat(), "location": "T1"}, H)
check("FR6", "mažiau nei 11 val. poilsio atmetama (409)", s == 409, (s, b))
s, b = call("POST", f"/shifts/{sh['id']}/check-in", None, H)
check("FR6", "atsižymėjimas atvykus", s == 200, (s, b))
cur = call("GET", "/shifts/current", token=H)[1]
check("FR6", "matomas tarp šiuo metu dirbančių", any(x.get("employee_id") == e["id"] for x in cur["on_duty"]), str(cur)[:200])
s, b = call("POST", f"/shifts/{sh['id']}/check-out", None, H)
check("FR6", "atsižymėjimas išeinant", s == 200, (s, b))

# ---------- FR7 ----------
s, b = call("POST", f"/flights/{f1['id']}/crew", {"employee_id": e["id"], "role": "cabin_crew"}, D)
check("FR7", "įgulos narys su sertifikatu priskiriamas", s in (200, 201), (s, b))
s, b = call("POST", f"/flights/{f2['id']}/crew", {"employee_id": e["id"], "role": "cabin_crew"}, D)
check("FR7", "tas pats žmogus dviem reisams vienu metu (409)", s == 409, (s, b))
s, b = call("POST", f"/flights/{f2['id']}/crew", {"employee_id": e["id"], "role": "captain"}, D)
check("FR7", "be ATPL sertifikato kapitonu būti negali (409)", s == 409, (s, b))

# ---------- FR8 ----------
s, shop = call("POST", "/shops", {"name": f"Testo kioskas {stamp}", "category": "cafe", "terminal_code": "T1"}, R)
check("FR8", "parduotuvės sukūrimas", s == 201, (s, shop))
s, p = call("POST", f"/shops/{shop['id']}/products", {"sku": f"T-{stamp}", "name": "Testinė kava",
                                                     "price": 3.5, "stock": 3}, R)
check("FR8", "prekės pridėjimas", s == 201, (s, p))
s, b = call("POST", f"/shops/{shop['id']}/sales", {"items": [{"product_id": p["id"], "quantity": 2}]}, R)
check("FR8", "pardavimas registruojamas", s == 201, (s, b))
s, b = call("POST", f"/shops/{shop['id']}/sales", {"items": [{"product_id": p["id"], "quantity": 2}]}, R)
check("FR8", "parduoti daugiau nei likutis negalima (409)", s == 409, (s, b))
prods = call("GET", f"/shops/{shop['id']}", token=R)[1].get("products", [])
stock = next((x["stock"] for x in prods if x["id"] == p["id"]), None)
check("FR8", "likutis sumažėjo teisingai (3 - 2 = 1)", stock == 1, stock)

# ---------- FR9 ----------
call("GET", "/board?direction=departure")
s, b, h = callh("GET", "/board?direction=departure")
check("FR9", "švieslentė vieša (be prisijungimo)", s == 200)
check("FR9", "antra užklausa iš Redis cache (HIT)", h.get("x-cache") == "HIT", h.get("x-cache"))
call("PATCH", f"/flights/{f2['id']}/status", {"status": "delayed", "estimated_time": f"{day}T10:40:00"}, D)
s, b, h = callh("GET", "/board?direction=departure")
check("FR9", "pasikeitus reisui cache išvalomas (MISS)", h.get("x-cache") == "MISS", h.get("x-cache"))

# ---------- FR10 ----------
s, b = call("GET", "/search?q=Testauskas", token=D)
check("FR10", "bendra paieška randa darbuotoją", s == 200 and "Testauskas" in json.dumps(b, ensure_ascii=False), (s, str(b)[:200]))
s, b = call("GET", f"/flights?q=ZZ100&day={day}", token=D)
check("FR10", "reisų paieška", s == 200 and any(x["flight_number"] == "ZZ100" for x in b), (s, str(b)[:200]))
s, b = call("GET", "/employees?q=Testauskas", token=D)
items = b if isinstance(b, list) else b.get("items", [])
check("FR10", "darbuotojų paieška", s == 200 and len(items) >= 1, (s, str(b)[:200]))
s, b = call("GET", "/products/search?q=kava", token=D)
check("FR10", "prekių paieška", s == 200 and len(b) >= 1, (s, str(b)[:200]))
s, b = call("GET", "/search?q=Duty", token=D)
check("FR10", "parduotuvių paieška", s == 200 and "Duty" in json.dumps(b), (s, str(b)[:200]))

# ---------- FR11 ----------
for path in ["/reports/flights?period=day", "/reports/delays?group=airline", "/reports/delays?group=destination",
             "/reports/delays?group=hour", "/reports/gates", "/reports/passenger-flow?checkpoint=security",
             "/reports/sales?group=shop", "/reports/top-products", "/reports/staff-hours?group=department",
             "/reports/dashboard"]:
    s, b, h = callh("GET", path, token=tok["admin"])
    rows = b.get("rows", b) if isinstance(b, dict) else b
    n = len(rows) if isinstance(rows, list) else (1 if b else 0)
    check("FR11", f"{path} ({n} eil.)", s == 200 and n > 0, (s, str(b)[:200]))
s, b, h = callh("GET", "/reports/delays?group=airline", token=A)
check("FR11", "ataskaitos kaupiamos Redis cache", h.get("x-cache") == "HIT", h.get("x-cache"))

ok = sum(r[2] for r in RESULTS)
print(f"\nIš viso: {ok}/{len(RESULTS)} patikrinimų praėjo")
for fr in sorted({r[0] for r in RESULTS}, key=lambda x: int(x[2:])):
    rs = [r for r in RESULTS if r[0] == fr]
    print(f"  {fr}: {sum(r[2] for r in rs)}/{len(rs)}")
sys.exit(0 if ok == len(RESULTS) else 1)
