import os

import pytest
import pytest_asyncio

from src.persistence import mysql as db


@pytest_asyncio.fixture
async def mysql_db(monkeypatch):
    settings = {
        "MYSQL_HOST": "MYSQL_TEST_HOST",
        "MYSQL_USER": "MYSQL_TEST_USER",
        "MYSQL_PASSWORD": "MYSQL_TEST_PASSWORD",
        "MYSQL_DB": "MYSQL_TEST_DB",
        "MYSQL_PORT": "MYSQL_TEST_PORT",
    }
    for target, source in settings.items():
        value = os.getenv(source)
        if value is None:
            pytest.skip("MySQL integration service is not configured")
        monkeypatch.setenv(target, value)

    await db.init()
    assert db._pool is not None
    async with db._pool.acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("TRUNCATE TABLE todo_items")
        await connection.commit()

    yield db
    await db.teardown()


@pytest.mark.asyncio
async def test_mysql_search_matches_partial_names_case_insensitively(mysql_db):
    await mysql_db.store_item({"id": "search-1", "name": "Buy Oat Milk"})
    await mysql_db.store_item({"id": "search-2", "name": "Milkshake"})
    await mysql_db.store_item({"id": "search-3", "name": "Write report"})

    matches = await mysql_db.get_items("MILK")

    assert {item["id"] for item in matches} == {"search-1", "search-2"}
    assert await mysql_db.get_items("missing") == []
    assert len(await mysql_db.get_items("  ")) == 3


@pytest.mark.asyncio
async def test_mysql_search_treats_like_wildcards_literally(mysql_db):
    await mysql_db.store_item({"id": "like-1", "name": "100% done"})
    await mysql_db.store_item({"id": "like-2", "name": "under_score"})
    await mysql_db.store_item({"id": "like-3", "name": "ordinary"})

    assert [item["id"] for item in await mysql_db.get_items("%")] == ["like-1"]
    assert [item["id"] for item in await mysql_db.get_items("_")] == ["like-2"]


@pytest.mark.asyncio
async def test_mysql_filters_items_and_reads_schedules(mysql_db):
    await mysql_db.store_item(
        {
            "id": "schedule-1",
            "name": "Morning plan",
            "category": "work",
            "registered": True,
            "due_date": "2026-12-05",
            "due_time": "09:00",
        }
    )
    await mysql_db.store_item(
        {
            "id": "schedule-2",
            "name": "Evening plan",
            "category": "study",
            "registered": True,
            "due_date": "2026-12-05",
        }
    )
    await mysql_db.store_item(
        {"id": "schedule-3", "name": "Unregistered", "category": "work"}
    )

    assert await mysql_db.get_items(category="work", registered=True) == [
        {
            "id": "schedule-1",
            "name": "Morning plan",
            "completed": False,
            "category": "work",
            "priority": None,
            "registered": True,
            "due_date": "2026-12-05",
            "due_time": "09:00",
        }
    ]
    assert await mysql_db.get_category_counts(registered=True) == [
        {"category": "study", "count": 1},
        {"category": "work", "count": 1},
    ]
    assert [item["id"] for item in await mysql_db.get_schedule("2026-12-05")] == [
        "schedule-1",
        "schedule-2",
    ]
    assert [item["id"] for item in await mysql_db.get_schedule_range("2026-12-05", "2026-12-05")] == [
        "schedule-1",
        "schedule-2",
    ]


@pytest.mark.asyncio
async def test_mysql_updates_and_removes_items(mysql_db):
    item = {"id": "crud-1", "name": "Initial"}
    await mysql_db.store_item(item)

    await mysql_db.update_item(
        item["id"],
        {
            "name": "Updated",
            "completed": True,
            "category": "work",
            "priority": "high",
            "registered": True,
            "due_date": "2026-12-05",
            "due_time": "10:00",
        },
    )
    updated = await mysql_db.get_item(item["id"])
    assert updated["name"] == "Updated"
    assert updated["completed"] is True
    assert updated["registered"] is True

    await mysql_db.store_item({"id": "crud-2", "name": "Delete me"})
    assert await mysql_db.remove_items(["crud-1", "crud-2", "missing"]) == 2
    assert await mysql_db.remove_items([]) == 0
    assert await mysql_db.get_item("crud-1") is None
    assert await mysql_db.get_items() == []


@pytest.mark.asyncio
async def test_mysql_migrates_legacy_item_table(mysql_db):
    assert db._pool is not None
    async with db._pool.acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("DROP TABLE todo_items")
            await cursor.execute(
                "CREATE TABLE todo_items (id VARCHAR(36) PRIMARY KEY, name VARCHAR(255), completed BOOLEAN)"
            )
            await cursor.execute("INSERT INTO todo_items (id, name, completed) VALUES (%s, %s, %s)", ("legacy-1", "Legacy", 0))
        await connection.commit()

    await db.teardown()
    await db.init()
    assert await db.get_item("legacy-1") == {
        "id": "legacy-1",
        "name": "Legacy",
        "completed": False,
        "category": None,
        "priority": None,
        "registered": False,
        "due_date": None,
        "due_time": None,
    }
