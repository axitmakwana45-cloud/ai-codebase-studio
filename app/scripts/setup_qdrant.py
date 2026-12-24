import asyncio

from app.services.rag.qdrant import QdrantvectorStore


async def main():
    store = QdrantvectorStore()

    try:
        healthy = await store.health_check()

        if not healthy:
            raise RuntimeError("Qdrant is not reachable.")

        print("Qdrant connection successful.")

        await store.ensure_collection()

        print("Collection initialized successfully.")
        print("Collection:", store.collection_name)
        print("Dimensions:", store.dimensions)

    finally:
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())