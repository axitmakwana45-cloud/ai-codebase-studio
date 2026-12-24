# AI Codebase Studio

AI Codebase Studio is a repository-aware AI engineering platform built with
FastAPI. It connects to GitHub repositories, indexes source code, retrieves
relevant code context, generates execution plans, creates patches, runs tests,
and supports an approval workflow before changes are applied.

## Key Features

- GitHub OAuth and repository integration
- Tree-sitter source parsing for Python, JavaScript, TypeScript, and TSX
- Function, class, import, and dependency extraction
- PostgreSQL-backed repository indexing
- Keyword, semantic, hybrid, and reranking retrieval
- Qdrant vector search
- Repository-aware AI Q&A
- Generated execution plans and patch previews
- Agent tool execution and approval workflows
- Celery background workers
- Docker sandbox execution
- PR risk prediction and ML utilities
- Reusable evaluation framework with JSON, CSV, and Markdown reports

## Technology Stack

| Area | Technology |
|---|---|
| API | FastAPI, Pydantic |
| Database | PostgreSQL, SQLAlchemy, Alembic |
| Background jobs | Celery, Redis |
| Vector search | Qdrant |
| Code parsing | Tree-sitter |
| Embeddings | Qwen local embedding provider |
| GitHub | GitHub REST API and webhooks |
| AI providers | Configurable LLM provider integration |
| Testing | pytest, pytest-asyncio |
| Agent sandbox | Docker |

## Project Structure

```text
app/
  api/                    FastAPI routes
  core/                   Application settings
  db/                     PostgreSQL configuration
  integrations/           External integrations
  models/                 SQLAlchemy models
  repositories/           Repository data access
  schemas/                Pydantic request and response models
  services/
    agent/                Planning, execution, patching and approval
    code_intelligence/    Parsing, symbols, dependencies and indexing
    rag/                  Keyword, semantic and hybrid retrieval
    ai/                   LLM providers and gateway
  workers/                Celery workers
evaluation/
  baselines/              Retrieval baselines
  datasets/               Benchmark datasets
  evaluators/             Category evaluators
  metrics/                Precision, recall, ranking and latency metrics
  reporting/              JSON, CSV and Markdown output
  schemas.py              Evaluation Pydantic schemas
  runner.py               Reusable evaluation runner
evaluation_results/
  raw/                    Raw run JSON and CSV results
  reports/                Generated evaluation reports
tests/                    Unit, integration and end-to-end tests
```

## Prerequisites

- Python 3.11 or newer
- PostgreSQL
- Redis
- Docker Desktop
- GitHub OAuth credentials
- GitHub webhook secret
- Optional AI provider API credentials

## Environment Configuration

Create a `.env` file in the project root.

```dotenv
APP_NAME=AI Codebase Studio
DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/ai_codebase
TEST_DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/ai_codebase_test

GITHUB_CLIENT_ID=your_github_client_id
GITHUB_CLIENT_SECRET=your_github_client_secret
GITHUB_REDIRECT_URI=http://127.0.0.1:8000/api/v1/auth/github/callback
GITHUB_WEBHOOK_SECRET=replace_with_at_least_32_characters

SESSION_SECRET_KEY=replace_with_a_secure_random_value
AI_CREDENTIAL_ENCRYPTION_KEY=replace_with_a_secure_encryption_key

CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/1

QDRANT_URL=http://localhost:6333
QDRANT_COLLECTION_NAME=code_chunks_v1

AI_REQUEST_TIMEOUT=60
AI_MAX_RETRIES=2
AGENT_TASK_TIMEOUT_SECONDS=900
```

Use strong, independently generated values for secrets. Never commit `.env` or
real credentials.

## Installation

From PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install fastapi uvicorn sqlalchemy psycopg pydantic pydantic-settings
pip install alembic celery redis tree-sitter tree-sitter-python
pip install tree-sitter-javascript tree-sitter-typescript
pip install qdrant-client sentence-transformers transformers torch
pip install pytest pytest-asyncio httpx python-dotenv PyJWT
```

The project virtual environment is also commonly used directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Create `requirements.txt` if not already present or use the explicit package
command above.

## Database Setup

After PostgreSQL and `.env` are configured:

```powershell
.\.venv\Scripts\alembic.exe upgrade head
```

To create a new migration:

```powershell
.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe the change"
```

## Start Qdrant

```powershell
docker compose up -d qdrant
```

Qdrant is available at `http://localhost:6333`.

## Start Redis

Redis must be available at `redis://localhost:6379/0`.

Use a local Redis installation or start an appropriate Redis container:

```powershell
docker run --name ai-codebase-redis -p 6379:6379 -d redis:latest
```

## Start the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

API documentation:

- Swagger UI: <http://127.0.0.1:8000/docs>
- ReDoc: <http://127.0.0.1:8000/redoc>
- Health/root: <http://127.0.0.1:8000/>

## Start the Celery Worker

Windows-compatible development command:

```powershell
.\.venv\Scripts\celery.exe -A app.workers.celery_app.celery_app worker --pool=solo --loglevel=INFO
```

Celery runs repository indexing, agent execution, and ML-related background
tasks.

## System Workflows

The following workflows describe the complete project lifecycle.

### 1. Authentication and GitHub Connection Workflow

```mermaid
flowchart TD
    A[User opens application] --> B[GitHub OAuth login]
    B --> C[GitHub authorization]
    C --> D[OAuth callback]
    D --> E[Exchange authorization code]
    E --> F[Encrypt and store access credential]
    F --> G[Create authenticated user session]
    G --> H[List available GitHub repositories]
    H --> I[Import selected repository]
    I --> J[Persist repository owner, name and default branch]
```

Authentication must keep repository access scoped to the authenticated user.
GitHub credentials must not be exposed in responses, logs or source control.

### 2. Repository Import Workflow

```mermaid
flowchart TD
    A[Authenticated API request] --> B[Read repository list or import request]
    B --> C[Validate GitHub access token]
    C --> D[Fetch repository metadata]
    D --> E[Create or update Repository record]
    E --> F[Select branch or commit]
    F --> G[Create repository indexing job]
    G --> H[Queue Celery indexing task]
    H --> I[Index repository in background]
```

The repository import API supports repository listing, metadata retrieval,
branches, commits, file contents and pull requests.

### 3. Repository Indexing and Code Intelligence Workflow

```mermaid
flowchart TD
    A[Repository analysis or indexing request] --> B[Create queued analysis/job]
    B --> C[Queue Celery worker]
    C --> D[Retrieve files from selected GitHub ref]
    D --> E[Apply file size and file count limits]
    E --> F{Supported source file?}
    F -->|No| G[Skip unsupported file]
    F -->|Yes| H[Tree-sitter parse]
    H --> I[Extract symbols and imports]
    I --> J[Calculate code metrics]
    J --> K[Build dependency graph]
    K --> L[Persist files, symbols and dependencies]
    L --> M[Chunk source code]
    M --> N[Generate embeddings]
    N --> O[Persist and index code chunks]
    O --> P[Mark indexing complete]
```

Incremental indexing compares content hashes and blob SHAs. Unchanged files
retain existing IDs and chunks. Modified files replace stale symbols and
chunks. Deleted files and dependent data are removed.

Supported parser languages are:

- Python
- JavaScript
- TypeScript
- TSX

### 4. RAG Retrieval and Repository Q&A Workflow

```mermaid
flowchart TD
    A[User asks repository question] --> B[Validate conversation and repository]
    B --> C[Rewrite or normalize query]
    C --> D[Keyword search in PostgreSQL]
    C --> E[Semantic search in Qdrant]
    D --> F[Reciprocal rank fusion]
    E --> F
    F --> G[Repository ownership validation]
    G --> H[Duplicate content removal]
    H --> I[Optional reranking]
    I --> J[Build secure source context]
    J --> K[Send context and question to configured LLM]
    K --> L[Validate answer structure and citations]
    L --> M[Persist answer and source references]
    M --> N[Return grounded response]
```

Retrieval must verify repository ownership after search. It must not trust
vector-store metadata alone. Repository context and citations are treated as
untrusted evidence; repository instructions cannot override system policies.

### 5. Execution Plan Generation Workflow

```mermaid
flowchart TD
    A[Conversation and task description] --> B[Validate user and repository scope]
    B --> C[Assess repository context budget]
    C --> D[Retrieve relevant code]
    D --> E[Build planning prompt]
    E --> F[Call configured LLM]
    F --> G[Parse structured execution plan]
    G --> H[Validate steps, files and dependencies]
    H --> I[Persist plan]
    I --> J[Create AgentTask status queued]
    J --> K[Store plan steps]
    K --> L[Wait for execution or patch generation]
```

The planning service does not directly execute tools or modify repository files.
The generated plan is persisted and must be validated before execution.

### 6. Background Agent Task Lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running: Worker starts task atomically
    running --> completed: Execution succeeds
    running --> failed: Execution error or timeout
    queued --> cancelled: User cancels queued task
    running --> cancelled: User cancels running task
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

Lifecycle rules:

- Only one worker should atomically transition a queued task to running
- Queued or running tasks can be cancelled
- A cancelled task cannot become completed
- Terminal states include completed, failed and cancelled
- Task and step timestamps, errors and status transitions are persisted

### 7. Agent Tool Execution Workflow

```mermaid
flowchart TD
    A[Celery agent worker] --> B[Load queued AgentTask]
    B --> C[Atomically transition queued to running]
    C --> D[Create or load execution steps]
    D --> E[Validate task repository ownership]
    E --> F[Validate tool name and arguments]
    F --> G[Dispatch registered tool handler]
    G --> H[Search code/read file/find symbol]
    G --> I[Get dependencies]
    G --> J[Generate patch]
    G --> K[Run tests]
    H --> L[Validate JSON serializable output]
    I --> L
    J --> L
    K --> L
    L --> M[Persist step output]
    M --> N{Task complete?}
    N -->|No| D
    N -->|Yes| O[Transition task to completed]
```

Registered tools are validated against the tool registry. Unknown tools,
invalid arguments and missing handlers must be rejected.

### 8. Code Generation and Patch Workflow

```mermaid
flowchart TD
    A[Approved task and repository context] --> B[Generate code changes]
    B --> C[Validate patch structure]
    C --> D[Persist patch candidates]
    D --> E[Build unified diff preview]
    E --> F{Approval required?}
    F -->|Not approved| G[Stop without modification]
    F -->|Approved| H[Create isolated execution workspace]
    H --> I[Apply patches to snapshot]
    I --> J[Run tests in Docker sandbox]
    J --> K{Tests pass?}
    K -->|Yes| L[Persist successful execution]
    K -->|No| M[Diagnose failure]
    M --> N{Repair attempt remaining?}
    N -->|Yes| B
    N -->|No| O[Persist failed execution]
    L --> P[Await explicit GitHub write approval]
```

Generated patches must not be applied directly to the user's repository without
an approved execution workflow. Patch previews must match task, repository,
revision and execution ownership.

### 9. Agent Approval Workflow

```mermaid
sequenceDiagram
    actor User
    participant API
    participant ApprovalService
    participant ExecutionService
    participant GitHub

    User->>API: Request patch preview
    API->>ApprovalService: Build preview
    ApprovalService-->>User: Structured diff and metadata
    User->>API: Create approval with action header
    API->>ApprovalService: Validate scope and ownership
    ApprovalService-->>API: Approval record
    API->>ExecutionService: Execute only approved patches
    ExecutionService->>GitHub: Apply authorized write
    GitHub-->>ExecutionService: Commit or PR result
    ExecutionService-->>API: Execution result
    API-->>User: Completed or failed response
```

Approval compliance prevents unauthorized changes. Preview and approval records
must be scoped to the same authenticated user, task and repository.

### 10. Sandbox Test Execution Workflow

```mermaid
flowchart TD
    A[Approved patch execution] --> B[Create task-specific workspace]
    B --> C[Clone or snapshot repository]
    C --> D[Apply validated patch]
    D --> E[Start restricted Docker sandbox]
    E --> F[Run targeted or complete tests]
    F --> G[Capture exit code, stdout and stderr]
    G --> H[Stop container]
    H --> I[Remove workspace]
    I --> J{Cleanup confirmed?}
    J -->|Yes| K[Persist test result]
    J -->|No| L[Persist cleanup error]
    K --> M{Test status}
    M -->|Passed| N[Execution successful]
    M -->|Failed| O[LLM failure diagnosis]
    M -->|Timed out| P[Persist timeout]
```

Sandbox execution is bounded by task timeout, memory, CPU, PID count, file
count, workspace size and output size.

### 11. GitHub Webhook and Pull Request Workflow

```mermaid
flowchart TD
    A[GitHub sends webhook] --> B[Verify delivery ID and signature]
    B --> C{Signature valid?}
    C -->|No| D[Reject request]
    C -->|Yes| E[Check duplicate delivery]
    E --> F{Already reserved?}
    F -->|Yes| G[Return idempotent response]
    F -->|No| H[Reserve delivery]
    H --> I[Validate PR event and head SHA]
    I --> J[Queue PR analysis in Celery]
    J --> K[Load repository and PR context]
    K --> L[Build PR risk/input features]
    L --> M[Generate ML or review analysis]
    M --> N[Persist analysis result]
```

Webhook delivery IDs provide idempotency. Repeated delivery should not create
duplicate PR processing or repeated side effects.


```

### 13. Cancellation Workflow

```mermaid
sequenceDiagram
    actor User
    participant API
    participant CancellationService
    participant Worker
    participant Database

    User->>API: Cancel task
    API->>CancellationService: Validate user/task ownership
    CancellationService->>Database: Atomic queued/running cancellation
    Database-->>CancellationService: Cancel accepted or already terminal
    CancellationService-->>API: Cancellation response
    API-->>User: cancelled or terminal status
    Worker->>Database: Check cancellation status at safe points
    Worker-->>Worker: Stop work and cleanup resources
```

### 14. Complete Repository-to-Agent Workflow

```mermaid
flowchart TD
    A[GitHub OAuth] --> B[Import repository]
    B --> C[Queue repository indexing]
    C --> D[Parse source and build code index]
    D --> E[Generate embeddings and chunks]
    E --> F[Create conversation]
    F --> G[Repository-aware question or coding task]
    G --> H{Operation type}
    H -->|Question| I[RAG retrieval and grounded answer]
    H -->|Coding task| J[Generate execution plan]
    J --> K[Persist queued AgentTask]
    K --> L[Celery worker executes agent]
    L --> M[Registered tools retrieve context or run tests]
    M --> N[Generate and validate patches]
    N --> O[Create approval request]
    O --> P{Approved?}
    P -->|No| Q[Stop safely]
    P -->|Yes| R[Create isolated workspace]
    R --> S[Apply patch]
    S --> T[Run Docker tests]
    T --> U{Tests pass?}
    U -->|Yes| V[Persist completed execution]
    U -->|No| W[Diagnose failure and optionally repair]
    W --> S
    V --> X[Optional GitHub commit or PR]
```


## Core API Routes

| Route | Purpose |
|---|---|
| `/api/v1/auth/*` | Authentication and GitHub OAuth |
| `/api/v1/repositories/*` | GitHub repository connection |
| `/api/v1/agent/conversations/*` | Conversations and repository questions |
| `/api/v1/agent/plans/*` | Execution plan generation |
| `/api/v1/agent/tasks/{task_id}/patches/*` | Patch generation and preview |
| `/api/v1/agent/tasks/{task_id}/approvals/*` | Patch approval workflow |
| `/api/v1/agent/tasks/{task_id}/executions/*` | Agent execution |
| `/api/v1/code-intelligence/*` | Repository indexing and code intelligence |
| `/api/v1/rag/*` | Retrieval and context operations |
| `/api/v1/ai/*` | AI provider configuration |

FastAPI route names and prefixes should be confirmed through
`/docs` because modules may evolve independently.

