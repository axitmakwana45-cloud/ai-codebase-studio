# Phase 5 Implementation Report — RAG & Semantic Code Search

Aa report repository ma hajar Phase 5 code na audit par aadharit chhe. Te RAG system nu architecture, data flow, darek major function/service ni responsibility, API usage, test coverage ane haju baki integration work samjave chhe. Koi feature roadmap ma lakhayeli hoy pan current request path ma wire na hoy to tene implemented kehvane badle alag darshavyu chhe.

## 1. Phase 5 no hetu

Repository na source code mathi syntax-aware chunks banavi, darek chunk mate embedding generate kari, PostgreSQL ane Qdrant ma search kari shakay tevi representation rakhvi. User natural-language question puche tyare keyword ane semantic results combine kari, relevant code ne rerank kari, pachhi LLM mate bounded context sathe file/line citations return karva.

**Expected deliverable:** repository-aware retrieval API je source code na relevant snippets, file paths ane line numbers return kare.

## 2. Current implementation ni short summary

- Code chunks PostgreSQL ma source of truth tarike store thay chhe.
- Local `Qwen/Qwen3-Embedding-0.6B` model 1024-dimensional normalized embeddings banave chhe.
- Qdrant vector search ane payload filtering mate vapray chhe.
- PostgreSQL full-text search lexical retrieval aape chhe; aa implementation true BM25 nathi.
- Hybrid ranking Reciprocal Rank Fusion (RRF) vapre chhe.
- Cross-encoder candidates ne rerank kare chhe.
- Context builder 8 chunks ane 30,000 characters ni default maryada sathe file/line source citations banave chhe.
- `POST /api/v1/rag/retrieve` retrieval pipeline ne expose kare chhe.
- **Indexing ane vector sync alag operations chhe:** current repository-index worker chunks persist kare chhe, pan embeddings generate kari Qdrant ma mukto nathi. Tena mate `/sync-vectors` endpoint alagthi call karvo pade chhe.
- `services/rag/ingestion.py` ma incremental ingestion pan chhe, pan current API/Celery indexing path `services/code_intelligence/indexing_service.py` nu full-replacement indexing vapre chhe.

## 3. Architecture ane end-to-end workflow

```text
GitHub repository
       |
       v
Authenticated index request -> Celery analysis task
       |
       v
GitHub source retrieval -> parser -> symbols/metrics/dependencies
       |
       v
Syntax-aware chunking -> CodeChunk rows in PostgreSQL
       |
       |  Separate authenticated call: /repositories/{id}/sync-vectors
       v
Local embedding model -> vectors + searchable payload -> Qdrant

Question -> /rag/retrieve
       |
       +--> PostgreSQL full-text keyword search
       +--> Query embedding -> repository-filtered Qdrant search
                    |
                    v
               RRF hybrid fusion
                    |
                    v
          Load chunk content from PostgreSQL
                    |
                    v
          Deduplicate -> cross-encoder rerank
                    |
                    v
       Bounded context + source/file/line references
```

### 3.1 Indexing and chunk creation

1. Authenticated user repository index request kare chhe.
2. API check kare chhe ke repository logged-in user ni chhe; worker sambandhit GitHub OAuth access token load kare chhe.
3. GitHub source service requested ref/default branch mathi supported repository files retrieve kare chhe.
4. Parser registry source file ne supported Tree-sitter grammar thi parse kare chhe.
5. Symbol extractor ane metrics/dependency services Phase 4 nu code intelligence data banave chhe.
6. `chunk_source()` function syntax tree ane extracted symbols mathi function/class/module candidates banave chhe.
7. `persist_code_chunks()` candidates ne `CodeChunk` rows tarike PostgreSQL ma save kare chhe. Aa rows ni embedding ane vector sync status initially pending hoy chhe.
8. Current index operation aa point par complete thay chhe; Qdrant sync automatically invoke thato nathi.

### 3.2 Embedding ane Qdrant sync

1. `POST /api/v1/repositories/{repository_id}/sync-vectors` request repository ownership validate kare chhe.
2. `CodeVectorSyncService` repository na pending/failed chunks mathi ek batch (default 32) load kare chhe.
3. Local embedding provider chunk content mate vector banave chhe; vector count ane dimensions verify thay chhe.
4. Chunk ni embedding model/dimension/status metadata PostgreSQL ma update thay chhe.
5. Payload builder file path, language, symbol, line range, commit, repository ID vagere metadata banave chhe.
6. Qdrant `upsert` deterministic chunk UUID ne point ID tarike vapre chhe; upsert safal thay pachhi sync status `synced` thay chhe.
7. Batch response ma processed/succeeded/failed ni sankhya male chhe. Haju pending chunks hoy to endpoint fari call karvo pade.

### 3.3 Retrieval request

1. `/api/v1/rag/retrieve` authenticated user ni repository access validate kare chhe ane blank query reject kare chhe.
2. `RetrievalPipeline` `2 * top_k` candidates mate hybrid search kare chhe.
3. PostgreSQL keyword search `tsvector`/`plainto_tsquery`/`ts_rank_cd` use kare chhe; semantic search query embedding banavi Qdrant ma `repository_id` filter sathe search kare chhe.
4. RRF raw score mix karvani jagyae banne result sets na ranks fuse kare chhe.
5. Hybrid results na code bodies PostgreSQL `CodeChunk` rows mathi load thay chhe.
6. Duplicate content kadhi ne cross-encoder query/content pair score kare chhe; top `top_k` candidates bache chhe.
7. Context builder chunks ne `[Source: source_N]`, file path ane line range sathe format kari `ContextBuildResponse` return kare chhe.

## 4. Step-by-step status ane main files

| Step | Scope | Current status | Main files / notes |
|---|---|---|---|
| 5.0 | Phase 4 audit ane integration contract | Complete | Existing Phase 4 code intelligence source retrieval, parser, symbols, metrics ane dependency data RAG indexing mate reuse thay chhe. |
| 5.1 | RAG schema ane database design | Implemented | `app/models/code_chunk.py`, `app/schemas/rag.py`; chunk identity/content, line range, metadata, hash, embedding/vector status fields maujood chhe. |
| 5.2 | Repository ingestion pipeline | Partially wired | `app/services/rag/ingestion.py` incremental add/modify/delete flow aape chhe; current worker `app/services/code_intelligence/indexing_service.py` no full-replacement indexing path vapre chhe. |
| 5.3 | Syntax-aware chunking | Implemented, supported grammars sudhi | `app/services/rag/chunking.py`; Python/JavaScript/TypeScript/TSX function/class/interface/type chunks ane module-level chunks. |
| 5.4 | Embeddings | Implemented | `app/services/rag/embeddings/base.py`, `local.py`; local Qwen model, normalized vectors, configured batch size ane dimension validation. |
| 5.5 | Qdrant integration | Implemented in RAG service layer | `app/services/rag/qdrant.py`, `qdrant_payload.py`, `vector_sync.py`; `docker-compose.yml` Qdrant service chalave chhe. User-specified `app/integrations/qdrant.py` path hajar nathi; current adapter `services/rag/qdrant.py` chhe. |
| 5.6 | BM25 ane semantic/hybrid search | Partially implemented | `keyword_search.py`, `semantic_search.py`, `hybrid_search.py`. Keyword path PostgreSQL `ts_rank_cd` chhe, true BM25/sparse encoder nathi. RRF fusion implemented chhe. |
| 5.7 | Reranking | Implemented | `app/services/rag/reranker.py`; SentenceTransformers CrossEncoder default `cross-encoder/ms-marco-MiniLM-L-6-v2`. |
| 5.8 | Context ane source references | Implemented | `app/services/rag/context_builder.py`; source IDs, commit, file, line, language ane symbol metadata return kare chhe. |
| 5.9 | RAG API | Implemented | `app/api/v1/rag.py`; `POST /api/v1/rag/retrieve`. Vector sync mate alag route `app/api/v1/vector_sync.py` ma chhe. |
| 5.10 | Evaluation/testing | Test foundation implemented; production evaluation incomplete | `tests/rag/` ma unit/integration tests; `tests/rag/evaluation/` ma synthetic dataset ane IR metrics. Actual repository na live retrieval results mate end-to-end benchmark/result report code ma nathi. |

## 5. Chunking design ni vigat

**Main file:** `app/services/rag/chunking.py`

- Tree-sitter AST node types mathi function-like ane class-like declarations shodhvama aave chhe. Symbol extractor nu name/kind/qualified name/line range metadata sathe candidate joday chhe.
- Function/method nu source text alag chunk bane chhe.
- Class/interface mate class outline banavay chhe: header ane direct non-method members/property j rahe; methods alag chunks bane chhe. Aa thi class chunk ma method body fari duplicate thati nathi.
- Imports, constants ane anya top-level statements mate alag `module` chunk banavay chhe, etle function/class hoy to pan module-level code gumatu nathi.
- Candidate size `TARGET_TOKENS=400`, `MAX_TOKENS=700`, `MIN_TOKEN=50`, `OVERLAP_TOKENS=50` constants thi guide thay chhe. Actual oversize splitting target/overlap based line-wise chhe, jethi source readable rahe ane approximate source line references preserve thay.
- Token count regex estimate chhe, embedding model nu exact tokenizer nathi. `MIN_TOKEN` constant hova chhata current chunk creation flow ma nano chunk filter tarike vaprato nathi.
- Chunk keys source path, chunk type, qualified name ane chunk index mathi SHA-256 thi deterministic banavay chhe; content hash alagthi calculate thay chhe.
- Metadata ma language, syntax-error flag, async status ane parent symbol jevi mahiti store thay chhe.

## 6. Database ane Qdrant data model

### PostgreSQL — canonical source of truth

`CodeChunk` record ma aa fields chhe:

- UUID `id`, `code_file_id`, unique-per-file `chunk_key`
- `chunk_type`, optional `symbol_name`/`qualified_name`
- actual `content`, `start_line`, `end_line`, `chunk_index`
- `content_hash`, approximate `token_count`, JSON `chunk_metadata`
- `commit_sha`
- `embedding_model`, `embedding_dimension`
- `embedding_status`, `vector_sync_status`, `last_error`
- created/updated timestamps

Model constraints valid line numbers, nonnegative token count, positive embedding dimension ane same file ma duplicate chunk keys roke chhe.

### Qdrant — vector search ane payload

- Collection name default `code_chunks_v1`.
- Vector dimension default 1024; cosine distance.
- Collection ensure vakhte dimensions/distance verify thay chhe ane repository/file IDs, language, chunk type, file path ane `search_text` par payload indexes banavay chhe.
- Point ID PostgreSQL chunk UUID jevo j chhe.
- Payload ma `repository_id`, `code_file_id`, `file_path`, `language`, chunk/symbol info, line range, content hash, commit SHA, embedding model ane `search_text` hoy chhe.
- `search_text` ma file path, language, chunk type, symbol identifiers ane code content concatenate thay chhe.
- Semantic retrieval actual code body PostgreSQL mathi load kare chhe; Qdrant payload ma snippet ne primary source tarike vapratu nathi.

## 7. Search, hybrid fusion ane reranking

### Lexical search

`KeywordSearchService.search()` repository na `CodeChunk` content par PostgreSQL `to_tsvector("simple", ...)` ane `plainto_tsquery("simple", ...)` lagave chhe; `ts_rank_cd` thi rank kari top results return kare chhe. Source code ma service potane pan spasht rite "not true BM25" kahe chhe. Dedicated BM25 implementation, `sparse_encoder.py` athva Qdrant sparse vector indexing current tree ma nathi.

### Semantic search

`SemanticSearchService.search()`:

- query empty/invalid repository ID/limit/score threshold validate kare chhe;
- Qdrant collection ensure kare chhe;
- query embedding banavi dimension check kare chhe;
- `repository_id` par Qdrant filter lagave chhe;
- returned payload fari repository ID sathe defensively check kari `SemanticSearchResult` banave chhe.

### Hybrid RRF

`HybridSearchService.search()` PostgreSQL ane Qdrant banne result lists melave chhe. Default RRF constant `k=60` sathe darek source ma rank `r` mate `1 / (k + r)` add kari combined list banave chhe. Aa lexical score ane cosine score na alag scale ne direct add karvanu tale chhe. Result ma keyword/semantic ranks ane source metadata bache chhe.

### Reranking

`RerankerService` candidate code content sathe query pair banavi `CrossEncoder.predict()` call kare chhe, duplicate chunk IDs skip kare chhe, output scores validate kare chhe ane descending score pramane top results return kare chhe. API `get_reranker()` ma `lru_cache(maxsize=1)` thi model instance reuse thay chhe.

## 8. Context assembly ane API response

**Request:** `RAGRetrieveRequest`

- `repository_id > 0`
- non-empty `query`, maximum 2000 characters
- `top_k` default 8, range 1–30

**Response:** `ContextBuildResponse`

- `context`: LLM mate formatted code context
- `sources`: darek chunk mate `source_id`, chunk UUID, file path, language, symbol/qualified name, start/end line, reranker score ane commit SHA
- `chunks_included`
- `context_truncated`

Default `ContextBuilder` maximum 8 chunks ane 30,000 characters rakhe chhe. Darek context section ma source label, file ane line range hoy chhe. Limit cross thay to partial chunk nathi add thato; context truncated flag set thay chhe. Tethi request `top_k` 8 karta vadhu hoy to pan default context ma vadhu ma vadhu 8 chunks aavi shake.

**Endpoint:** `POST /api/v1/rag/retrieve`

- Authenticated user jaruri.
- Repository ownership check na male to 404.
- Blank query mate 422.
- Pipeline validation `ValueError` ne 422 ma map kare chhe.
- Request nu semantic Qdrant client `finally` block ma close thay chhe.

**Vector sync endpoint:** `POST /api/v1/repositories/{repository_id}/sync-vectors`

- Authenticated owner j access kari shake.
- Batch size default 32, allowed 1–128.
- Ek request ma ek batch sync kare chhe; pending chunks baki hoy to fari call jaruri.

## 9. Indexing ane integration ni vartaman sthiti

Current indexing API/Celery flow:

1. `/api/v1/code_intelligence/repositories/{repository_id}/index` analysis job queue kare chhe.
2. `run_repository_analysis` worker `index_repository()` call kare chhe.
3. `index_repository()` GitHub source retrieve kare chhe, parse/symbol/metrics/dependency calculate kare chhe, old repository index rows delete kari new file/symbol/chunk/dependency rows insert kare chhe.
4. Index result summary ane status `RepositoryAnalysis` ane `CodeIndexState` ma save thay chhe.
5. Aa function vector sync call nathi karto; index complete thavu ane Qdrant search-ready thavu alag status/operation chhe.

`app/services/rag/ingestion.py` incremental behavior implement kare chhe: content hash thi unchanged files preserve kare chhe; modified file na symbols/chunks replace kare chhe; deleted files remove kare chhe; dependency graph refresh kare chhe. Pan current worker/API path aa `ingest_repository()` function ne invoke karto nathi; source search ma function definition jova male chhe, current production route no call site nathi. Aa be indexing paths ni ownership/operational contract aa phase ma unify karvani baki chhe.

Incremental ingestion ke full reindex daramyan SQL chunk delete thay tyare Qdrant vectors ne sync rite cleanup karva current indexing path ma `CodeVectorDeleteService` call nathi. Vector delete helper maujood chhe, pan indexing/deletion workflow sathe wire thayelo nathi; stale Qdrant point risk chhe, khas kari ne full replacement ma nava UUIDs generate thay tyare.

## 10. Configuration ane local services

`app/core/settings.py` ma mukhya defaults:

| Setting | Default / role |
|---|---|
| `EMBEDDING_MODEL` | `Qwen/Qwen3-Embedding-0.6B` |
| `EMBEDDING_DIMENSIONS` | `1024` |
| `EMBEDDING_BATCH_SIZE` | `32` |
| `EMBEDDING_DEVICE` | Optional; SentenceTransformer device select kare |
| `QDRANT_URL` | `http://localhost:6333` |
| `QDRANT_API_KEY` | Optional |
| `QDRANT_COLLECTION_NAME` | `code_chunks_v1` |
| `QDRANT_TIMEOUT` | `30` seconds |

`docker-compose.yml` Qdrant container ne localhost port 6333/6334 par expose kare chhe ane `qdrant_storage` volume use kare chhe. Local setup ma pehla application ni required environment settings configure kari Qdrant start karvo, pachhi database migrations/application ane Celery worker chalavva. Local embedding model first use par Hugging Face mathi download thay chhe; production network/cache/device requirements alagthi set karva.

## 11. Test ane evaluation coverage

`tests/rag/` ma chunking, chunk persistence/incremental chunking, schema, deduplication, embedding provider, keyword search, semantic search, Qdrant payload/integration, hybrid search, reranker, context builder, retrieval pipeline, validation ane evaluation mate tests hajar chhe.

`tests/rag/evaluation/` ma:

- synthetic code chunks ane 5 hand-labeled queries;
- Precision@K, Recall@K, Hit Rate@K, MRR ane NDCG@K metrics;
- K values 1, 3, 5, 10 mate macro-average summary;
- sync/async retriever accept karto generic evaluation runner.

Aa evaluation framework retrieval metrics calculate kari shake chhe, pan default dataset chhoto ane synthetic chhe. Live repository index par keyword-only, semantic-only, hybrid, hybrid-plus-reranker ni comparative run/report hajar implementation ma wired nathi. `test_qdrant_integration.py` real Qdrant ane local embedding model lifecycle test kare chhe; aa external service/model availability par nirbhar chhe. Aa report banavva mate test suite execute kari nathi.

## 12. Baki kaam / recommended completion before calling Phase 5 production-ready

1. **Index -> vector sync orchestration:** indexing job complete pachhi pending chunks ne worker thi batch sync karavo, athva API ma index/vector status alag-alag clearly expose karvo. Haju manual second endpoint call jaruri chhe.
2. **Incremental/full indexing contract:** `ingestion.py` incremental path ne worker/API ma wire karvo athva unused duplicate path retire/document karvo.
3. **Vector lifecycle cleanup:** file/repository reindex/delete transaction pachhi old Qdrant IDs safely delete karva; retryable reconciliation job ane periodic consistency check umervi.
4. **True BM25/sparse retrieval:** Phase requirement mujab actual BM25 (athva documented equivalent) ane sparse encoder implement karvo. Vartaman `ts_rank_cd` ne BM25 tarike label na karvo.
5. **Production evaluation:** representative repositories/questions mate relevance judgments banavi per-stage metrics report karva; no-result, stale-vector ane latency cases samel karva.
6. **Async/heavy model execution:** embedding ane cross-encoder inference request latency ane concurrency mate benchmark karvi; model load/cache/device settings operationally verify karvi.
7. **Operational visibility:** embedding/vector-sync fail rows, retry counts, index-vs-vector status ane stale vector counts API/log/metrics ma observable karva.
8. **Dedicated Qdrant integration module:** architecture ma `app/integrations/qdrant.py` expectation hoy to current `services/rag/qdrant.py` adapter ne te layer ma move karvo ke architecture document ne actual layout sathe align karvo.

## 13. Phase completion conclusion

Phase 5 na core retrieval building blocks — syntax-aware chunking, local embeddings, Qdrant adapter, PostgreSQL lexical retrieval, vector semantic search, RRF hybrid fusion, reranking, source-aware context assembly ane authenticated retrieval API — codebase ma hajar chhe.

Deliverable ne operational end-to-end kehva mate index pachi Qdrant sync automatic/worker-driven hovu, stale vector cleanup guaranteed hovu, ane hybrid keyword path requirement mujab BM25/sparse retrieval sathe align hovu jaruri chhe. Etle code-level retrieval foundation implemented chhe, pan integration/evaluation gaps solve thay tya sudhi Phase 5 ne **partially complete / production hardening baki** tarike report karvu yogya chhe.
