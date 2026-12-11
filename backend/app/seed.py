"""Testinių duomenų generatorius.

Paleidimas:  docker compose exec api python -m app.seed
Išvalo MongoDB, ClickHouse ir Redis, sugeneruoja 30 dienų istoriją ir kelių ateities dienų reisus.
"""
import asyncio
import random
import unicodedata
from datetime import date, datetime, time, timedelta

from bson import ObjectId

from .auth import hash_password
from .db import ch, db, mongo, redis
from .events import TABLES, create_tables, flight_event_row, insert_sync
from .main import create_indexes
from .routers.flights import build_flight, occupancy, overlaps
from .utils import now

random.seed(42)
HISTORY_DAYS = 30
FUTURE_DAYS = 3

AIRPORTS = [
    ("VNO", "Vilniaus oro uostas", "Vilnius", "Lietuva"), ("RIX", "Riga International", "Ryga", "Latvija"),
    ("TLL", "Tallinn Airport", "Talinas", "Estija"), ("HEL", "Helsinki-Vantaa", "Helsinkis", "Suomija"),
    ("ARN", "Stockholm Arlanda", "Stokholmas", "Švedija"), ("CPH", "Copenhagen Kastrup", "Kopenhaga", "Danija"),
    ("OSL", "Oslo Gardermoen", "Oslas", "Norvegija"), ("FRA", "Frankfurt am Main", "Frankfurtas", "Vokietija"),
    ("MUC", "Munich", "Miunchenas", "Vokietija"), ("BER", "Berlin Brandenburg", "Berlynas", "Vokietija"),
    ("WAW", "Warsaw Chopin", "Varšuva", "Lenkija"), ("AMS", "Amsterdam Schiphol", "Amsterdamas", "Nyderlandai"),
    ("LHR", "London Heathrow", "Londonas", "JK"), ("LTN", "London Luton", "Londonas", "JK"),
    ("DUB", "Dublin", "Dublinas", "Airija"), ("CDG", "Paris Charles de Gaulle", "Paryžius", "Prancūzija"),
    ("BCN", "Barcelona El Prat", "Barselona", "Ispanija"), ("MAD", "Madrid Barajas", "Madridas", "Ispanija"),
    ("FCO", "Rome Fiumicino", "Roma", "Italija"), ("MXP", "Milan Malpensa", "Milanas", "Italija"),
    ("VIE", "Vienna", "Viena", "Austrija"), ("ZRH", "Zurich", "Ciurichas", "Šveicarija"),
    ("PRG", "Prague", "Praha", "Čekija"), ("BUD", "Budapest", "Budapeštas", "Vengrija"),
    ("IST", "Istanbul", "Stambulas", "Turkija"), ("AYT", "Antalya", "Antalija", "Turkija"),
    ("TFS", "Tenerife South", "Tenerifė", "Ispanija"), ("ATH", "Athens", "Atėnai", "Graikija"),
    ("DXB", "Dubai International", "Dubajus", "JAE"), ("TLV", "Tel Aviv Ben Gurion", "Tel Avivas", "Izraelis"),
]

# Išgalvotos aviakompanijos
AIRLINES = [
    ("BW", "Baltic Wings", "Lietuva"), ("NS", "Nordic Sky", "Švedija"), ("AE", "Aurora Express", "Suomija"),
    ("CJ", "Central Jet", "Vokietija"), ("MA", "Mediterra Air", "Italija"), ("PK", "Polar Link", "Norvegija"),
    ("AT", "Amber Travel", "Latvija"), ("SF", "SunFly Charter", "Ispanija"),
]
MODELS = [("A320", 180), ("A321", 220), ("B737-800", 189), ("E190", 100), ("ATR72", 70), ("CRJ900", 90)]

MALE_FIRST = ["Jonas", "Tomas", "Mantas", "Lukas", "Paulius", "Darius", "Andrius", "Mindaugas", "Rokas", "Karolis",
              "Matas", "Domantas", "Giedrius", "Vytautas", "Justas", "Marius", "Arnas", "Ignas", "Edvinas", "Saulius"]
FEMALE_FIRST = ["Rūta", "Eglė", "Ieva", "Gabija", "Austėja", "Monika", "Greta", "Lina", "Indrė", "Kotryna",
                "Agnė", "Laura", "Simona", "Vaida", "Ugnė", "Milda", "Justina", "Aistė", "Emilija", "Dovilė"]
LAST = ["Kazlauskas", "Jankauskas", "Petrauskas", "Stankevičius", "Vasiliauskas", "Žukauskas", "Butkus",
        "Paulauskas", "Urbonas", "Kavaliauskas", "Navickas", "Ramanauskas", "Savickas", "Rimkus", "Baranauskas",
        "Sakalauskas", "Žilinskas", "Mockus", "Lukoševičius", "Vaitkus", "Kairys", "Adomaitis", "Balčiūnas",
        "Bagdonas", "Dambrauskas", "Daukša", "Gudaitis", "Jonaitis", "Kateiva", "Kučinskas", "Lukauskas",
        "Malinauskas", "Marcinkevičius", "Mikalauskas", "Morkūnas", "Norkus", "Pocius", "Rutkauskas", "Šimkus",
        "Tamošiūnas", "Venckus", "Vitkus", "Zabiela", "Žemaitis", "Ambrazevičius", "Andriuškevičius",
        "Aleksandravičius", "Bernotas", "Bielskis", "Budrys", "Čepulis", "Dirgėla", "Eidukas", "Gailius", "Grigas",
        "Jakštas", "Jurgaitis", "Kalvaitis", "Kasparavičius", "Kriaučiūnas", "Kuzminskas", "Laurinavičius",
        "Levickas", "Matulevičius", "Milius", "Narbutas", "Pakalnis", "Pranckevičius", "Radzevičius", "Ražanskas",
        "Sabaliauskas", "Mickus", "Skirmantas", "Stasiulis", "Šidlauskas", "Šukys", "Tamulis", "Urbonavičius",
        "Valančius", "Vaitkevičius", "Vilkas", "Zaleckas", "Žvirblis", "Abromavičius", "Banys", "Barkauskas",
        "Bružas", "Černiauskas", "Daugėla", "Gintalas", "Grybauskas", "Jasaitis", "Juknevičius", "Kanapickas",
        "Karpavičius", "Klimas", "Kudirka", "Lapinskas", "Mačiulis", "Masiulis", "Misevičius", "Noreika", "Orlovas",
        "Petkus", "Puodžiukas", "Ruzgas", "Sadauskas", "Simonaitis", "Steponavičius", "Šalkauskas", "Taraškevičius",
        "Tumas", "Valaitis", "Vyšniauskas", "Zdanavičius", "Žiemys", "Augustinas", "Baltrušaitis", "Bartkus",
        "Butkevičius", "Danilevičius", "Gedvilas", "Gylys", "Jasiūnas", "Juodis", "Kalinauskas", "Krasauskas",
        "Lazauskas", "Mažeika", "Motiejūnas", "Pilkauskas", "Rakauskas", "Rimkevičius", "Sereika", "Strazdas",
        "Šatas", "Tamkus", "Ulevičius", "Variakojis", "Zubrus", "Žalys", "Antanaitis", "Bučinskas", "Daunoras",
        "Galinis", "Ivanauskas", "Jurkus", "Kirkilas", "Lenkauskas"]
SHOPS = [
    ("Baltic Duty Free", "duty_free", "T1", "Už saugumo patikros, centrinė zona"),
    ("Amber Gallery", "souvenirs", "T1", "Prie vartų A3"),
    ("Sky Café", "cafe", "T1", "Prie vartų A5"),
    ("Gintaro Kepyklėlė", "food", "T1", "Atvykimo salė"),
    ("Tech Travel", "electronics", "T1", "Už saugumo patikros"),
    ("Knygų Kampelis", "books", "T1", "Prie vartų A7"),
    ("Vaistinė 24", "pharmacy", "T1", "Išvykimo salė"),
    ("North Duty Free", "duty_free", "T2", "Už saugumo patikros"),
    ("Runway Burger", "food", "T2", "Prie vartų B2"),
    ("Kavos Pertrauka", "cafe", "T2", "Prie vartų B5"),
    ("Linen & Co", "fashion", "T2", "Centrinė zona"),
    ("Suvenyrai LT", "souvenirs", "T2", "Prie vartų B1"),
]
PRODUCTS = {
    "duty_free": [("Kvepalai 50 ml", 68.0), ("Viskis 0,7 l", 39.9), ("Šokoladų rinkinys", 14.5),
                  ("Lūpų dažai", 24.0), ("Konjakas 0,5 l", 45.0), ("Cigarečių blokas", 52.0),
                  ("Kremas veidui", 33.0), ("Džinas 1 l", 29.9), ("Saldainių dėžutė", 9.9), ("Akiniai nuo saulės", 89.0)],
    "souvenirs": [("Gintaro apyrankė", 35.0), ("Magnetukas", 4.5), ("Lino rankšluostis", 18.0),
                  ("Marškinėliai LT", 22.0), ("Medinis šaukštas", 9.0), ("Gintaro karoliai", 79.0),
                  ("Atvirukas", 1.5), ("Puodelis", 12.0)],
    "cafe": [("Kapučinas", 3.9), ("Latė", 4.2), ("Espresas", 2.8), ("Kruasanas", 3.2),
             ("Sumuštinis su vištiena", 6.9), ("Arbata", 2.9), ("Pyragas", 4.5), ("Vanduo 0,5 l", 2.2)],
    "food": [("Cepelinai", 11.9), ("Burgeris", 12.5), ("Salotos", 8.9), ("Kibinas", 4.5), ("Pica", 10.9),
             ("Bulvytės", 3.9), ("Gaivusis gėrimas", 2.9), ("Alus 0,5 l", 5.5)],
    "electronics": [("Ausinės", 79.0), ("Įkroviklis USB-C", 19.9), ("Išorinė baterija", 34.9),
                    ("Kelioninis adapteris", 24.9), ("Kabelis", 12.9), ("Kaklo pagalvėlė", 21.0)],
    "books": [("Romanas", 16.9), ("Žurnalas", 5.9), ("Kelionių vadovas", 19.9), ("Vaikiška knyga", 11.9),
              ("Laikraštis", 2.5), ("Kryžiažodžiai", 3.9)],
    "pharmacy": [("Galvos skausmo tabletės", 5.9), ("Kramtomoji guma", 1.9), ("Kaukės", 4.9),
                 ("Ausų kamštukai", 3.5), ("Rankų kremas", 6.9), ("Pleistrai", 3.2)],
    "fashion": [("Lininiai marškiniai", 59.0), ("Šalikas", 29.0), ("Kepurė", 19.0), ("Rankinė", 89.0),
                ("Kojinės", 9.0), ("Suknelė", 99.0)],
}


def ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def female_form(last: str) -> str:
    """Kazlauskas -> Kazlauskienė, Stankevičius -> Stankevičienė, Kudirka -> Kudirkienė."""
    for end in ("ius", "as", "us", "is", "ys", "a"):
        if last.endswith(end):
            return last[:-len(end)] + "ienė"
    return last


surname_uses: dict[str, int] = {}
MAX_PER_SURNAME = 2


def rand_person():
    female = random.random() < 0.5
    first = random.choice(FEMALE_FIRST if female else MALE_FIRST)
    free = [s for s in LAST if surname_uses.get(s, 0) < MAX_PER_SURNAME]
    if not free:
        raise RuntimeError("Per mažai pavardžių: papildykite LAST sąrašą")
    last = random.choice(free)
    surname_uses[last] = surname_uses.get(last, 0) + 1
    return first, female_form(last) if female else last


def dt(d: date, hh=0, mm=0) -> datetime:
    return datetime.combine(d, time(hh, mm))


async def clear():
    for name in await db.list_collection_names():
        await db.drop_collection(name)
    for table in TABLES:
        ch().command(f"DROP TABLE IF EXISTS {table}")
    await redis.flushdb()
    await create_indexes()
    create_tables()


async def main():
    t0 = now()
    today = t0.date()
    print("Valoma...")
    await clear()

    # ---------- Kryptys, aviakompanijos, orlaiviai ----------
    await db.airports.insert_many([{"iata": a, "name": n, "city": c, "country": k} for a, n, c, k in AIRPORTS])
    city = {a: c for a, _, c, _ in AIRPORTS}
    airlines = [{"_id": ObjectId(), "code": c, "name": n, "country": k,
                 "contact_email": f"ops@{ascii(n).replace(' ', '')}.example", "created_at": t0}
                for c, n, k in AIRLINES]
    await db.airlines.insert_many(airlines)

    aircraft, used_regs = [], set()
    for al in airlines:
        for _ in range(random.randint(4, 6)):
            model, cap = random.choice(MODELS)
            while (reg := f"{random.choice(['LY', 'SE', 'OH', 'D', 'I', 'LN', 'YL', 'EC'])}-"
                          f"{''.join(random.choices('ABCDEFGHJKLMNPRSTUVWXYZ', k=3))}") in used_regs:
                pass
            used_regs.add(reg)
            aircraft.append({"_id": ObjectId(), "registration": reg, "airline_id": al["_id"],
                             "airline_code": al["code"], "model": model, "capacity": cap,
                             "manufactured_year": random.randint(2006, 2023), "status": "active", "created_at": t0})
    for ac in random.sample(aircraft, 3):
        ac["status"] = "maintenance"
    await db.aircraft.insert_many(aircraft)
    maint = []
    for ac in aircraft:
        if ac["status"] == "maintenance":
            maint.append({"aircraft_id": ac["_id"], "registration": ac["registration"], "type": "C-check",
                          "start": t0 - timedelta(days=2), "end": t0 + timedelta(days=4), "notes": "Planinė patikra",
                          "created_at": t0})
        if random.random() < 0.4:
            s = dt(today - timedelta(days=random.randint(5, 60)), 1)
            maint.append({"aircraft_id": ac["_id"], "registration": ac["registration"], "type": "A-check",
                          "start": s, "end": s + timedelta(hours=10), "notes": "", "created_at": t0})
    await db.maintenance.insert_many(maint)
    fleet = {al["_id"]: [a for a in aircraft if a["airline_id"] == al["_id"] and a["status"] == "active"]
             for al in airlines}

    # ---------- Terminalai ir vartai ----------
    await db.terminals.insert_many([{"code": "T1", "name": "Pagrindinis terminalas"},
                                    {"code": "T2", "name": "Šiaurinis terminalas"}])
    gates = ([{"code": f"A{i}", "terminal_code": "T1", "type": "contact", "status": "open"} for i in range(1, 9)]
             + [{"code": f"R{i}", "terminal_code": "T1", "type": "remote", "status": "open"} for i in range(1, 5)]
             + [{"code": f"B{i}", "terminal_code": "T2", "type": "contact", "status": "open"} for i in range(1, 7)])
    gates[11]["status"] = "maintenance"
    for g in gates:
        g["_id"] = ObjectId()
    await db.gates.insert_many(gates)
    open_gates = [g for g in gates if g["status"] == "open"]

    # ---------- Tvarkaraščiai ----------
    schedules = []
    destinations = [a[0] for a in AIRPORTS if a[0] != "VNO"]
    for al in airlines:
        for i, dest in enumerate(random.sample(destinations, random.randint(4, 7))):
            days = sorted(random.sample(range(1, 8), random.randint(4, 7)))
            dep_h = random.randint(5, 21)
            dep = f"{dep_h:02d}:{random.choice(range(0, 60, 5)):02d}"
            arr = f"{max(0, dep_h - random.randint(2, 4)):02d}:{random.choice(range(0, 60, 5)):02d}"
            base = 100 + i * 10
            for direction, num, tm in (("departure", base + 1, dep), ("arrival", base + 2, arr)):
                schedules.append({
                    "_id": ObjectId(), "flight_number": f"{al['code']}{num}", "airline_id": al["_id"],
                    "airline_code": al["code"], "direction": direction, "other_airport": dest,
                    "other_city": city[dest], "time": tm, "days_of_week": days,
                    "valid_from": dt(today - timedelta(days=90)), "valid_to": dt(today + timedelta(days=180)),
                    "default_aircraft_model": None, "created_at": t0})
    await db.schedules.insert_many(schedules)
    print(f"Tvarkaraščių: {len(schedules)}")

    # ---------- Reisai ----------
    flights = []
    for offset in range(-HISTORY_DAYS, FUTURE_DAYS + 1):
        d = today + timedelta(days=offset)
        for s in schedules:
            if d.isoweekday() in s["days_of_week"]:
                f = build_flight(s, d, random.choice(fleet[s["airline_id"]]))
                f["_id"] = ObjectId()
                f["status_history"] = [{"status": "scheduled", "at": f["scheduled_time"] - timedelta(days=7),
                                        "by": "system"}]
                flights.append(f)
    flights.sort(key=lambda f: f["scheduled_time"])

    ch_flight, gate_busy = [], {g["_id"]: [] for g in open_gates}
    for f in flights:
        st = f["scheduled_time"]
        r = random.random()
        delay = random.randint(0, 15) if r < 0.72 else random.randint(16, 60) if r < 0.92 else random.randint(61, 200)
        cancelled = random.random() < 0.02
        actual = st + timedelta(minutes=delay)
        final = "departed" if f["direction"] == "departure" else "landed"

        if cancelled and st < t0 + timedelta(hours=6):
            f["status"] = "cancelled"
            f["status_history"].append({"status": "cancelled", "at": st - timedelta(hours=3), "by": "dispecer"})
        elif actual <= t0:
            f["status"] = final
            f["actual_time"] = actual
            f["delay_min"] = delay
            if delay > 15:
                f["estimated_time"] = actual
            f["status_history"].append({"status": final, "at": actual, "by": "dispecer"})
        elif st <= t0 + timedelta(hours=3) and delay > 15:
            f["status"] = "delayed"
            f["estimated_time"] = actual
            f["status_history"].append({"status": "delayed", "at": t0 - timedelta(minutes=20), "by": "dispecer"})
        elif f["direction"] == "departure" and timedelta(0) < st - t0 <= timedelta(minutes=40):
            f["status"] = "boarding"
            f["status_history"].append({"status": "boarding", "at": st - timedelta(minutes=40), "by": "dispecer"})

        # vartų priskyrimas (paliekame dalį ateities reisų be vartų - demonstracijai)
        leave_empty = st > t0 + timedelta(hours=1) and (st.date() > today or random.random() < 0.25)
        if f["status"] != "cancelled" and not leave_empty:
            win = occupancy(f)
            pool = [g for g in open_gates if (g["type"] == "remote") == (random.random() < 0.15)] or open_gates
            random.shuffle(pool)
            for g in pool + open_gates:
                if not any(overlaps(win, w) for w in gate_busy[g["_id"]]):
                    gate_busy[g["_id"]].append(win)
                    f.update(gate_id=g["_id"], gate_code=g["code"], terminal_code=g["terminal_code"])
                    break

        if f["status"] in ("departed", "landed"):
            ch_flight.append(flight_event_row(f, "completed", f["actual_time"], delay_min=delay))
        elif f["status"] == "cancelled":
            ch_flight.append(flight_event_row(f, "cancelled", st - timedelta(hours=3)))

    print(f"Reisų: {len(flights)}")

    # ---------- Darbuotojai ----------
    employees, used_emails = [], set()

    def make_emp(dept, position, certs, employer):
        first, last = rand_person()
        base = f"{ascii(first)}.{ascii(last)}"
        email, n = f"{base}@airport.example", 1
        while email in used_emails:
            n += 1
            email = f"{base}{n}@airport.example"
        used_emails.add(email)
        cert_docs = []
        for c in certs:
            issued = today - timedelta(days=random.randint(100, 1000))
            r = random.random()
            expires = today + timedelta(days=random.randint(-20, -1) if r < 0.04 else
                                        random.randint(1, 30) if r < 0.12 else random.randint(60, 900))
            cert_docs.append({"type": c, "number": f"{c[:3]}-{random.randint(10000, 99999)}",
                              "issued_at": dt(issued), "expires_at": dt(expires)})
        emp = {"_id": ObjectId(), "first_name": first, "last_name": last,
               "birth_date": dt(date(random.randint(1965, 2003), random.randint(1, 12), random.randint(1, 28))),
               "email": email, "phone": f"+3706{random.randint(1000000, 9999999)}", "department": dept,
               "position": position, "employer": employer,
               "hired_at": dt(today - timedelta(days=random.randint(30, 4000))), "status": "active",
               "certifications": cert_docs, "created_at": t0}
        employees.append(emp)
        return emp

    airport_emp = {"type": "airport", "id": None, "name": "Oro uostas"}
    for al in airlines:
        employer = {"type": "airline", "id": al["_id"], "name": al["name"]}
        for _ in range(4):
            make_emp("flight_crew", "Kapitonas", ["ATPL", "FIRST_AID"], employer)
        for _ in range(4):
            make_emp("flight_crew", "Antrasis pilotas", [random.choice(["ATPL", "CPL"]), "FIRST_AID"], employer)
        for _ in range(10):
            make_emp("flight_crew", "Skrydžio palydovas", ["CABIN_CREW", "FIRST_AID"], employer)
    for _ in range(35):
        make_emp("ground_handling", random.choice(["Krovėjas", "Peronų dispečeris", "Lėktuvų vilkikų vairuotojas"]),
                 ["RAMP_SAFETY"] + (["DANGEROUS_GOODS"] if random.random() < 0.3 else []), airport_emp)
    for _ in range(20):
        make_emp("operations", "Registracijos / vartų agentas", ["PASSENGER_SERVICE"], airport_emp)
    for _ in range(6):
        make_emp("operations", "Skrydžių dispečeris", [], airport_emp)
    for _ in range(28):
        make_emp("security", "Saugumo patikros darbuotojas", ["SECURITY_SCREENING"], airport_emp)
    for _ in range(8):
        make_emp("administration", random.choice(["Personalo specialistas", "Analitikas", "Vadybininkas"]), [],
                 airport_emp)

    shops = []
    for name, cat, term, loc in SHOPS:
        shops.append({"_id": ObjectId(), "name": name, "category": cat, "terminal_code": term, "location": loc,
                      "tenant_company": f"{name} UAB", "opening_hours": "05:00-23:00", "airside": True,
                      "created_at": t0})
    for s in shops:
        for i in range(random.randint(2, 3)):
            make_emp("retail", "Pardavėjas-konsultantas" if i else "Parduotuvės vadovas", ["FIRST_AID"][:i % 2],
                     {"type": "shop", "id": s["_id"], "name": s["name"]})
    await db.employees.insert_many(employees)
    print(f"Darbuotojų: {len(employees)}")

    # įgulos ateities išvykimams
    by_airline_role = {}
    for e in employees:
        if e["department"] == "flight_crew":
            by_airline_role.setdefault((e["employer"]["id"], e["position"]), []).append(e)
    busy: dict = {}
    role_map = [("Kapitonas", "captain", 1), ("Antrasis pilotas", "first_officer", 1),
                ("Skrydžio palydovas", "cabin_crew", 3)]
    for f in flights:
        if f["direction"] != "departure" or f["status"] == "cancelled" or \
                not (t0 - timedelta(hours=2) < f["scheduled_time"] < t0 + timedelta(hours=36)):
            continue
        if random.random() < 0.2:
            continue  # dalis reisų be įgulos - demonstracijai
        for position, role, count in role_map:
            pool = by_airline_role.get((f["airline_id"], position), [])[:]
            random.shuffle(pool)
            for e in pool:
                if count == 0:
                    break
                times = busy.setdefault(e["_id"], [])
                if any(abs((f["scheduled_time"] - x).total_seconds()) < 4 * 3600 for x in times):
                    continue
                times.append(f["scheduled_time"])
                f["crew"].append({"employee_id": e["_id"], "name": f"{e['first_name']} {e['last_name']}",
                                  "role": role})
                count -= 1
    await db.flights.insert_many(flights)

    # ---------- Pamainos ----------
    shifts, ch_staff = [], []
    for e in employees:
        if e["department"] == "flight_crew":
            continue
        start_hour = random.choice([6, 14, 22] if e["department"] in ("security", "ground_handling") else [6, 8, 14])
        for offset in range(-HISTORY_DAYS, FUTURE_DAYS + 1):
            d = today + timedelta(days=offset)
            if random.random() < 2 / 7:
                continue
            s, en = dt(d, start_hour), dt(d, start_hour) + timedelta(hours=8)
            sh = {"_id": ObjectId(), "employee_id": e["_id"], "employee_name": f"{e['first_name']} {e['last_name']}",
                  "department": e["department"], "position": e["position"], "start": s, "end": en,
                  "location": {"security": "Saugumo patikra", "ground_handling": "Peronas",
                               "retail": e["employer"]["name"]}.get(e["department"], "Administracija"),
                  "status": "planned", "check_in": None, "check_out": None, "created_at": t0}
            if en <= t0:
                cin = s + timedelta(minutes=random.randint(-10, 12))
                cout = en + timedelta(minutes=random.randint(-5, 45))
                hours = round((cout - cin).total_seconds() / 3600, 2)
                sh.update(status="completed", check_in=cin, check_out=cout, hours=hours)
                base = {"employee_id": str(e["_id"]), "employee_name": sh["employee_name"],
                        "department": e["department"], "position": e["position"], "shift_id": str(sh["_id"])}
                ch_staff.append(base | {"ts": cin, "event": "check_in"})
                ch_staff.append(base | {"ts": cout, "event": "check_out", "hours": hours})
            elif s <= t0 and random.random() < 0.93:
                sh.update(status="in_progress", check_in=s + timedelta(minutes=random.randint(-10, 10)))
            shifts.append(sh)
    await db.shifts.insert_many(shifts)
    print(f"Pamainų: {len(shifts)}")

    # ---------- Prekės ----------
    products = []
    for s in shops:
        for i, (name, price) in enumerate(PRODUCTS[s["category"]]):
            products.append({"_id": ObjectId(), "shop_id": s["_id"], "sku": f"{s['category'][:3].upper()}-{i + 1:03d}",
                             "name": name, "price": price, "stock": random.randint(20, 300)})
    await db.products.insert_many(products)
    shop_products = {s["_id"]: [p for p in products if p["shop_id"] == s["_id"]] for s in shops}
    shops_by_term = {t: [s for s in shops if s["terminal_code"] == t] for t in ("T1", "T2")}

    # ---------- Keleiviai ir pardavimai ----------
    ch_pax, ch_sales, sales = [], [], []
    for f in flights:
        if f["direction"] != "departure" or f["status"] != "departed":
            continue
        term = f.get("terminal_code") or "T1"
        for _ in range(f["passengers_expected"]):
            sec_ts = f["scheduled_time"] - timedelta(minutes=random.randint(35, 150))
            peak = sec_ts.hour in (5, 6, 7, 16, 17, 18)
            wait = int(random.expovariate(1 / (420 if peak else 180)))
            ch_pax.append({"ts": sec_ts, "flight_id": str(f["_id"]), "flight_number": f["flight_number"],
                           "airline_code": f["airline_code"], "checkpoint": "security", "terminal": term,
                           "gate": f.get("gate_code") or "", "wait_sec": min(wait, 3600)})
            board_ts = f["scheduled_time"] - timedelta(minutes=random.randint(8, 35))
            ch_pax.append({"ts": board_ts, "flight_id": str(f["_id"]), "flight_number": f["flight_number"],
                           "airline_code": f["airline_code"], "checkpoint": "boarding", "terminal": term,
                           "gate": f.get("gate_code") or "", "wait_sec": random.randint(5, 90)})
            if random.random() < 0.33:
                shop = random.choice(shops_by_term[term])
                ts = sec_ts + (board_ts - sec_ts) * random.random()
                ts = ts.replace(microsecond=0)
                sale_id = ObjectId()
                lines = []
                for p in random.sample(shop_products[shop["_id"]], random.choice([1, 1, 1, 2, 2, 3])):
                    q = random.choice([1, 1, 1, 2])
                    lines.append({"product_id": p["_id"], "name": p["name"], "quantity": q,
                                  "unit_price": p["price"], "amount": round(p["price"] * q, 2)})
                    ch_sales.append({"ts": ts, "sale_id": str(sale_id), "shop_id": str(shop["_id"]),
                                     "shop_name": shop["name"], "category": shop["category"], "terminal": term,
                                     "product_id": str(p["_id"]), "product_name": p["name"], "quantity": q,
                                     "unit_price": p["price"], "amount": round(p["price"] * q, 2)})
                sales.append({"_id": sale_id, "shop_id": shop["_id"], "shop_name": shop["name"], "items": lines,
                              "total": round(sum(x["amount"] for x in lines), 2),
                              "payment_method": random.choice(["card", "card", "card", "cash"]),
                              "cashier": "prekyba", "ts": ts})
    await db.shops.insert_many(shops)
    for i in range(0, len(sales), 10000):
        await db.sales.insert_many(sales[i:i + 10000])
    print(f"Pardavimų: {len(sales)}, keleivių įvykių: {len(ch_pax)}")

    # ---------- ClickHouse ----------
    for table, rows in (("flight_events", ch_flight), ("passenger_events", ch_pax), ("sales", ch_sales),
                        ("staff_events", ch_staff)):
        for i in range(0, len(rows), 50000):
            insert_sync(table, rows[i:i + 50000])
        print(f"ClickHouse {table}: {len(rows)}")

    # ---------- Naudotojai ----------
    hr_emp = next(e for e in employees if e["position"] == "Personalo specialistas") \
        if any(e["position"] == "Personalo specialistas" for e in employees) else None
    users = [("admin", "admin123", "admin", "Sistemos administratorius", None),
             ("dispecer", "dispecer123", "dispatcher", "Skrydžių dispečeris", None),
             ("personalas", "personalas123", "hr", "Personalo specialistas", hr_emp["_id"] if hr_emp else None),
             ("prekyba", "prekyba123", "retail", "Prekybos vadybininkas", None),
             ("analitikas", "analitikas123", "analyst", "Duomenų analitikas", None)]
    await db.users.insert_many([{"username": u, "password_hash": hash_password(p), "role": r, "full_name": n,
                                 "employee_id": e, "created_at": t0} for u, p, r, n, e in users])
    print("Naudotojai: admin/admin123, dispecer/dispecer123, personalas/personalas123, "
          "prekyba/prekyba123, analitikas/analitikas123")
    print(f"Baigta per {(now() - t0).total_seconds():.0f} s")
    await mongo.close()


if __name__ == "__main__":
    asyncio.run(main())
