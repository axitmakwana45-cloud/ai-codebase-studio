
from dataclasses import dataclass


@dataclass(frozen=True)
class EvaluationExample:
    query: str
    relevant_chunk_ids: frozenset[str]


# Synthetic code chunks for retrieval evaluation.
CODE_CHUNKS = {
    "A": {
        "file_path": "app/auth.py",
        "content": """
def validate_password(password: str) -> bool:
    return len(password) >= 8
""",
    },
    "B": {
        "file_path": "app/auth.py",
        "content": """
def create_access_token(user_id: int):
    payload = {"sub": str(user_id)}
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")
""",
    },
    "C": {
        "file_path": "app/users.py",
        "content": """
def register_user(email: str, password: str):
    user = User(email=email)
    user.set_password(password)
    db.add(user)
    db.commit()
    return user
""",
    },
    "D": {
        "file_path": "app/payment.py",
        "content": """
def process_payment(user_id: int, amount: float):
    payment = Payment(user_id=user_id, amount=amount)
    payment.status = "pending"
    db.add(payment)
    db.commit()
    return payment
""",
    },
    "E": {
        "file_path": "tests/test_auth.py",
        "content": """
def test_password_validation():
    assert validate_password("strongpass") is True
    assert validate_password("123") is False
""",
    },
    "F": {
        "file_path": "app/database.py",
        "content": """
def get_database_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
""",
    },
}


# Query and manually verified expected relevant chunks.
EVALUATION_DATASET = [
    EvaluationExample(
        query="Where is the JWT access token created?",
        relevant_chunk_ids=frozenset({"B"}),
    ),
    EvaluationExample(
        query="How does user registration work?",
        relevant_chunk_ids=frozenset({"C"}),
    ),
    EvaluationExample(
        query="Where is password validation implemented?",
        relevant_chunk_ids=frozenset({"A", "E"}),
    ),
    EvaluationExample(
        query="How are payments processed?",
        relevant_chunk_ids=frozenset({"D"}),
    ),
    EvaluationExample(
        query="How is the database session created and closed?",
        relevant_chunk_ids=frozenset({"F"}),
    ),
]
