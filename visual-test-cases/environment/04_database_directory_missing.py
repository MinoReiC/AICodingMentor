import sqlite3
from pathlib import Path


database_path = Path(__file__).with_name("missing_db_dir") / "demo.sqlite3"
connection = sqlite3.connect(database_path)
print(connection.execute("SELECT 1").fetchone())