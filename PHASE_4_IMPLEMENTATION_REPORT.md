# Phase 4 Implementation Report

Aa report Phase 4 ma codebase analysis mate shu implement thayu chhe, darek part kem kaam kare chhe, ane API thi end-to-end flow kevo chhe te samjave chhe. Report vartaman source code par aadharit chhe; roadmap ma lakhayeli pan haju implement na thayeli vastuone alag thi darshavi chhe.

## 1. Phase 4 no mukhya hetu

User potanu GitHub repository connect kare pachhi application repository na source files lai shake, source ne parse kari shake, code ma rahela symbols ane imports shodhi shake, metrics calculate kari shake, ane aa badhu database ma save kari shake. Pachhi API thi index status, files, symbols ane file dependencies joi shake.

Analysis ne background ma chalavva mate `repository_analyses` job record ane Celery task pan chhe. `POST /repositories/{id}/index` ane `POST /repositories/{id}/analyses` turant `202 Accepted` sathe job ID aape chhe; worker repository indexing kare chhe; client `GET /repositories/{id}/analyses/{analysis_id}` thi status poll kari shake chhe.

## 2. High-level data flow

1. Authenticated user repository mate source preview athva indexing/analysis request kare chhe.
2. API pela check kare chhe ke repository logged-in user ni chhe.
3. Server database mathi te user no GitHub OAuth access token lave chhe. Token Celery task ne argument tarike moklato nathi.
4. `GitHubClient` requested branch/tag/commit ne resolve kari repository tree ane eligible source blobs retrieve kare chhe.
5. Supported parser language vala files Tree-sitter thi parse thay chhe.
6. Parsed tree mathi symbols ane imports extract thay chhe; file ane function metrics calculate thay chhe.
7. Imports ne normalized kari repository ni andar na files sathe resolve kari dependency graph banavay chhe.
8. Indexing service files, symbols, dependencies, commit SHA, index state ane optional analysis result database ma save kare chhe.
9. API endpoints saved data return kare chhe. Analysis endpoint status ane result summary aape chhe.

## 3. Source files GitHub mathi lavava — Phase 4.1

**Main file:** `app/services/code_intelligence/source_service.py`

### Retrieval process

`retrieve_repository_sources(client, owner, repo, ref)` aa process kare chhe:

- GitHub commits endpoint thi ref resolve kari exact commit SHA ane tree SHA melave chhe.
- Commit tree ne recursive rite fetch kare chhe.
- GitHub nu recursive tree truncated hoy to directories ne alag-alag fetch kari complete file tree banavvano prayas kare chhe.
- Tree entry mathi fakta blob files consider kare chhe; folders download thata nathi.
- File download karta pela path, extension ane GitHub metadata validate/filter kare chhe.
- Eligible Git blob ne Base64 decode kari UTF-8 text ma convert kare chhe.
- Binary, invalid UTF-8, athva NUL-character dharavti file skip kare chhe.
- Blob requests ne ek samaye vadhu ma vadhu 5 concurrent requests sudhi maryadit kare chhe; aa limit environment thi badli shakay chhe.
- Result ma file list sathe skip counts, commit SHA, tree SHA, requested ref ane truncation metadata aape chhe.

### File filters ane limits

- Default maximum 2,000 eligible files.
- Darek file default maximum 1,000,000 bytes.
- Kul selected file size default maximum 50,000,000 bytes.
- Aa defaults ne `CODE_INDEX_MAX_FILES`, `CODE_INDEX_MAX_FILE_SIZE_BYTES`, `CODE_INDEX_MAX_TOTAL_BYTES`, ane `CODE_INDEX_MAX_CONCURRENT_BLOB_REQUESTS` environment variables thi override kari shakay chhe. Badhi limits positive integer hovi joie.
- Common generated/dependency directories jeva ke `.git`, `.venv`, `node_modules`, `dist`, `build`, `coverage`, `.next`, `vendor` ane `target` filter thay chhe.
- Extension-based allowlist ma source sathe ketlak configuration/documentation extensions pan chhe; jem ke Python, JavaScript/TypeScript, Java, Go, Rust, C/C++, C#, PHP, Ruby, Swift, Kotlin, Scala, HTML/CSS, JSON/YAML/TOML, SQL, shell ane Markdown.
- `Dockerfile`, `Makefile`, `requirements.txt`, `pyproject.toml`, `Cargo.toml`, `go.mod`, ane `Gemfile` jeva special filenames pan allow chhe.
- Retrieval result ma `unsupported`, `oversized`, `file_limit`, `total_size_limit`, ane `binary_or_invalid_text` mate alag counts hoy chhe.

GitHub recursive tree `truncated` hoy to service non-recursive directory traversal thi tree recover kare chhe. Jo ek directory nu non-recursive tree pan truncated hoy, to service partial repository ne chupchaap complete batavti nathi; te `SourceRetrievalError` aape chhe. Configured file/byte limits thi vadhu files skip thay chhe ane result ma tena alag counts aave chhe. GitHub blob request fail thay to ambiguous partial result return karvane badle retrieval fail thay chhe.

## 4. Multi-language parsing — Phase 4.2

**Main files:** `app/services/code_intelligence/parser.py`, `app/services/code_intelligence/parser_registry.py`

`parser_registry.py` extension parthi parser language shodhe chhe:

| Extensions | Parser language |
|---|---|
| `.py`, `.pyi` | Python |
| `.js`, `.jsx`, `.mjs`, `.cjs` | JavaScript |
| `.ts`, `.mts`, `.cts` | TypeScript |
| `.tsx` | TSX |

`parse_file(source, path)` path ni extension detect kare chhe ane registered parser call kare chhe. Unsupported extension hoy to `supported=False` ane error detail sathe result aape chhe. Parser call ma `TypeError`/`ValueError` ave to pan structured parse result return thay chhe.

`parser.py` Python, JavaScript, TypeScript ane TSX Tree-sitter grammar register kare chhe. `parse_source()` source string ne UTF-8 bytes ma badle chhe, parse tree banave chhe, `ERROR` athva missing nodes count kare chhe, ane `ParseResult` ma language, source bytes, root node, syntax error flag ane error count store kare chhe. Syntax error hoy te file parse tree vagar na thai jaye evu nathi; available tree mathi extraction/metrics kari shakay chhe ane error flag persist thay chhe.

## 5. Symbols ane imports extract karva — Phase 4.3

**Main file:** `app/services/code_intelligence/symbol_extractor.py`

`extract_symbols(parsed, source_path)` Tree-sitter tree ne traverse kari ne:

- Python function ane class shodhe chhe.
- JavaScript/TypeScript/TSX function declarations, methods, arrow functions, function expressions ane generator functions shodhe chhe.
- Class, interface, type alias ane enum jeva supported declaration nodes shodhe chhe.
- Python decorators, function parameters, annotations, default values, return annotation ane async status extract kare chhe.
- JavaScript/TypeScript parameters ane available type/default metadata extract kare chhe.
- Symbol nu source path, starting/ending line, signature, kind, qualified name ane parent name record kare chhe.
- Stable symbol ID mate source path, kind ane qualified name nu SHA-256 hash banave chhe.
- Import/export statement text ane source line number capture kare chhe.

Extraction result ma `symbols`, `imports`, syntax error flag ane syntax error count hoy chhe. JavaScript/TypeScript mate decorators Python jevi rite extract thata nathi; te empty list rahe chhe.

## 6. File ane function metrics — Phase 4.4

**Main file:** `app/services/code_intelligence/metrics.py`

`calculate_file_metrics(parsed, extraction, source_path)` file ane extracted function/method mate metrics taiyar kare chhe:

- Total, blank, comment ane code lines.
- Function/method count ane class/interface count.
- Darek matched function nu start/end line ane non-blank lines of code.
- Darek function ni cyclomatic complexity.
- Darek function ni maximum control-flow nesting depth.
- File-level average ane maximum cyclomatic complexity.
- Syntax error flag.

Complexity ni baseline darek function mate 1 chhe. Branching/control nodes jem ke `if`, loop, exception handler, conditional expression ane `case` complexity vadhare chhe. Python `and`/`or` ane JavaScript/TypeScript `&&`/`||` pan alag decision path tarike count thay chhe. Nested function ni decisions parent function ni complexity ma count na thay.

Comment-line counting supported Python/JavaScript/TypeScript/TSX comment prefixes par aadharit chhe. Aa pragmatic line-based estimate chhe, language compiler ni exact comment classification nathi. Arrow function expression body mate block body nathi, etle eni nesting depth 0 ane complexity baseline 1 rahe chhe.

## 7. Imports ne dependency graph ma badalva — Phase 4.5

**Main files:** `import_normalizer.py`, `dependency_resolver.py`, `dependency_graph.py`, `dependency_models.py`

Aa flow ma tran alag kaam thay chhe:

1. **Normalize:** `normalize_import()` Python imports ne Python AST thi parse kare chhe. JavaScript/TypeScript mate static import, re-export, dynamic `import()` ane `require()` statement mathi module path shodhe chhe. Third-party package imports repository file na hoy to resolve thata nathi.
2. **Resolve:** `resolve_import()` normalized module ne retrieve thayela repository paths sathe match kare chhe. Python mate `.py`, `.pyi`, package `__init__` ane relative import candidates try thay chhe. JavaScript/TypeScript mate relative path, common extensions ane `index.*` candidates try thay chhe. `.js`/`.jsx` specifier hoy to corresponding TS/TSX source candidate pan try thay chhe.
3. **Build graph:** `build_dependency_graph()` darek resolved import mate source file thi target file sudhi directed edge banave chhe. Resolve na thayela imports `unresolved_imports` ma source file sathe save thay chhe.

Graph helpers direct ane transitive dependencies/dependents calculate kare chhe. Transitive traversal visited set vapre chhe etle cyclic imports infinite loop nathi banavta. Current HTTP API file na **direct** dependencies ane direct dependents return kare chhe; graph helpers na transitive query mate alag API endpoint nathi.

## 8. Database persistence ane full indexing — Phase 4.6

**Main service:** `app/services/code_intelligence/indexing_service.py`

`index_repository(db, repository, access_token, ref=None, analysis_id=None)` full repository indexing orchestrate kare chhe:

1. Requested `ref` athva repository default branch pasand kare chhe; branch/ref na hoy to error aape chhe.
2. `analysis_id` aapyo hoy to te analysis record aa repository no chhe te validate kari status `running` kare chhe, start time/ref set kare chhe ane analysis fields reset kare chhe.
3. Repository nu `CodeIndexState` `running` kare chhe.
4. GitHub source retrieve kare chhe.
5. Parser-supported files parse kari symbol extraction ane metrics kare chhe.
6. Repository na imports mathi dependency graph banave chhe.
7. Pela na repository `CodeFile`, tena symbols ane dependencies delete kari navo full index insert kare chhe.
8. Unsupported/unparsed files pan `CodeFile` record tarike save thay chhe; emna metrics zero rahe chhe ane language retrieval no hint hoy chhe.
9. Parsed file mate SHA-256 content hash, Git blob SHA, metrics ane syntax-error flag save kare chhe.
10. Symbols ane resolved dependency edges ne nava file IDs sathe save kare chhe.
11. Commit SHA ane completed status `CodeIndexState` ma lakhay chhe.
12. Analysis job hoy to commit SHA, result summary, completion status ane timestamp pan save kare chhe.

Successful index data ane analysis success result ek final database commit ma save thay chhe. Failure thay to index transaction rollback thay chhe; pachhi `CodeIndexState` ane optional analysis record ne `failed`, error message ane completion timestamp sathe alag thi persist karvano prayatna thay chhe. Error log kari ne original exception caller/worker sudhi propagate thay chhe.

### Persist thata models

- **`CodeFile` (`code_files`):** repository, path, language, content hash, blob SHA, file-level metrics, syntax-error flag ane indexed/updated timestamps. Darek repository ma path unique chhe.
- **`CodeSymbol` (`code_symbols`):** file sathe linked symbol ID, kind, name, qualified name, signature, source range, decorators, parameters, return annotation, parent ane async flag.
- **`CodeDependency` (`code_dependencies`):** source file ID, target file ID, original import statement ane line number.
- **`CodeIndexState` (`code_index_states`):** repository nu current index status, indexed commit SHA, error ane start/completion time.
- **`RepositoryAnalysis` (`repository_analyses`):** ek queued/running/completed/failed analysis job; requested ref, indexed commit, JSON result summary, error ane lifecycle timestamps.

Analysis model mate migration `alembic/versions/d82eeef9bd42_add_repository_analysis_jobs.py` chhe. Indexing tables mate aa migration ni predecessor revision `092daa04c48a` chhe.

### Incremental indexing vishe

Vartaman `index_repository()` **full replacement** kare chhe: repository na existing indexed files, symbols ane dependencies delete kari ne navo index banave chhe. Commit SHA track thay chhe, pan changed files j update kare te incremental re-indexing haju aa service ma implement thayeli nathi.

## 9. Index data mate API endpoints — Phase 4.7

Router prefix `/api/v1/code_intelligence` chhe. Aa routes authenticated user ni repository ownership verify kare chhe.

| Method ane path | Shu kare chhe |
|---|---|
| `GET /repositories/{repository_id}/sources?ref=...` | GitHub mathi source retrieve kari metadata aape chhe; complete source-code content response ma nathi. |
| `POST /repositories/{repository_id}/index` | Indexing service sidhi API request ma chalave chhe. |
| `GET /repositories/{repository_id}/index/status` | Index status, indexed commit, file/symbol/dependency counts ane error aape chhe. Index nathi to `not_indexed` aape chhe. |
| `GET /repositories/{repository_id}/index/files?page=1&per_page=20&language=python` | Paginated indexed files; language optional filter chhe. |
| `GET /repositories/{repository_id}/index/files/{file_id}` | File metadata, metrics, symbol count ane indexed timestamp aape chhe. |
| `GET /repositories/{repository_id}/index/files/{file_id}/symbols?page=1&per_page=50&kind=function&search=...` | File na symbols paginate kare chhe ane kind/name filter aape chhe. |
| `GET /repositories/{repository_id}/index/symbols/search?search=...` | Repository bhar symbol-name search; kind, language ane pagination filters support kare chhe. |
| `GET /repositories/{repository_id}/index/files/{file_id}/dependencies` | File je repository files ne direct import kare chhe te aape chhe. |
| `GET /repositories/{repository_id}/index/files/{file_id}/dependents` | Aa file ne direct import karta files aape chhe. |

Pagination endpoints `page`, `per_page`, `total` ane `total_pages` jevi metadata aape chhe. File list ma metrics samel chhe; symbol search ma file path ane line range pan samel chhe.

## 10. Background analysis job — Phase 4.8

### Job model ane migration — Step 4.8.1

`app/models/repository_analysis.py` na `RepositoryAnalysis` model ma integer analysis ID, repository ID, requested ref, status, indexed commit SHA, result summary, error message ane created/started/completed/updated timestamps hoy chhe. Database constraint status ne `queued`, `running`, `completed`, `failed` sudhi maryadit kare chhe.

### Analysis start endpoint — Step 4.8.3

`POST /api/v1/code_intelligence/repositories/{repository_id}/analyses`:

- User authentication ane repository ownership check kare chhe.
- Request body ma optional `ref` le chhe; na aapyo hoy to default branch vapre chhe.
- E j repository/ref mate `queued` athva `running` analysis hoy to duplicate banavvane badle existing active analysis ID/status return kare chhe.
- Navo `queued` analysis record commit kare chhe.
- Celery ne fakta `analysis.id` mokle chhe, GitHub token nahi.
- Queueing fail thay to job ne `failed` karvano prayatna kari `503` response aape chhe.
- Job accept thay to HTTP `202` sathe analysis ID ane initial `queued` status aape chhe.

### Worker — Step 4.8.4

`app/workers/tasks.py` nu `run_repository_analysis(analysis_id)`:

- Analysis record load kare chhe; record na male to error aape chhe.
- Pela thi `completed` hoy to stored result return kare chhe, etle duplicate delivery par completed analysis fari chalavatu nathi.
- Analysis mathi repository ID shodhe chhe, pachhi repository owner nu GitHub OAuth account/token database mathi load kare chhe.
- `asyncio.run()` vapri `index_repository()` chalave chhe. Worker ne job ID male chhe; repository ID analysis record mathi shodhay chhe.
- Temporary failure mate maximum 3 Celery retries kare chhe. Retryable errors ma database operational error, HTTP timeout/network error, GitHub 429/500/502/503/504 ane rate-limit 403 samel chhe. Delay exponential chhe: 2, 4, 8 seconds.
- Retryable nathi athva retries puri thai hoy to analysis ne `failed` kari error ane completion time save kare chhe.

### Analysis status endpoint — Step 4.8.5

`GET /api/v1/code_intelligence/repositories/{repository_id}/analyses/{analysis_id}` ownership ane analysis-to-repository sambandh check kari status, timestamps, requested ref, indexed commit, `result_summary` ane `error_message` aape chhe.

Alag `/analyses/{analysis_id}/results` endpoint vartaman code ma nathi. Completed result summary status endpoint na `result_summary` field ma mali shake chhe. Files, symbols ane dependencies mate uparna persisted index endpoints vapray chhe.

## 11. Result summary ma shu hoy chhe?

Successful indexing result summary ma aa data hoy chhe:

- `repository_id`, repository full name, requested ref ane resolved `commit_sha`
- `retrieved_file_count`: retrieval e return kareli files ni sankhya
- `parsed_file_count`: parser-supported ane parse result male te files ni sankhya
- `unsupported_or_unparsed_file_count`
- `symbol_count`, `dependency_count`, `unresolved_import_count`
- Retrieval na `skipped` reason counts
- Final `status: completed`

Unresolved import text graph build darmiyan capture thay chhe, ane summary ma teni total count aave chhe. Vartaman `CodeDependency` table ma fakta repository file sathe successfully resolve thayela edges persist thay chhe.

## 12. Tests ane vartaman coverage

`tests/` ma source retrieval, parser, parser registry, symbol extraction, metrics, import normalization, dependency models/resolution/graph ane GitHub client/webhook mate tests chhe. Udaharan tarike:

- `test_source_service.py`: source filters, limits ane text/binary handling.
- `test_parser.py`, `test_parser_registry.py`: parse ane extension/language routing.
- `test_symbol_extractor.py`: extracted symbols/imports/locations.
- `test_code_metrics.py`: line metrics, complexity, nesting ane edge cases.
- `test_dependency_graph.py`, `test_dependency_graph_integration.py`: direct/transitive graph, unresolved imports ane cycles sathe traversal.

Current test file list ma dedicated `test_code_indexing.py`, `test_incremental_indexing.py`, analysis API/worker tests athva complete start-to-finish analysis workflow test dekhata nathi. Etle database transaction, ownership isolation, Celery enqueue/retry ane end-to-end polling flow mate aa integration tests future ma add karva yogya chhe.

## 13. Vartaman scope ane jaanva jevi maryadao

- Retrieval allowlist parser support karta vadhu languages/extension dharave chhe. Haal Tree-sitter symbol/metrics pipeline fakta Python, JavaScript, TypeScript ane TSX parse kare chhe. Bija allowed extensions index thai shake chhe, pan unparsed metadata file tarike; temna metrics zero rahe chhe.
- Source endpoint file content return kartu nathi; te file metadata ane retrieval counts aape chhe.
- Direct `POST /index` endpoint synchronous indexing kare chhe; lambi indexing mate analysis/Celery endpoint upyog karo.
- Indexing incremental nathi; darek safal run repository no persisted index full replace kare chhe.
- Analysis status endpoint result summary pan aape chhe; alag analysis-results endpoint nathi.
- Dependency HTTP endpoints direct edges sudhi maryadit chhe; transitive traversal helpers service layer ma chhe.
- Cyclomatic complexity ane comment count Tree-sitter node types/prefix par aadharit estimates chhe; darek language construct mate exact industry-tool equivalent hovani guarantee nathi.
- GitHub tree truncated hoy to retrieval fail thay chhe, kem ke haal recursive tree ne non-recursive paginated traversal thi complete karvani fallback nathi.

## 14. End-to-end udaharan

1. Client `POST /api/v1/code_intelligence/repositories/42/analyses` request kare chhe; optional JSON body: `{"ref": "main"}`.
2. API ownership validate kari `queued` status ane `analysis_id` return kare chhe.
3. Celery worker analysis ID thi job/repository/token load kari indexing chalave chhe.
4. Indexing safal thay to job `completed`, commit SHA ane result summary save kare chhe; fail thay to status/error save thay chhe.
5. Client `GET /api/v1/code_intelligence/repositories/42/analyses/{analysis_id}` poll kare chhe.
6. `completed` hoy to response na `result_summary` mathi counts/commit joi shake chhe.
7. Indexed files, symbols ane dependencies mate `index/status`, `index/files`, symbol search ane dependency routes call kare chhe.

## 15. Mukhya files

- `app/api/v1/code_intelligence.py` — source/index/status/files/symbol/dependency/analysis API routes.
- `app/services/code_intelligence/source_service.py` — GitHub repository files retrieval ane filtering.
- `app/services/code_intelligence/parser.py` — Tree-sitter parse layer.
- `app/services/code_intelligence/parser_registry.py` — extension-to-language mapping.
- `app/services/code_intelligence/symbol_extractor.py` — symbols/imports extraction.
- `app/services/code_intelligence/metrics.py` — file/function metrics.
- `app/services/code_intelligence/import_normalizer.py` — import statement normalization.
- `app/services/code_intelligence/dependency_resolver.py` — import-to-repository-file resolution.
- `app/services/code_intelligence/dependency_graph.py` — graph creation/traversal.
- `app/services/code_intelligence/indexing_service.py` — orchestration ane database persistence.
- `app/workers/tasks.py` — Celery background analysis task ane retry handling.
- `app/models/repository_analysis.py` — analysis lifecycle database model.
- `alembic/versions/d82eeef9bd42_add_repository_analysis_jobs.py` — analysis table migration.
- `tests/` — Phase 4 na service-level tests.
