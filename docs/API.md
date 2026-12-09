# API dokumentacija

Interaktyvi (generuojama automatiškai): **http://localhost:8000/api/docs** (Swagger) ir `/api/redoc`.
OpenAPI schema: `/api/openapi.json`.

Autentifikacija: `POST /api/auth/login` grąžina `token`; toliau jis siunčiamas antraštėje
`Authorization: Bearer <token>`. Klaidos grąžinamos kaip `{"detail": "..."}` su HTTP kodais
400 (bloga užklausa), 401 (neprisijungta), 403 (nėra teisių), 404 (nerasta), 409 (konfliktas / užraktas).
Cache naudojantys taškai grąžina antraštę `X-Cache: HIT|MISS` ir lauką `cached`.

| Metodas | Kelias | Rolė | Aprašymas |
|---|---|---|---|
| POST | `/api/auth/login` | – | Prisijungti (sesija Redis) |
| POST | `/api/auth/logout` | bet kuri | Atsijungti |
| GET | `/api/auth/me` | bet kuri | Dabartinis naudotojas |
| GET/POST | `/api/users` | admin | Naudotojai |
| GET/POST | `/api/airlines` | dispatcher | Aviakompanijos |
| GET/PUT/DELETE | `/api/airlines/{id}` | dispatcher | Aviakompanija su laivynu |
| GET/POST | `/api/aircraft` | dispatcher | Orlaiviai |
| GET | `/api/aircraft/{id}` | bet kuri | Orlaivis + priežiūra + reisai |
| PATCH | `/api/aircraft/{id}/status` | dispatcher | Orlaivio būsena |
| POST | `/api/aircraft/{id}/maintenance` | dispatcher | Suplanuoti priežiūrą |
| GET/POST | `/api/airports` | dispatcher | Kryptys |
| GET/POST | `/api/terminals` | dispatcher | Terminalai su vartais |
| GET/POST | `/api/gates` | dispatcher | Vartai |
| PATCH | `/api/gates/{id}/status` | dispatcher | Atidaryti / uždaryti vartus |
| GET | `/api/gates/{id}/schedule?day=` | bet kuri | Vartų užimtumas |
| GET/POST | `/api/schedules` | dispatcher | Tvarkaraščiai |
| POST | `/api/schedules/{id}/generate` | dispatcher | Generuoti reisus iš tvarkaraščio |
| GET | `/api/flights?day=&direction=&airline=&status=&terminal=&q=` | bet kuri | Reisų paieška |
| POST | `/api/flights` | dispatcher | Pavienis reisas |
| GET | `/api/flights/{id}` | bet kuri | Reiso detalės |
| PATCH | `/api/flights/{id}/status` | dispatcher | Būsenos keitimas (→ ClickHouse, išvalo cache) |
| PUT | `/api/flights/{id}/gate` | dispatcher | Vartų priskyrimas (Redis užraktas, konfliktų tikrinimas) |
| PUT | `/api/flights/{id}/aircraft` | dispatcher | Orlaivio priskyrimas |
| POST | `/api/flights/{id}/crew` | dispatcher | Įgulos narys (sertifikatai, užimtumas) |
| DELETE | `/api/flights/{id}/crew/{employee_id}` | dispatcher | Pašalinti iš įgulos |
| POST | `/api/flights/{id}/scans` | bet kuri | Keleivių skenavimai (→ ClickHouse) |
| GET | `/api/board?direction=&terminal=` | vieša | Švieslentė (Redis cache) |
| GET/POST | `/api/employees?q=&department=&position=` | hr | Darbuotojų paieška / įdarbinimas |
| GET/PUT/DELETE | `/api/employees/{id}` | hr | Darbuotojo kortelė |
| POST/DELETE | `/api/employees/{id}/certifications[/{type}]` | hr | Sertifikatai |
| GET | `/api/employees/expiring-certifications?days=` | bet kuri | Baigiasi sertifikatai (cache) |
| GET/POST | `/api/shifts` | hr | Pamainos |
| GET | `/api/shifts/current` | bet kuri | Dabar dirbantys |
| POST | `/api/shifts/{id}/check-in`, `/check-out` | bet kuri | Atsižymėjimas (→ ClickHouse) |
| GET/POST | `/api/shops`, GET/PUT `/api/shops/{id}` | retail | Parduotuvės |
| POST | `/api/shops/{id}/products`, PUT `/api/products/{id}` | retail | Prekės |
| GET | `/api/products/search?q=` | bet kuri | Prekių paieška |
| POST/GET | `/api/shops/{id}/sales` | retail | Pardavimai (→ ClickHouse) |
| GET | `/api/search?q=` | bet kuri | Bendra paieška |
| GET | `/api/reports/dashboard` | bet kuri | Suvestinė (cache 30 s) |
| GET | `/api/reports/flights?period=day\|week\|month` | analyst | Reisai per laikotarpį |
| GET | `/api/reports/delays?group=airline\|day\|destination\|hour\|direction` | analyst | Vėlavimai |
| GET | `/api/reports/gates` | analyst | Vartų apkrova |
| GET | `/api/reports/passenger-flow?checkpoint=&group=hour\|day\|weekday\|terminal` | analyst | Keleivių srautas |
| GET | `/api/reports/sales?group=shop\|category\|terminal\|day\|hour` | analyst | Pardavimai |
| GET | `/api/reports/top-products?limit=` | analyst | Perkamiausios prekės |
| GET | `/api/reports/staff-hours?group=department\|position\|day` | analyst | Išdirbtos valandos |
| GET | `/api/health` | vieša | DB būsena |

Visos ataskaitos priima `date_from`, `date_to` (YYYY-MM-DD; numatyta – paskutinės 30 d.) ir saugomos Redis cache 5 min.

## Pavyzdys

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"dispecer","password":"dispecer123"}' | jq -r .token)
curl -s "localhost:8000/api/flights?direction=departure" -H "Authorization: Bearer $TOKEN"
curl -s -X PUT localhost:8000/api/flights/<id>/gate -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"gate_id":"<gate_id>"}'
```
