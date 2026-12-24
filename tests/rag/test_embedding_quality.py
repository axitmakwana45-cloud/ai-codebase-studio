
import pytest
import numpy as np

from app.services.rag.embeddings.local import (
    LocalQwenEmbeddingProvider,
)


@pytest.mark.asyncio
async def test_semantic_similarity():
    provider = LocalQwenEmbeddingProvider()

    query = "Find the function that authenticates a user"

    relevant_code = """
def authenticate_user(username, password):
    user = find_user(username)
    return verify_password(password, user.password_hash)
"""

    irrelevant_code = """
def calculate_invoice_total(items):
    return sum(item.price * item.quantity for item in items)
"""

    query_vector = await provider.embed_query(query)

    document_vectors = await provider.embed_documents(
        [relevant_code, irrelevant_code]
    )

    relevant_similarity = np.dot(
        query_vector,
        document_vectors[0],
    )

    irrelevant_similarity = np.dot(
        query_vector,
        document_vectors[1],
    )

    print("Relevant similarity:", relevant_similarity)
    print("Irrelevant similarity:", irrelevant_similarity)

    assert relevant_similarity > irrelevant_similarity


@pytest.mark.asyncio
async def test_similar_code_has_higher_similarity():
    provider = LocalQwenEmbeddingProvider()

    query = "Find code that handles user login"

    documents = [
        "def login(username, password): return authenticate(username, password)",
        "def calculate_tax(income): return income * 0.2",
        "def create_user_session(user): return login_user(user)",
    ]

    query_vector = await provider.embed_query(query)
    document_vectors = await provider.embed_documents(documents)

    similarities = [
        float(np.dot(query_vector, vector))
        for vector in document_vectors
    ]

    print("Similarity scores:", similarities)

    assert similarities[0] > similarities[1]
