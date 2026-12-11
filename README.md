# Oro uosto vidinė sistema

Vidinė oro uosto valdymo sistema: reisų tvarkaraščiai ir konkretūs reisai, vartai, orlaiviai ir jų techninė
priežiūra, darbuotojai, sertifikatai ir pamainos, įgulų priskyrimas, oro uosto parduotuvės ir pardavimai,
viešoji švieslentė ir analitinės ataskaitos.

## Architektūra

```
 Naršyklė ──HTTP──▶ web (nginx :8080) ──/api/*──▶ api (FastAPI, Python :8000)
                     statinis HTML/JS                 │
                                                      ├──▶ MongoDB      – operacinė DB (esybės, ryšiai)
                                                      ├──▶ Redis        – sesijos, cache, paskirstyti užraktai, statistika
                                                      └──▶ ClickHouse   – analitiniai įvykiai ir ataskaitos
```

| Komponentas | Paskirtis |
|---|---|
| **MongoDB** | Pagrindinė duomenų bazė: aviakompanijos, orlaiviai, priežiūra, oro uostai, terminalai, vartai, tvarkaraščiai, reisai, darbuotojai, pamainos, parduotuvės, prekės, pardavimai, naudotojai |
| **Redis** | Prisijungimo sesijos (`session:<token>`, TTL 8 val.), švieslentės cache (`board:*`, 60 s), ataskaitų cache (`report:*`, 5 min.), suvestinės cache, užraktai (`lock:gate:*`, `lock:aircraft:*`, `lock:employee:*`), cache statistika |
| **ClickHouse** | Įvykių kaupimas: `flight_events`, `passenger_events`, `sales`, `staff_events` ir ataskaitos iš jų |
| **FastAPI** | REST API, automatinė OpenAPI/Swagger dokumentacija |
| **nginx** | Klientinės dalies tiekimas ir `/api` peradresavimas į backend |

## Paleidimas

Reikia tik Docker.

```bash
docker compose up -d --build
docker compose exec api python -m app.seed     # testiniai duomenys (~1–2 min.)
```

- Klientinė dalis: http://localhost:8080
- API dokumentacija (Swagger): http://localhost:8000/api/docs (arba http://localhost:8080/api/docs)
- Būsena: http://localhost:8000/api/health

Demo naudotojai: `admin/admin123`, `dispecer/dispecer123`, `personalas/personalas123`,
`prekyba/prekyba123`, `analitikas/analitikas123`.

## Funkciniai reikalavimai

- **FR1.** Darbuotojai prisijungia prie sistemos; rolės: administratorius, dispečeris, personalas, prekyba, analitikas. Sesijos laikomos Redis.
- **FR2.** Aviakompanijų, orlaivių (su techninės priežiūros planu), krypčių, terminalų ir vartų valdymas.
- **FR3.** Pasikartojantys reisų tvarkaraščiai ir konkrečių reisų generavimas iš jų; reisų būsenų gyvavimo ciklas su istorija.
- **FR4.** Vartų priskyrimas reisui: tikrinamas užimtumo persidengimas, o lygiagrečius priskyrimus saugo Redis užraktas.
- **FR5.** Orlaivio priskyrimas reisui: tikrinama aviakompanija, būsena, techninė priežiūra ir kiti reisai.
- **FR6.** Darbuotojai, sertifikatai su galiojimo datomis, pamainos (persidengimas, 11 val. poilsis), atsižymėjimas.
- **FR7.** Įgulos priskyrimas reisui: reikia galiojančio sertifikato rolei, darbuotojas negali dirbti dviejuose reisuose vienu metu.
- **FR8.** Parduotuvės, prekės ir pardavimai su atominiu likučių mažinimu.
- **FR9.** Vieša švieslentė (cache Redis, išvaloma pasikeitus reisui).
- **FR10.** Paieška: prekės (MongoDB tekstinis indeksas); reisai, darbuotojai ir parduotuvės (MongoDB regex paieška).
- **FR11.** Analitika (ClickHouse): reisai per laikotarpį, vėlavimai pagal aviakompaniją / kryptį / valandą, vartų apkrova, keleivių srautas ir laukimo laikas per saugumo patikrą, pardavimai ir perkamiausios prekės, darbuotojų išdirbtos valandos.

## Testavimas

Kai sistema veikia, visus funkcinius reikalavimus (FR1–FR11, 70 patikrinimų) per API patikrina:

```bash
python scripts/test_fr.py
```

Testas sukuria bandomųjų duomenų (aviakompanija ZZ, terminalas TZ, darbuotojas „Testas Testauskas“);
jie išsivalo sugeneravus duomenis iš naujo (`docker compose exec api python -m app.seed`).

API aprašas: [docs/API.md](docs/API.md), duomenų modelis: [docs/DATA_MODEL.md](docs/DATA_MODEL.md).
