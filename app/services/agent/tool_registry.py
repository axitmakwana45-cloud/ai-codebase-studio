from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

# ==========================================
# Exceptions
# ==========================================

class ToolRegistryError(Exception):
    """Base tool registry exception."""

class UnknownToolError(ToolRegistryError):
    """Requested tool is not registered."""

class InvalidToolArgumentsError(ToolRegistryError):
    """Tool arguments failed validation."""

# ==========================================
# Common argument types
# ==========================================

QueryText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=2000,
    ),
]

SymbolName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=255,
    ),
]

# ==========================================
# Base tool arguments
# ==========================================

class ToolArguments(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    @field_validator("*", mode="before")
    @classmethod
    def reject_null_characters(cls, value):

        if isinstance(value, str) and "\x00" in value:
            raise ValueError(
                "Invalid characters in tool arguments."
            )

        return value

# ==========================================
# Repository path validation
# ==========================================

def validate_repository_path(value: str) -> str:

    value = value.strip()

    if not value:
        raise ValueError("File path cannot be empty.")

    if len(value) > 1000:
        raise ValueError("File path is too long.")

    if (
        "\\" in value
        or ":" in value
        or value.startswith("/")
        or any(ord(char) < 32 for char in value)
    ):
        raise ValueError(
            "Only relative repository paths are allowed."
        )

    parts = value.split("/")

    if any(
        part in {"", ".", ".."}
        for part in parts
    ):
        raise ValueError(
            "Invalid repository path."
        )

    if any(
        part.lower() == ".git"
        for part in parts
    ):
        raise ValueError(
            "Git metadata paths are not allowed."
        )

    return value

# ==========================================
# Search code arguments
# ==========================================

class SearchCodeArguments(ToolArguments):

    query: QueryText

    top_k: int = Field(
        default=8,
        ge=1,
        le=30,
    )

# ==========================================
# Read file arguments
# ==========================================

class ReadFileArguments(ToolArguments):

    file_path: str

    start_line: int | None = Field(
        default=None,
        ge=1,
    )

    end_line: int | None = Field(
        default=None,
        ge=1,
    )

    @field_validator("file_path")
    @classmethod
    def validate_path(cls, value: str) -> str:

        return validate_repository_path(value)

    @model_validator(mode="after")
    def validate_line_range(self):

        if (
            self.start_line is not None
            and self.end_line is not None
            and self.end_line < self.start_line
        ):
            raise ValueError(
                "end_line must be greater than "
                "or equal to start_line."
            )

        return self

# ==========================================
# Find symbol arguments
# ==========================================

class FindSymbolArguments(ToolArguments):

    symbol_name: SymbolName

    file_path: str | None = None

    @field_validator("file_path")
    @classmethod
    def validate_path(cls, value):

        if value is None:
            return None

        return validate_repository_path(value)

# ==========================================
# Get dependencies arguments
# ==========================================

class GetDependenciesArguments(ToolArguments):

    file_path: str

    @field_validator("file_path")
    @classmethod
    def validate_path(cls, value: str) -> str:

        return validate_repository_path(value)

# ==========================================
# Generate patch arguments
# ==========================================

class GeneratePatchArguments(ToolArguments):

    instruction: QueryText

    target_files: list[str] = Field(
        min_length=1,
        max_length=5,
    )

    @field_validator("target_files")
    @classmethod
    def validate_target_files(cls, values):

        paths = [
            validate_repository_path(value)
            for value in values
        ]

        if len(paths) != len(set(paths)):
            raise ValueError(
                "Duplicate target files."
            )

        return paths

# ==========================================
# Run tests arguments
# ==========================================

class RunTestsArguments(ToolArguments):

    scope: Literal["targeted", "all"] = "targeted"

    test_files: list[str] = Field(
        default_factory=list,
        max_length=20,
    )

    @field_validator("test_files")
    @classmethod
    def validate_test_files(cls, values):

        paths = [
            validate_repository_path(value)
            for value in values
        ]

        if len(paths) != len(set(paths)):
            raise ValueError(
                "Duplicate test files."
            )

        return paths

    @model_validator(mode="after")
    def validate_scope(self):

        if (
            self.scope == "targeted"
            and not self.test_files
        ):
            raise ValueError(
                "Targeted tests require test files."
            )

        if (
            self.scope == "all"
            and self.test_files
        ):
            raise ValueError(
                "Full test scope must not "
                "include individual test files."
            )

        return self

# ==========================================
# Tool definition
# ==========================================

@dataclass(frozen=True, slots=True)
class ToolDefinition:

    name: str

    description: str

    arguments_schema: type[ToolArguments]

    category: Literal[
        "read",
        "patch",
        "test",
    ]

# ==========================================
# Tool registry
# ==========================================

class ToolRegistry:

    def __init__(self):

        definitions = (
            ToolDefinition(
                name="search_code",
                description=(
                    "Search repository code using "
                    "a natural language query."
                ),
                arguments_schema=SearchCodeArguments,
                category="read",
            ),

            ToolDefinition(
                name="read_file",
                description=(
                    "Inspect an existing repository file "
                    "or a specific line range."
                ),
                arguments_schema=ReadFileArguments,
                category="read",
            ),

            ToolDefinition(
                name="find_symbol",
                description=(
                    "Locate a function, class "
                    "or other code symbol."
                ),
                arguments_schema=FindSymbolArguments,
                category="read",
            ),

            ToolDefinition(
                name="get_dependencies",
                description=(
                    "Inspect dependencies of "
                    "a repository file."
                ),
                arguments_schema=GetDependenciesArguments,
                category="read",
            ),

            ToolDefinition(
                name="generate_patch",
                description=(
                    "Prepare proposed code changes. "
                    "Does not apply changes."
                ),
                arguments_schema=GeneratePatchArguments,
                category="patch",
            ),

            ToolDefinition(
                name="run_tests",
                description=(
                    "Request targeted tests "
                    "or the full test suite."
                ),
                arguments_schema=RunTestsArguments,
                category="test",
            ),
        )

        self._tools = {
            definition.name: definition
            for definition in definitions
        }

    # ==========================================
    # Get registered tool
    # ==========================================

    def get(self, name: str) -> ToolDefinition:

        if not isinstance(name, str):
            raise UnknownToolError(
                "Invalid tool name."
            )

        definition = self._tools.get(name)

        if definition is None:
            raise UnknownToolError(
                "Tool is not registered."
            )

        return definition

    # ==========================================
    # List registered tools
    # ==========================================

    def list_tools(self) -> tuple[ToolDefinition, ...]:

        return tuple(self._tools.values())

    # ==========================================
    # Validate tool arguments
    # ==========================================

    def validate_arguments(
        self,
        name: str,
        arguments: dict,
    ) -> dict:

        definition = self.get(name)

        if not isinstance(arguments, dict):
            raise InvalidToolArgumentsError(
                "Tool arguments must be an object."
            )

        try:

            validated = (
                definition.arguments_schema
                .model_validate(arguments)
            )

        except ValidationError as exc:

            raise InvalidToolArgumentsError(
                f"Invalid arguments for tool: {name}"
            ) from exc

        return validated.model_dump(
            mode="json",
            exclude_none=True,
        )

    # ==========================================
    # Build LLM tool manifest
    # ==========================================

    def get_manifest(self) -> list[dict]:

        return [
            {
                "name": definition.name,

                "description": (
                    definition.description
                ),

                "category": definition.category,

                "arguments_schema": (
                    definition.arguments_schema
                    .model_json_schema()
                ),
            }

            for definition in self.list_tools()
        ]

def get_tool_registry() -> ToolRegistry:

    return ToolRegistry()