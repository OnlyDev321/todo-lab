import os
from typing import Any, Dict, List, Optional

import aiomysql

_pool: Optional[aiomysql.Pool] = None

COLUMNS = "id, name, completed, category, priority, registered, due_date, due_time"

_NEW_COLUMNS = {
    "category": "VARCHAR(20)",
    "priority": "VARCHAR(10)",
    "registered": "BOOLEAN NOT NULL DEFAULT FALSE",
    "due_date": "VARCHAR(10)",
    "due_time": "VARCHAR(5)",
}


def _row_to_item(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "completed": bool(row["completed"]),
        "category": row["category"],
        "priority": row["priority"],
        "registered": bool(row["registered"]),
        "due_date": row["due_date"],
        "due_time": row["due_time"],
    }


def _read_env_or_file(env_var: str, file_var: str, default: str = "") -> str:
    file_path = os.getenv(file_var)
    if file_path and os.path.exists(file_path):
        with open(file_path, "r", encoding="utf-8") as file:
            return file.read().strip()
    return os.getenv(env_var, default)


def _escape_like(text: str) -> str:
    """Escape MySQL LIKE wildcards while retaining literal search semantics."""
    return text.replace("!", "!!").replace("%", "!%").replace("_", "!_")


async def init() -> None:
    global _pool
    if _pool is not None:
        return

    host = _read_env_or_file("MYSQL_HOST", "MYSQL_HOST_FILE", "localhost")
    user = _read_env_or_file("MYSQL_USER", "MYSQL_USER_FILE", "root")
    password = _read_env_or_file("MYSQL_PASSWORD", "MYSQL_PASSWORD_FILE")
    database = _read_env_or_file("MYSQL_DB", "MYSQL_DB_FILE", "todos")
    raw_port = _read_env_or_file("MYSQL_PORT", "MYSQL_PORT_FILE", "3306")
    port = int(raw_port.rsplit(":", maxsplit=1)[-1])

    if os.getenv("NODE_ENV") != "test" and os.getenv("ENV") != "test":
        print(f"Using MySQL database at {host}:{port}/{database}")

    _pool = await aiomysql.create_pool(
        host=host,
        port=port,
        user=user,
        password=password,
        db=database,
        charset="utf8mb4",
        autocommit=False,
        minsize=1,
        maxsize=10,
        connect_timeout=10,
    )
    try:
        async with _pool.acquire() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute("SHOW TABLES LIKE 'todo_items'")
                if await cursor.fetchone() is None:
                    await cursor.execute(
                        "CREATE TABLE todo_items ("
                        "id VARCHAR(36) PRIMARY KEY, name VARCHAR(255), completed BOOLEAN, "
                        "category VARCHAR(20), priority VARCHAR(10), "
                        "registered BOOLEAN NOT NULL DEFAULT FALSE, "
                        "due_date VARCHAR(10), due_time VARCHAR(5)) "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                    )
                await cursor.execute("SHOW COLUMNS FROM todo_items")
                existing = {row["Field"] for row in await cursor.fetchall()}
                for column, column_type in _NEW_COLUMNS.items():
                    if column not in existing:
                        await cursor.execute(
                            f"ALTER TABLE todo_items ADD COLUMN {column} {column_type}"
                        )
            await connection.commit()
    except Exception:
        _pool.close()
        await _pool.wait_closed()
        _pool = None
        raise


async def teardown() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        await _pool.wait_closed()
        _pool = None


async def _get_pool() -> aiomysql.Pool:
    if _pool is None:
        await init()
    assert _pool is not None
    return _pool


async def get_items(
    search: Optional[str] = None,
    category: Optional[str] = None,
    registered: Optional[bool] = None,
) -> List[Dict[str, Any]]:
    pool = await _get_pool()
    conditions: List[str] = []
    params: List[Any] = []
    if search and search.strip():
        conditions.append("LOWER(name) LIKE LOWER(%s) ESCAPE '!'")
        params.append(f"%{_escape_like(search.strip())}%")
    if category:
        conditions.append("category = %s")
        params.append(category)
    if registered is not None:
        conditions.append("COALESCE(registered, 0) = %s")
        params.append(1 if registered else 0)

    query = f"SELECT {COLUMNS} FROM todo_items"
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY name"
    async with pool.acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(query, params)
            return [_row_to_item(row) for row in await cursor.fetchall()]


async def get_category_counts(registered: Optional[bool] = None) -> List[Dict[str, Any]]:
    pool = await _get_pool()
    query = "SELECT category, COUNT(*) AS count FROM todo_items WHERE category IS NOT NULL"
    params: List[Any] = []
    if registered is not None:
        query += " AND COALESCE(registered, 0) = %s"
        params.append(1 if registered else 0)
    query += " GROUP BY category ORDER BY category"
    async with pool.acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(query, params)
            return [{"category": row["category"], "count": row["count"]} for row in await cursor.fetchall()]


async def get_schedule(day: str) -> List[Dict[str, Any]]:
    pool = await _get_pool()
    query = (
        f"SELECT {COLUMNS} FROM todo_items "
        "WHERE due_date IS NOT NULL AND (due_date = %s "
        "OR (due_date < %s AND COALESCE(completed, 0) = 0)) "
        "ORDER BY due_date, COALESCE(due_time, '99:99'), name"
    )
    async with pool.acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(query, (day, day))
            return [_row_to_item(row) for row in await cursor.fetchall()]


async def get_schedule_range(start: str, end: str) -> List[Dict[str, Any]]:
    pool = await _get_pool()
    query = (
        f"SELECT {COLUMNS} FROM todo_items "
        "WHERE due_date IS NOT NULL AND due_date >= %s AND due_date <= %s "
        "ORDER BY due_date, COALESCE(due_time, '99:99'), name"
    )
    async with pool.acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(query, (start, end))
            return [_row_to_item(row) for row in await cursor.fetchall()]


async def get_item(item_id: str) -> Optional[Dict[str, Any]]:
    pool = await _get_pool()
    async with pool.acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                f"SELECT {COLUMNS} FROM todo_items WHERE id = %s", (item_id,)
            )
            row = await cursor.fetchone()
            return _row_to_item(row) if row else None


async def store_item(item: Dict[str, Any]) -> None:
    pool = await _get_pool()
    query = (
        "INSERT INTO todo_items "
        "(id, name, completed, category, priority, registered, due_date, due_time) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
    )
    params = (
        item["id"],
        item["name"],
        bool(item.get("completed", False)),
        item.get("category"),
        item.get("priority"),
        bool(item.get("registered", False)),
        item.get("due_date"),
        item.get("due_time"),
    )
    async with pool.acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(query, params)
        await connection.commit()


async def update_item(item_id: str, item: Dict[str, Any]) -> None:
    pool = await _get_pool()
    query = (
        "UPDATE todo_items SET name = %s, completed = %s, category = %s, priority = %s, "
        "registered = %s, due_date = %s, due_time = %s WHERE id = %s"
    )
    params = (
        item["name"],
        bool(item.get("completed", False)),
        item.get("category"),
        item.get("priority"),
        bool(item.get("registered", False)),
        item.get("due_date"),
        item.get("due_time"),
        item_id,
    )
    async with pool.acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(query, params)
        await connection.commit()


async def remove_item(item_id: str) -> None:
    pool = await _get_pool()
    async with pool.acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("DELETE FROM todo_items WHERE id = %s", (item_id,))
        await connection.commit()


async def remove_items(item_ids: List[str]) -> int:
    if not item_ids:
        return 0
    pool = await _get_pool()
    placeholders = ",".join(["%s"] * len(item_ids))
    async with pool.acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                f"DELETE FROM todo_items WHERE id IN ({placeholders})", item_ids
            )
            deleted = cursor.rowcount
        await connection.commit()
    return deleted
