from app.services.agent.memory_service import MemoryContext

class InvalidRetrievalQueryError(ValueError):
    """Invalid agent retrieval query."""

class RetrievalQueryBuilder:
    """
    Builds bounded, conversation-aware retrieval queries.

    This service does not call an LLM or modify the database.
    """

    MAX_QUERY_LENGTH = 2000
    MAX_HISTORY_QUESTIONS = 2
    MAX_HISTORY_QUESTION_LENGTH = 300

    @classmethod
    def build(
        cls,
        *,
        question: str,
        memory: MemoryContext | None = None,
    ) -> str:

        if not isinstance(question, str):
            raise InvalidRetrievalQueryError(
                "Question must be a string."
            )

        question = question.strip()

        if not question:
            raise InvalidRetrievalQueryError(
                "Question must not be empty."
            )

        if len(question) > cls.MAX_QUERY_LENGTH:
            raise InvalidRetrievalQueryError(
                "Question exceeds maximum query length."
            )

        if "\x00" in question:
            raise InvalidRetrievalQueryError(
                "Question contains invalid characters."
            )

        if memory is None or not memory.messages:
            return question

        previous_questions = []

        seen_questions = {question}

        for message in reversed(memory.messages):

            if message.role != "user":
                continue

            content = message.content.strip()

            if not content:
                continue

            if content in seen_questions:
                continue

            seen_questions.add(content)

            previous_questions.append(
                content[:cls.MAX_HISTORY_QUESTION_LENGTH]
            )

            if (
                len(previous_questions)
                >= cls.MAX_HISTORY_QUESTIONS
            ):
                break

        query = question

        for previous_question in previous_questions:

            addition = (
                "\n\nPrevious question: "
                + previous_question
            )

            remaining_chars = (
                cls.MAX_QUERY_LENGTH - len(query)
            )

            if len(addition) > remaining_chars:
                break

            query += addition

        return query