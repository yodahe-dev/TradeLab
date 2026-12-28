import os
import sys
from pathlib import Path
import psycopg
from dotenv import load_dotenv

load_dotenv()

db_url = os.getenv("DIRECT_URL") or os.getenv("DATABASE_URL")
if not db_url:
    raise RuntimeError("Missing DIRECT_URL / DATABASE_URL in .env")

clean_url = db_url.replace("?pgbouncer=true", "").replace("&pgbouncer=true", "")
migration_file = sys.argv[1] if len(sys.argv) > 1 else "002_signal_journal_updates.sql"
sql_path = Path(__file__).resolve().parent.parent / "supabase" / "migrations" / migration_file
if not sql_path.exists():
    raise FileNotFoundError(f"Migration file not found: {sql_path}")

sql = sql_path.read_text(encoding="utf-8")

with psycopg.connect(clean_url, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute(sql)

print(f"Schema applied: {migration_file}")