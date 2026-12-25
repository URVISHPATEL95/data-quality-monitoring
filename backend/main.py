from fastapi import FastAPI, UploadFile, File, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
import pandas as pd
import os
import shutil
import json
import secrets

from auth_routes import router as auth_router
from auth import get_current_user, require_roles
from quality_engine import run_quality_checks
from database import get_connection

app = FastAPI(title="Data Quality Monitoring System")
app.include_router(auth_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173", "http://127.0.0.1:5173",
        "http://localhost:3000", "http://127.0.0.1:3000",
    ],
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)

UPLOAD_FOLDER = "uploads"
OUTPUT_FOLDER = "outputs"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)
DATA_TABLES = ("cleaned_data", "error_log", "cleaning_log", "quality_reports")


def make_json_safe(data):
    if isinstance(data, dict):
        return {key: make_json_safe(value) for key, value in data.items()}
    if isinstance(data, list):
        return [make_json_safe(value) for value in data]
    if isinstance(data, pd.Timestamp):
        return data.isoformat()
    try:
        if pd.isna(data):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(data, "item"):
        try:
            return data.item()
        except (ValueError, TypeError):
            pass
    if hasattr(data, "isoformat"):
        try:
            return data.isoformat()
        except Exception:
            pass
    return data


def load_table(path):
    """Read CSV/Excel as text so phone numbers and IDs are not altered."""
    if path.lower().endswith(".xlsx"):
        return pd.read_excel(path, dtype=str)
    with open(path, encoding="utf-8-sig") as handle:
        header = handle.readline()
    separator = "\t" if header.count("\t") > header.count(",") else ","
    return pd.read_csv(path, sep=separator, dtype=str, encoding="utf-8-sig")


def is_admin(user):
    return user.get("role") == "admin"


def can_view_shared_data(user):
    # Admins and viewers can read shared reports. Analysts see only their own data.
    return user.get("role") in ("admin", "viewer")


def get_latest_report_context(cursor, user):
    """Return (source_file, owner_user_id, report_data) for the visible latest report.

    The owner id is carried into all related-table queries so two users uploading
    files with the same filename can never have their rows mixed together.
    """
    if can_view_shared_data(user):
        cursor.execute("""
            SELECT source_file, user_id, report_data
            FROM quality_reports
            WHERE user_id IS NOT NULL
            ORDER BY created_at DESC, id DESC
            LIMIT 1
        """)
    else:
        cursor.execute("""
            SELECT source_file, user_id, report_data
            FROM quality_reports
            WHERE user_id = %s
            ORDER BY created_at DESC, id DESC
            LIMIT 1
        """, (user["id"],))
    row = cursor.fetchone()
    return row if row else (None, None, None)

def save_to_postgresql(filename, clean_data, error_data, cleaning_log, report, user_id):
    connection = get_connection()
    cursor = connection.cursor()
    try:
        for table in DATA_TABLES:
            cursor.execute(
                f"DELETE FROM {table} WHERE source_file = %s AND user_id = %s",
                (filename, user_id),
            )
        for row in clean_data.to_dict(orient="records"):
            cursor.execute(
                "INSERT INTO cleaned_data (user_id, source_file, row_data) VALUES (%s, %s, %s)",
                (user_id, filename, json.dumps(make_json_safe(row))),
            )
        for row in error_data.to_dict(orient="records"):
            cursor.execute(
                "INSERT INTO error_log (user_id, source_file, row_data) VALUES (%s, %s, %s)",
                (user_id, filename, json.dumps(make_json_safe(row))),
            )
        for row in cleaning_log.to_dict(orient="records"):
            cursor.execute(
                "INSERT INTO cleaning_log (user_id, source_file, row_data) VALUES (%s, %s, %s)",
                (user_id, filename, json.dumps(make_json_safe(row))),
            )
        cursor.execute(
            "INSERT INTO quality_reports (user_id, source_file, report_data) VALUES (%s, %s, %s)",
            (user_id, filename, json.dumps(make_json_safe(report))),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@app.get("/")
def home():
    return {"message": "Data Quality Monitoring API is running"}


@app.post("/upload")
async def upload_file(
    file: UploadFile = File(...),
    current_user=Depends(require_roles("admin", "analyst")),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename was provided.")
    safe_filename = os.path.basename(file.filename)
    extension = os.path.splitext(safe_filename)[1].lower()
    if extension not in (".csv", ".xlsx"):
        raise HTTPException(status_code=400, detail="Only CSV and Excel files are allowed")

    user_id = current_user["id"]
    user_upload_dir = os.path.join(UPLOAD_FOLDER, str(user_id))
    user_output_dir = os.path.join(OUTPUT_FOLDER, str(user_id))
    os.makedirs(user_upload_dir, exist_ok=True)
    os.makedirs(user_output_dir, exist_ok=True)
    file_path = os.path.join(user_upload_dir, safe_filename)

    try:
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        df = load_table(file_path)
        report, clean_data, error_data, warning_data, cleaning_log = run_quality_checks(df)

        clean_file = os.path.join(user_output_dir, "cleaned_data.csv")
        error_file = os.path.join(user_output_dir, "error_log.csv")
        cleaning_file = os.path.join(user_output_dir, "cleaning_log.csv")
        report_file = os.path.join(user_output_dir, "quality_report.json")
        clean_data.to_csv(clean_file, index=False)
        error_data.to_csv(error_file, index=False)
        cleaning_log.to_csv(cleaning_file, index=False)
        with open(report_file, "w", encoding="utf-8") as output:
            json.dump(jsonable_encoder(make_json_safe(report)), output, indent=2)

        save_to_postgresql(safe_filename, clean_data, error_data, cleaning_log, report, user_id)
        return {
            "message": "File processed successfully",
            "filename": safe_filename,
            "database": "PostgreSQL",
            "quality_report": report,
            "output_files": {
                "cleaned_data": clean_file, "error_log": error_file,
                "cleaning_log": cleaning_file, "quality_report": report_file,
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not process file: {str(e)}")
    finally:
        await file.close()


@app.get("/errors")
def get_errors(current_user=Depends(get_current_user)):
    connection = cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        latest, owner_id, _ = get_latest_report_context(cursor, current_user)
        if not latest or owner_id is None:
            return {"total_errors": 0, "errors": []}
        cursor.execute(
            "SELECT row_data FROM error_log WHERE source_file = %s AND user_id = %s ORDER BY id",
            (latest, owner_id),
        )
        rows = [r[0] for r in cursor.fetchall()]
        return {"total_errors": len(rows), "errors": rows}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not read error log: {str(e)}")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get("/report")
def get_report(current_user=Depends(get_current_user)):
    connection = cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        _, _, report = get_latest_report_context(cursor, current_user)
        return report if report else {"message": "No report available yet", "quality_report": None}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not read quality report: {str(e)}")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

@app.get("/internal/report")
def get_internal_report(x_api_key: str = Header(default="")):
    """Airflow ke liye internal endpoint - authentication nahi maangta"""
    expected = os.getenv("INTERNAL_API_KEY")
    if not expected or not secrets.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid API key")
    connection = cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        # Admin jaisa latest report le lo
        _, _, report = get_latest_report_context(cursor, {"role": "admin", "id": 0})
        return report if report else {"message": "No report available yet", "quality_report": None}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not read quality report: {str(e)}")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

@app.get("/cleaned-data")
def get_cleaned_data(current_user=Depends(get_current_user)):
    connection = cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        latest, owner_id, _ = get_latest_report_context(cursor, current_user)
        if not latest or owner_id is None:
            return {"total_rows": 0, "columns": [], "data": []}
        cursor.execute(
            "SELECT row_data FROM cleaned_data WHERE source_file = %s AND user_id = %s ORDER BY id",
            (latest, owner_id),
        )
        data = [r[0] for r in cursor.fetchall()]
        return {"total_rows": len(data), "columns": list(data[0].keys()) if data else [], "data": data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not read cleaned data: {str(e)}")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get("/cleaning-log")
def get_cleaning_log(current_user=Depends(get_current_user)):
    connection = cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        latest, owner_id, _ = get_latest_report_context(cursor, current_user)
        if not latest or owner_id is None:
            return {"total_corrections": 0, "cleaning_log": []}
        cursor.execute(
            "SELECT row_data FROM cleaning_log WHERE source_file = %s AND user_id = %s ORDER BY id",
            (latest, owner_id),
        )
        entries = [r[0] for r in cursor.fetchall()]
        return {"total_corrections": len(entries), "cleaning_log": entries}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not read cleaning log: {str(e)}")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get("/database-status")
def database_status(current_user=Depends(get_current_user)):
    connection = cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        counts = {}
        for table in DATA_TABLES:
            if can_view_shared_data(current_user):
                cursor.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id IS NOT NULL")
            else:
                cursor.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id = %s", (current_user["id"],))
            counts[table] = cursor.fetchone()[0]
        return {"database": "dataguard_db", "status": "connected", "tables": counts}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database connection failed: {str(e)}")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


@app.get("/uploads")
def get_uploads(current_user=Depends(get_current_user)):
    connection = cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        if can_view_shared_data(current_user):
            cursor.execute("""
                SELECT source_file, report_data, created_at FROM quality_reports
                WHERE user_id IS NOT NULL ORDER BY created_at DESC, id DESC
            """)
        else:
            cursor.execute("""
                SELECT source_file, report_data, created_at FROM quality_reports
                WHERE user_id = %s ORDER BY created_at DESC, id DESC
            """, (current_user["id"],))
        rows = cursor.fetchall()
        uploads = [
            {
                "filename": filename,
                "uploaded_at": created_at.isoformat() if created_at else None,
                "report": report,
            }
            for filename, report, created_at in rows
        ]
        return {"total_uploads": len(uploads), "uploads": uploads}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not read upload history: {str(e)}")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()
