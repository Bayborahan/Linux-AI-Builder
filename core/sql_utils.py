import os
import sqlite3


SQLITE_EXTENSIONS = (".db", ".sqlite", ".sqlite3")


def is_sqlite_file(path):
    if not path:
        return False
    return str(path).strip().lower().endswith(SQLITE_EXTENSIONS)


def _format_rows_table(columns, rows, max_col_width=48):
    if not columns:
        return "(no columns)"
    col_strs = [str(c) for c in columns]
    str_rows = []
    for row in rows:
        vals = []
        for v in row:
            s = "NULL" if v is None else str(v).replace("\n", " ")
            if len(s) > max_col_width:
                s = s[:max_col_width - 3] + "..."
            vals.append(s)
        str_rows.append(vals)

    widths = [len(c) for c in col_strs]
    for r in str_rows:
        for i, val in enumerate(r):
            if i < len(widths):
                widths[i] = max(widths[i], len(val))

    header = " | ".join(col_strs[i].ljust(widths[i]) for i in range(len(col_strs)))
    sep = "-+-".join("-" * widths[i] for i in range(len(col_strs)))
    body = [" | ".join(r[i].ljust(widths[i]) for i in range(len(col_strs))) for r in str_rows]
    return "\n".join([header, sep] + body)


def inspect_sqlite_database(db_path, sample_rows=5):
    """Yerleşik SQLite3 motoru ile bir veritabanının tablolarını, şemasını ve örnek kayıtlarını inceler."""
    if not db_path or not os.path.isfile(db_path):
        raise FileNotFoundError(f"Database file not found: {db_path}")

    size_bytes = os.path.getsize(db_path)
    tables = []
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT name, type, sql FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY type, name")
        objs = cur.fetchall()
        for name, obj_type, create_sql in objs:
            safe_id = '"' + str(name).replace('"', '""') + '"'
            cur.execute(f"PRAGMA table_info({safe_id})")
            cols_info = cur.fetchall()
            columns = [{"name": c[1], "type": c[2], "pk": bool(c[5])} for c in cols_info]
            try:
                cur.execute(f"SELECT COUNT(*) FROM {safe_id}")
                row_count = cur.fetchone()[0]
            except Exception:
                row_count = 0
            sample = []
            col_names = [c["name"] for c in columns]
            if sample_rows > 0:
                try:
                    cur.execute(f"SELECT * FROM {safe_id} LIMIT {int(sample_rows)}")
                    sample = cur.fetchall()
                except Exception:
                    sample = []
            tables.append({
                "name": name,
                "type": obj_type,
                "columns": columns,
                "row_count": row_count,
                "create_sql": create_sql or "",
                "sample_table": _format_rows_table(col_names, sample) if sample else "(empty)",
            })
    finally:
        conn.close()

    return {
        "path": os.path.abspath(db_path),
        "name": os.path.basename(db_path),
        "size_bytes": size_bytes,
        "sqlite_version": sqlite3.sqlite_version,
        "tables": tables,
    }


def execute_sql_query(db_path, sql_query, max_rows=100):
    """Yerleşik SQLite3 motorunda tek veya çoklu SQL sorgusu çalıştırır ve tablo formatında sonuç döner."""
    query = str(sql_query or "").strip()
    if not query:
        raise ValueError("SQL query cannot be empty.")

    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        # Tek bir SELECT / PRAGMA / WITH / EXPLAIN sorgusuysa sonuç satırlarını tablo olarak döndür
        head = query.lstrip("(-/ \t\r\n").split(None, 1)[0].upper() if query.strip() else ""
        is_multi = ";" in query.rstrip("; \t\r\n")

        if is_multi and head not in ("SELECT", "PRAGMA", "WITH", "EXPLAIN"):
            cur.executescript(query)
            conn.commit()
            return {
                "kind": "script",
                "rowcount": cur.rowcount,
                "columns": [],
                "rows": [],
                "formatted": "SQL script executed and committed successfully.",
            }

        cur.execute(query)
        if cur.description is not None:
            columns = [d[0] for d in cur.description]
            rows = cur.fetchmany(max_rows + 1)
            truncated = len(rows) > max_rows
            if truncated:
                rows = rows[:max_rows]
            table_txt = _format_rows_table(columns, rows)
            if truncated:
                table_txt += f"\n... (showing first {max_rows} rows)"
            return {
                "kind": "select",
                "rowcount": len(rows),
                "columns": columns,
                "rows": rows,
                "formatted": table_txt,
            }

        conn.commit()
        return {
            "kind": "write",
            "rowcount": cur.rowcount,
            "columns": [],
            "rows": [],
            "formatted": f"Statement executed successfully (affected rows: {cur.rowcount}).",
        }
    finally:
        conn.close()
