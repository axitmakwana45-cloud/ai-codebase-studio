# Phase 6.7 Implementation Report

## Summary

Phase 6.7 verification work now includes production wiring for the registered
planning tools. A planned task sent to the default background worker can use
the application's registered tool handlers instead of relying on a
test-only injected handler.

The tools read and inspect the indexed repository, generate proposed patches,
and run tests in the existing isolated Docker sandbox. Patch generation does
not apply changes to GitHub; human approval remains required for application.

## Changes and why they were made

| File | Change | Why / use case |
| --- | --- | --- |
| `app/services/agent/tool_handlers.py` | Added concrete handlers for `search_code`, `read_file`, `find_symbol`, `get_dependencies`, `generate_patch`, and `run_tests`. | Turns a validated tool selection into the matching existing repository, code-generation, or execution service call. |
| `app/services/agent/agent_runner.py` | The default runner factory now constructs a `ToolExecutor` with all registered handlers. | The Celery worker uses this factory; without the wiring, planned tasks could not dispatch tools. |
| `app/services/agent/execution_orchestrator.py` | Added optional targeted test-file forwarding to the test runner. | A plan can request specific tests rather than always running the entire suite. Existing callers still run the full suite by default. |
| `app/services/agent/test_runner_service.py` | Validates targeted test paths against the isolated workspace and passes them to pytest inside Docker. | Prevents path traversal or test selection outside the authorized workspace while supporting targeted tests. |
| `app/services/agent/tool_registry.py` | `generate_patch` now requires 1–5 explicit target files. | Matches the code-generation service's supported limits and prevents a plan from asking for a patch with no target. |
| `tests/test_agent_coding_e2e.py` | Exercises a persisted task through the default worker and its real database-backed `find_symbol` handler. | Verifies the production factory-to-handler path, not just a manually supplied test handler. |
| `tests/test_tool_executor.py`, `tests/test_test_runner_service.py`, `tests/test_tool_registry.py` | Added default-wiring, targeted-test, and patch-target validation cases. | Covers the new dispatch and input-validation behavior. |
| `tests/test_plan_validator.py`, `tests/test_plan_persistence_service.py` | Updated patch-plan fixtures with explicit target files. | Keeps fixtures consistent with the stricter, executable plan schema. |

## Execution flow

1. The task is persisted with its validated plan and pending steps.
2. The background worker calls the default runner factory.
3. The runner claims the task and starts each persisted step.
4. `ToolExecutor` checks task ownership, repository scope, step state, tool
   registration, and tool arguments.
5. The configured handler invokes the existing service and returns JSON-safe
   output, which the runner stores on the step.
6. Existing lifecycle services mark each step and the task completed or
   failed.

## Example: inspect and fix an authentication function

A validated plan might contain these steps:

```json
[
  {
    "tool_name": "find_symbol",
    "tool_arguments": {"symbol_name": "authenticate"}
  },
  {
    "tool_name": "generate_patch",
    "tool_arguments": {
      "instruction": "Handle expired tokens safely",
      "target_files": ["app/auth.py"]
    }
  },
  {
    "tool_name": "run_tests",
    "tool_arguments": {
      "scope": "targeted",
      "test_files": ["tests/test_auth.py"]
    }
  }
]
```

### What happens for each step

- **`find_symbol`** searches the repository's indexed symbols and returns
  matching names, signatures, file paths, and line ranges. This helps the plan
  target the actual function rather than guessing a path.
- **`generate_patch`** uses the configured code-generation service to read
  source at the task's indexed commit, validate the change, and persist it as
  a proposed patch. It does not modify the user's working tree or GitHub
  branch.
- **`run_tests`** selects the task's eligible proposed/accepted patches,
  creates the existing isolated repository workspace, applies patches only
  inside that workspace, and runs the requested test file in Docker.
  The Docker test command has no network access and uses the existing resource
  restrictions.
- The tool result is stored on the corresponding step so the caller can see
  the symbol matches, proposed patch, or test outcome.
- A user must still approve a patch before the existing approval/application
  flow can write it to GitHub.

Other supported cases include semantic repository search with `search_code`,
reading a file at the indexed commit with `read_file`, and inspecting indexed
imports with `get_dependencies`.

## Safety and failure boundaries

- Every tool call is allowlisted by `ToolRegistry`; unknown tools and invalid
  arguments are rejected before dispatch.
- The executor verifies that the task belongs to the requesting user and
  repository, and that the step is running and matches its stored tool name.
- Repository-aware handlers require the task's indexed revision to remain
  current. GitHub-backed reads and patches also verify the repository identity
  using the user's connected GitHub account.
- Test file paths must resolve to regular files inside the isolated workspace.
- Generated patches are proposals only. Approval and GitHub application remain
  separate user-controlled operations.
- Missing GitHub authorization, stale indexing, unavailable files, invalid
  patch state, or test infrastructure errors are reported as execution
  failures; they are not treated as successful tool output.

## Verification

| Validation | Result |
| --- | --- |
| Complete pytest suite | **1,302 passed, 6 skipped** |
| Docker-enabled test-runner and sandbox checks | **13 passed** |
| Latest default-worker integration and tool-executor tests | **9 passed** |

The full suite reported two pytest collection warnings for helper classes
(`TestExecutionResult` and `TestRunnerError`); they did not cause test
failures.

To reproduce the main checks from PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pytest -q

$env:RUN_DOCKER_TESTS = '1'
.\.venv\Scripts\python.exe -m pytest tests\test_test_runner_service.py tests\test_sandbox_integration.py -q
```

Live GitHub operations require the user's GitHub connection, and patch
generation requires the configured AI provider. The automated test results
verify the local service and sandbox workflows; they do not substitute for
testing with a specific user's external credentials.
