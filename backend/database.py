import os
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import Json


load_dotenv(Path(__file__).resolve().parent.parent / ".env")

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": int(os.getenv("DB_PORT", "5432")),
    "database": os.getenv("DB_NAME", "dataguard_db"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD"),
}


def get_connection():
    return psycopg2.connect(**DB_CONFIG)


def create_tables():
    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            name VARCHAR(100) NOT NULL,
            email VARCHAR(255) UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role VARCHAR(20) NOT NULL DEFAULT 'analyst'
                CHECK (role IN ('admin', 'analyst', 'viewer')),
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    # 1. Cleaned Data
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cleaned_data (
            id SERIAL PRIMARY KEY,
            source_file VARCHAR(255),
            row_data JSONB NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    # 2. Error Log
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS error_log (
            id SERIAL PRIMARY KEY,
            source_file VARCHAR(255),
            row_data JSONB NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    # 3. Cleaning Activity
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cleaning_log (
            id SERIAL PRIMARY KEY,
            source_file VARCHAR(255),
            row_data JSONB NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    # 4. Quality Reports
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS quality_reports (
            id SERIAL PRIMARY KEY,
            source_file VARCHAR(255),
            report_data JSONB NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    for table in ("cleaned_data", "error_log", "cleaning_log", "quality_reports"):
        cursor.execute(
            f"ALTER TABLE {table} "
            "ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)"
        )

    connection.commit()
    cursor.close()
    connection.close()


if __name__ == "__main__":
    try:
        connection = get_connection()
        print("PostgreSQL connection successful!")
        connection.close()

        create_tables()
        print("Database tables created successfully!")

    except Exception as e:
        print("Database setup failed:")
        print(e)