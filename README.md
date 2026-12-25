# Data Quality Monitoring System

Upload a CSV or Excel file to validate and clean it, then review the quality report, errors and cleaning log.

**Stack:** React (Vite), FastAPI, pandas, PostgreSQL, Apache Airflow

## Screenshots
![Dashboard](screenshots/dashboard.png)

## Features
- Detects duplicates, missing values and invalid dates, quantities, prices, discounts, emails and phones
- Infers missing category, region and price from other rows
- JWT login with admin, analyst and viewer roles
- Hourly report check with Airflow

Cleaning rules are rule-based and mainly designed for sales data.

## Architecture
```mermaid
flowchart LR
  UI[React] --> API[FastAPI]
  API --> Engine[pandas quality engine]
  API --> DB[(PostgreSQL)]
  Airflow --> API
```

## Setup
1. Create a PostgreSQL database named `dataguard_db`.
2. Copy `.env.example` to `.env` and fill in the empty values with your own.
3. Backend:
```
cd backend
pip install -r requirements.txt
python database.py
uvicorn main:app --reload
```
4. Frontend:
```
cd Frontend
npm install
npm run dev
```
5. Airflow (optional, needs Docker Desktop):
```
cd Airflow
docker compose --env-file ../.env up airflow-init
docker compose --env-file ../.env up
```

New accounts are analysts. To make an admin:
`UPDATE users SET role = 'admin' WHERE email = 'you@example.com';`

Try `sample_data/sales_sample.csv`, or run `python test_quality.py` inside `backend`.
