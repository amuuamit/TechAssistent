"""Generate database/schema.sql (MySQL DDL) from the ORM models."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateIndex, CreateTable

from database.models import Base

out = ["-- TechSolve AI schema (MySQL 8+). Generated from database/models.py", ""]
d = mysql.dialect()
for table in Base.metadata.sorted_tables:
    out.append(str(CreateTable(table).compile(dialect=d)).strip() + " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;")
    for idx in sorted(table.indexes, key=lambda i: i.name):
        out.append(str(CreateIndex(idx).compile(dialect=d)).strip() + ";")
    out.append("")
Path(__file__).resolve().parent.parent.joinpath("database", "schema.sql").write_text("\n".join(out), encoding="utf-8")
print("wrote database/schema.sql")
