"""
Create the tables, standalone.

    python -m app.db.migrate
"""
import asyncio

from app.db.pool import close_postgres, connect_postgres, run_migrations


async def main() -> None:
    try:
        await connect_postgres()
        await run_migrations()
    finally:
        await close_postgres()


if __name__ == "__main__":
    asyncio.run(main())
