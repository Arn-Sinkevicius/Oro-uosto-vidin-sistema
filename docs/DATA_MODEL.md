# Duomenų modelis

## MongoDB (operacinė DB)

| Kolekcija | Pagrindiniai laukai | Ryšiai / įdėti dokumentai |
|---|---|---|
| `users` | username (unikalus), password_hash, role, full_name | → `employees` (employee_id) |
| `airlines` | code (unikalus IATA), name, country | 1:N `aircraft`, `schedules`, `flights` |
| `aircraft` | registration (unikalus), model, capacity, status | → `airlines` |
| `maintenance` | type, start, end, notes | → `aircraft` |
| `airports` | iata (unikalus), name, city, country | kryptys reisams |
| `terminals` | code, name | 1:N `gates`, `shops` |
| `gates` | code, terminal_code, type (contact/remote), status | → `terminals` |
| `schedules` | flight_number, direction, other_airport, time, days_of_week, valid_from/to | → `airlines`; 1:N `flights` |
| `flights` | flight_number + scheduled_time (unikalus), direction, status, estimated/actual_time, delay_min, passengers_expected | → `schedules`, `airlines`, `aircraft`, `gates`; **įdėta:** `crew[]` (→ `employees`), `status_history[]` |
| `employees` | first/last_name, birth_date, email (unikalus), department, position, status | **įdėta:** `employer{type,id,name}` (→ airline / shop), `certifications[]` |
| `shifts` | start, end, location, status, check_in/out, hours | → `employees` |
| `shops` | name, category, terminal_code, location | → `terminals`; 1:N `products`, `sales` |
| `products` | sku (unikalus parduotuvėje), name, price, stock | → `shops` |
| `sales` | ts, total, payment_method, cashier | → `shops`; **įdėta:** `items[]` (→ `products`) |

Projektavimo sprendimai:
- **Denormalizacija**: reise saugomi `airline_code`, `gate_code`, `terminal_code`, `aircraft_registration`, todėl švieslentei ir sąrašams nereikia papildomų užklausų (join).
- **Įdėti masyvai**: įgula, būsenų istorija, sertifikatai ir pardavimo eilutės visada skaitomos kartu su tėviniu dokumentu.
- **Nuorodos (ObjectId)**: naudojamos ten, kur esybė gyvena savarankiškai (orlaivis, darbuotojas, vartai).
- Indeksai: `flights(gate_id, scheduled_time)`, `flights(crew.employee_id, scheduled_time)`, `employees(certifications.expires_at)`, tekstinis `products(name, sku)` ir kt.

## Redis

| Raktas | Tipas | TTL | Paskirtis |
|---|---|---|---|
| `session:<token>` | hash | 8 val. (slankusis) | prisijungęs naudotojas |
| `board:<direction>[:terminal=..]` | string (JSON) | 60 s | švieslentė; išvaloma keičiant reisą |
| `report:<name>:<params>` | string (JSON) | 5 min. | ClickHouse ataskaitų rezultatai |
| `dashboard` | string (JSON) | 30 s | suvestinė |
| `certs:expiring:days=N` | string (JSON) | 5 min. | sertifikatai, kurių galiojimas baigiasi |
| `lock:gate:<id>`, `lock:aircraft:<id>`, `lock:employee:<id>` | string | 10 s | paskirstyti užraktai (SET NX PX + Lua atrakinimas) |
| `stats:cache:hit` / `stats:cache:miss` | counter | – | cache efektyvumas |

## ClickHouse (analitika)

Visos lentelės: `ENGINE = MergeTree`, `PARTITION BY toYYYYMM(ts)`.

| Lentelė | Stulpeliai | Įvykių šaltinis |
|---|---|---|
| `flight_events` | ts, flight_id, flight_number, airline_code, direction, event, status, terminal, gate, other_airport, scheduled_time, delay_min, passengers | reiso sukūrimas, būsenos keitimas, vartų priskyrimas, įvykdymas, atšaukimas |
| `passenger_events` | ts, flight_id, flight_number, airline_code, checkpoint, terminal, gate, wait_sec | įlaipinimo kortelių skenavimas saugumo patikroje / prie vartų |
| `sales` | ts, sale_id, shop_id, shop_name, category, terminal, product_id, product_name, quantity, unit_price, amount | kiekviena pardavimo eilutė |
| `staff_events` | ts, employee_id, employee_name, department, position, event, shift_id, hours | prisijungimas, atvykimas į pamainą, išėjimas iš pamainos |
