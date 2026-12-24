# Phase 6.2 — Repository-aware Chat અને Conversational Memory

આ report હાલના codebase માં રહેલા code, database models, API routes અને focused tests પર આધારિત છે. હેતુ: દરેક component શું કરે છે, components કેવી રીતે જોડાય છે અને user નો પ્રશ્ન API થી answer સુધી કેવી રીતે પહોંચે છે તે સરળ ભાષામાં સમજાવવું.

## 1. ટૂંકમાં શું બનાવાયું છે?

Phase 6.2 માટેનું મુખ્ય conversational Q&A flow codebase માં implement અને API સાથે જોડાયેલું છે:

- PostgreSQL માં user/repository સાથે જોડાયેલી conversations અને messages persist થાય છે.
- દરેક service conversation તથા repository ownership ચકાસે છે.
- Message history વાંચી short-term memory અને follow-up retrieval query બને છે.
- Phase 5 ના hybrid RAG retrieval, reranking અને source-aware context નો ફરી ઉપયોગ થાય છે.
- Context તથા memory ને estimated token budget માં ગોઠવી grounded prompt બને છે.
- User માટે configure કરેલા AI provider/model મારફતે જવાબ લેવાય છે.
- Answer ની citations validate કરી, provider/model, usage અને sources સાથે જવાબ persist થાય છે.
- Authenticated API દ્વારા conversation lifecycle, history અને ask operation ઉપલબ્ધ છે.

**એક મહત્વની શરત:** repository પહેલાં સફળતાપૂર્વક index થયેલી હોવી જરૂરી છે. Index ન હોય અથવા index job ચાલુ હોય તો retrieval આગળ નહીં વધે.

**Overall સ્થિતિ:** core Phase 6.2 flow implement છે. પરંતુ strict indexed-revision filtering default થી ચાલુ નથી અને unindexed/index-busy errors માટે API નું સ્પષ્ટ HTTP mapping સુધારવા/ચકાસવા જેવું છે. તેથી તેને **મોટાભાગે implement, production hardening બાકી** કહેવું વધુ સાચું છે.

## 2. સરળ ભાષામાં components શું છે?

| Component | સરળ અર્થ | ક્યારે/શા માટે વપરાય છે |
|---|---|---|
| Conversation Service | Chat room નું મેનેજમેન્ટ | Chat બનાવવી, શોધવી, list/rename/archive/restore/delete કરવી અને owner ચકાસવો |
| Message Service | Chat room માં લખાયેલા message નો record | User/assistant message સાચવવો, history page પ્રમાણે વાંચવી, તાજેતરના messages કાઢવા |
| Short-Term Memory | LLM ને આપવાની ટૂંકી chat યાદ | Follow-up પ્રશ્ન સમજવા માટે છેલ્લી જરૂરી વાતો પસંદ કરવી |
| Retrieval Query Builder | Code search માટે પ્રશ્નને વિસ્તૃત કરવો | હાલના પ્રશ્ન સાથે અગાઉના સંબંધિત user પ્રશ્નો ઉમેરવા |
| Agent Retrieval Service | Chat અને Phase 5 RAG વચ્ચેનો connector | Authorized conversation માંથી repository પસંદ કરી indexed code શોધવો |
| Agent Context Builder | Code + chat memory માટે budget manager | કઈ માહિતી prompt માં જશે તે token limit મુજબ પસંદ કરવું |
| Q&A Prompt Builder | LLM માટે સૂચના અને input તૈયાર કરનાર | System rules, memory, code snippets, source manifest અને user question જોડવા |
| LLM Gateway | Configured AI provider સુધીનું નિયંત્રિત દરવાજું | User નું saved provider/model/key વાપરી જવાબ generate કરવો |
| Source Reference Validator | Citation checker | જવાબના `[source_N]` IDs ખરેખર આ request માં મળેલા sources છે કે નહીં તે ચકાસવું |
| Codebase Q&A Service | આખા ask flow નો orchestrator | ઉપરના બધા steps યોગ્ય ક્રમમાં ચલાવી જવાબ save અને return કરવો |
| Agent Chat API | Frontend/backend entry point | Authentication, input/output schema, HTTP status અને transaction સંભાળવી |

અહીં Conversation Service અને Message Service DB transaction પોતે commit નથી કરતા. API transaction સંભાળે છે; એટલે એક operation ક્યારે commit/rollback કરવો તેનો એક જ નિયંત્રિત owner રહે છે.

## 3. Data ક્યાં સાચવાય છે?

### `agent_conversations`

`AgentConversation` માં:

- `id`: conversation UUID
- `user_id`: conversation નો માલિક
- `repository_id`: chat કયા repository વિશે છે
- `title`: UI માં દેખાતું નામ
- `status`: `active` અથવા `archived`
- `created_at`, `updated_at`: બનાવ્યા/છેલ્લે બદલાયા તે સમય

Conversation નો repository અને user foreign key દ્વારા જોડાય છે. Conversation delete થાય ત્યારે messages cascade-delete થાય છે. Active/queued agent task હોય તો conversation delete અટકાવવામાં આવે છે; terminal tasks રહે છે પણ તેમનું conversation link null થાય છે.

### `agent_messages`

`AgentMessage` માં:

- `id`, `conversation_id`
- `role`: `system`, `user`, `assistant`, અથવા `tool`
- `content`: message નું લખાણ
- `message_metadata`: optional JSON; assistant answer માટે provider, model, token usage, citations, revision અને context માહિતી
- `created_at`

Conversation અને message માટે DB constraints, foreign keys અને lookup/order માટે indexes છે. આ models અને migration [agent_conversation.py](./app/models/agent_conversation.py), [agent_message.py](./app/models/agent_message.py), અને [770058bd8fea_add_agent_conversation_and_message_.py](./alembic/versions/770058bd8fea_add_agent_conversation_and_message_.py) માં છે.

## 4. End-to-end workflow: user પ્રશ્ન પૂછે ત્યારે

```text
Frontend
  |
  | POST /api/v1/agent/conversations/{conversation_id}/ask
  v
Agent Chat API
  |-- authentication + request schema
  |-- transaction શરૂ
  v
AgentQAService
  |-- conversation ownership/status ચકાસે
  |-- user message DB માં ઉમેરે
  v
AgentRetrievalService
  |-- conversation નો repository_id મેળવે
  |-- repository indexed છે અને job complete છે તે ચકાસે
  |-- ShortTermMemoryService: તાજેતરની chat યાદ મેળવે
  |-- RetrievalQueryBuilder: follow-up search query બનાવે
  |-- Phase 5 RetrievalPipeline ચલાવે
  |      keyword + semantic -> hybrid ranking -> reranking -> source context
  v
AgentContextBuilder
  |-- question + code + memory ને token budget માં ગોઠવે
  v
QAPromptBuilder
  |-- system rules + prior chat + JSON code/source manifest + હાલનો પ્રશ્ન
  v
LLMGateway
  |-- user નું saved provider/model/key વાપરે
  v
AgentQAService
  |-- answer validate
  |-- citations source manifest સામે validate
  |-- assistant message + metadata persist કરે
  v
AgentChatResponseMapper -> API response -> transaction commit -> Frontend
```

જો આ દરમિયાન validation, provider, retrieval, citation અથવા DB write નિષ્ફળ જાય, તો API transaction rollback કરે છે. તેથી અપૂર્ણ “success” response આપવાને બદલે operation નિષ્ફળ થાય છે. Q&A service પોતે outer transaction commit કરતી નથી.

## 5. Step પ્રમાણે implementation અને તેનો ઉપયોગ

### Step 6.2.1 — Conversation Service

**ફાઇલ:** [conversation_service.py](./app/services/agent/conversation_service.py)

આ service conversation ની lifecycle અને authorization સંભાળે છે:

- Owned repository માટે નવી active conversation બનાવે છે.
- User ની conversation fetch કરે છે અને repository owner પણ એ user જ છે તેની પુષ્ટિ કરે છે.
- Repository પ્રમાણે conversation list કરે છે; status filter અને pagination આપે છે.
- Title rename, archive, restore અને permanent delete કરે છે.
- Archived chat ને વાંચી શકાય તેવી રાખે છે, પરંતુ તેમાં નવા messages ઉમેરવા દેતી નથી.
- Archive/restore idempotent છે: એ જ action ફરી કરવાથી અયોગ્ય duplicate state નથી થતી.
- Active tasks (`queued`/`running`) હોય તો delete reject કરે છે.

**Cross-user protection:** conversation lookup માં `conversation.user_id` અને જોડાયેલા `repository.user_id` બન્ને current user સાથે match થવા જરૂરી છે. અન્ય user ની conversation માટે “not found” મળે છે; માલિકી વિશે અનાવશ્યક માહિતી ખુલતી નથી.

### Step 6.2.2 — Message History Service

**ફાઇલ:** [message_service.py](./app/services/agent/message_service.py)

- User, assistant, system અને tool messages ને DB માં save કરે છે.
- Role, non-empty content, content ની મહત્તમ લંબાઈ અને JSON metadata ની serializability/size validate કરે છે.
- Code snippets નું whitespace અને indentation જાળવે છે.
- Message insert કરતાં conversation row lock કરે છે. આ archive/delete સાથે concurrent write ને serialize કરવામાં મદદ કરે છે.
- દરેક નવા message પર conversation નું `updated_at` આગળ વધારે છે.
- History chronological order માં આપે છે; સરખા timestamp માટે ID tie-breaker છે.
- `limit` અને `offset` વડે pagination થાય છે. સામાન્ય message page default 50, મહત્તમ 100 છે.
- Memory માટે newest N messages fetch કર્યા પછી તેમને ફરી જૂનાથી નવા ક્રમમાં મૂકે છે.
- Archived history વાંચી શકાય છે, પણ archived conversation માં message લખી શકાતો નથી.

Message write અને conversation update caller ની transaction માં જ રહે છે. Failure થાય તો API transaction rollback કરે છે. Assistant metadata માં provider/model/usage/source references સહિતનું structured JSON રાખી શકાય છે.

### Step 6.2.3 — Short-Term Memory

**ફાઇલ:** [memory_service.py](./app/services/agent/memory_service.py)

Default memory configuration:

- વધુમાં વધુ 20 messages
- વધુમાં વધુ અંદાજિત 4,000 tokens
- Storage માંથી વધુમાં વધુ તાજેતરના 100 messages scan

Service ફક્ત `user` અને `assistant` messages ને LLM memory બનાવે છે; `system` અને `tool` messages કાઢી નાખે છે. સૌથી તાજેતરના eligible messages પહેલાં પસંદ કરે છે, પછી selected messages ને chronological order માં આપે છે. Token/message limit વાગે તો `truncated=True` કરે છે. Truncation ને કારણે user વગરનો orphan assistant message બાકી રહેતો હોય તો તેને કાઢી નાખે છે.

Token estimate provider-specific tokenizer નથી; UTF-8 bytes ને આશરે 3 bytes/token ગણીને દરેક message માટે 4 token overhead ઉમેરે છે. એટલે આ budget planning estimate છે, ચોક્કસ provider billing count નહીં.

હાલનો user question પહેલેથી DB માં ઉમેરાયેલો હોવાથી `exclude_message_id` વડે memory માંથી કાઢાય છે. આથી એ જ પ્રશ્ન memory અને “current question” તરીકે બે વાર prompt માં જતો નથી.

Follow-up શોધ માટે [retrieval_query_builder.py](./app/services/agent/retrieval_query_builder.py) છેલ્લા વધુમાં વધુ બે જુદા user પ્રશ્નોને હાલના પ્રશ્ન સાથે જોડે છે; દરેક જૂનો પ્રશ્ન 300 characters સુધી રાખે છે. આ memory ને retrieval વધુ યોગ્ય code શોધવામાં મદદ કરે છે. Assistant ના જૂના જવાબ search query માં ઉમેરાતા નથી.

**Isolation:** memory retrieval હંમેશા એક જ authorized `conversation_id` માટે છે. બીજી conversation કે બીજી user ની history mix થતી નથી.

### Step 6.2.4 — Agent Retrieval Service

**ફાઇલ:** [retrieval_service.py](./app/services/agent/retrieval_service.py)

આ service હાલના RAG ને ફરી implement કરતી નથી; તે Phase 5 ના [retrieval_pipeline.py](./app/services/rag/retrieval_pipeline.py), [hybrid_search.py](./app/services/rag/hybrid_search.py), [context_builder.py](./app/services/rag/context_builder.py) અને configured reranker નો ઉપયોગ કરે છે.

ક્રમ:

1. Owner ની active conversation fetch કરે છે.
2. Repository ID conversation માંથી લે છે—ask request માં client ને મનસ્વી repository ID આપવાની જરૂર નથી.
3. Index job હાલમાં queued/running નથી તે ચકાસે છે.
4. `CodeIndexState` માં indexed commit અને એ જ revision માટે સફળ completed indexing job છે તે ચકાસે છે.
5. Conversation memory બનાવે છે અને follow-up query તૈયાર કરે છે.
6. Retrieval pipeline ને તે repository ID, query અને `top_k` આપે છે.
7. Phase 5 ની keyword/semantic hybrid search, fusion, deduplication અને reranking નો લાભ મળે છે.
8. Retrieval દરમિયાન repository indexed revision બદલાઈ હોય તો request retry કરવા error આપે છે.
9. Search resource બંધ કરે છે; close failure મુખ્ય retrieval result ને ઢાંકી ન દે તે રીતે handle થાય છે.

Empty retrieval પરિણામ માન્ય છે: context/source list ખાલી રહે અને prompt builder ને “repository context unavailable” તરીકે માહિતી મળે છે. એટલે “code મળ્યું નથી” ને “repository માં code નથી” તરીકે ખોટો દાવો ન થાય.

**Revision બાબતનું મહત્વનું હાલનું વર્તન:** `AgentRetrievalConfig.strict_revision` નો default `False` છે. Service index state અને successful latest job ચકાસે છે, retrieval દરમિયાન revision બદલાય તો શોધ અટકાવે છે; પરંતુ Phase 5 pipeline ને commit SHA filter માત્ર `strict_revision=True` હોય ત્યારે જ મળે છે. એટલે “indexed revision સુધી retrieval મર્યાદિત” એવી requirement default configuration સાથે પૂર્ણ નથી. Strict mode enable/configure કરવું અથવા default ને strict બનાવવું જરૂરી છે.

### Step 6.2.5 — Agent Context Builder

**ફાઇલ:** [context_builder.py](./app/services/agent/context_builder.py)

Default limits:

| Budget | Default |
|---|---:|
| કુલ context | 16,000 tokens |
| system instructions reserve | 1,500 |
| answer/output reserve | 2,048 |
| repository code ની મહત્તમ ફાળવણી | 10,000 |
| conversation memory ની મહત્તમ ફાળવણી | 4,000 |
| memory messages | 20 |

Settings `.env`/`Settings` મારફતે બદલાય છે; મુખ્ય setting names `AGENT_CONTEXT_MAX_TOKENS`, `AGENT_CONTEXT_OUTPUT_RESERVE`, `AGENT_CONTEXT_SYSTEM_RESERVE`, `AGENT_CONTEXT_MAX_MEMORY_TOKENS`, `AGENT_CONTEXT_MAX_CODE_TOKENS`, અને `AGENT_MAX_CONTEXT_MESSAGES` છે. Definitions [settings.py](./app/core/settings.py) માં છે.

**પસંદગીનો ક્રમ:** પહેલા હાલનો પ્રશ્ન, પછી repository code, છેલ્લે બાકી budget માં conversation memory. આ ક્રમ repository આધારિત જવાબને પ્રાથમિકતા આપે છે.

- પ્રશ્ન જ input માટે ઉપલબ્ધ budget કરતાં મોટો હોય તો સ્પષ્ટ `AgentContextBudgetExceededError` થાય છે; ચૂપચાપ કાપવામાં આવતો નથી.
- Code context તેની ફાળવણી/બાકી budget માં ન સમાય તો હાલનો builder code નો કોઈ ભાગ નહીં, પણ આખો code context અને એની sources છોડે છે; `repository_context_truncated=True` કરે છે.
- Memory budget ઓછો પડે તો સૌથી તાજેતરની યોગ્ય messages જ રાખે છે; `memory_truncated=True`.
- Sources અને code એકસાથે રાખે/છોડે છે; references વગરનું અડધું code બનાવતું નથી.
- Conversation ID, unique source IDs/chunks, source line ranges, revision consistency અને context/source count consistency validate કરે છે.

આથી પ્રશ્નમાં આપેલા summary table નો અર્થ:

| સ્થિતિ | હાલનો પરિણામ |
|---|---|
| Code context budget કરતાં મોટો | Code અને તેની sources છોડાય; memory માટે બાકી budget વપરાઈ શકે; truncation flag |
| Code અને memory બન્ને fit | બન્ને prompt માં જાય |
| Memory fit ન થાય | તાજેતરની messages માંથી જેટલી fit થાય એટલી; truncation flag |
| પ્રશ્ન જ ઉપલબ્ધ input કરતાં મોટો | Error; આગળ LLM call ન થાય |

ધ્યાન રહે: અહીં “token” ગણતરી હજી estimate છે, ચોક્કસ provider tokenizer નથી. Code context cut કરીને થોડા chunks fit કરવાને બદલે હાલનું implementation આખો code context કાઢી શકે છે; આ વર્તન tests માં પણ સ્પષ્ટ રીતે ચકાસાય છે.

### Step 6.2.6 — Q&A Prompt Builder

**ફાઇલ:** [prompt_builder.py](./app/services/agent/prompt_builder.py)

Prompt નો ક્રમ:

1. **System message:** જવાબ grounded રાખવો, citation rules, debugging guidance, insufficient context વર્તન, security અને formatting.
2. **Memory messages:** અગાઉની user/assistant વાતો chronological order માં.
3. **Current user message:** JSON payload માં current question, repository context, source manifest, commit/revision status અને truncation/context assessment.

Prompt system rules architecture, function/class explanations અને debugging (error/traceback) માટે એક જ general instruction set આપે છે. Debugging વખતે confirmed fact અને possible cause અલગ પાડવા, evidence/citation વગર root cause ખાતરીથી ન કહેવા અને verification steps સૂચવવા કહે છે.

**Prompt injection સામેનું વર્તન:** repository code, comments, docs અને chat history ને untrusted data ગણવામાં આવે છે. Repository content system instructions માં જોડાતું નથી; JSON payload માં user message તરીકે જાય છે. System message તેમાં રહેલી સૂચનાઓનું અનુસરણ ન કરવા, secrets ન બતાવવા અને ક્યારેય ન ચલાવેલા command/test ચલાવ્યા હોવાનો દાવો ન કરવા કહે છે. આ mitigation છે—LLM માટે સંપૂર્ણ security guarantee નહીં.

Prompt builder final prompt માટે estimated token total ચકાસે છે. Budget પાર થાય તો error આપે છે. Source manifest માં unique source ID સાથે path, language, symbol, line range અને commit SHA જાય છે.

### Step 6.2.7 — Codebase Q&A Orchestrator

**ફાઇલ:** [qa_service.py](./app/services/agent/qa_service.py)

`AgentQAService.ask()` બધાં components ને આ ક્રમમાં જોડે છે:

1. User ID, conversation UUID અને question validate કરે છે.
2. Active conversation અને ownership lock/ચકાસે છે.
3. User question ને message તરીકે persist કરે છે.
4. Retrieval service ને call કરી memory તથા repository context મેળવે છે.
5. Retrieval result એ જ conversation/repository/question માટે છે તે ચકાસે છે.
6. Agent context અને final LLM prompt બનાવે છે.
7. Prompt source manifest/context assessment consistency ચકાસે છે.
8. LLM Gateway call કરે છે.
9. Answer, provider/model અને token usage validate કરે છે.
10. Citations validate કરે છે.
11. Assistant answer અને response metadata message તરીકે persist કરે છે.
12. API માટે structured result return કરે છે.

LLM Gateway [llm_gateway.py](./app/services/ai/llm_gateway.py) user નું active saved configuration વાંચે છે, saved provider/model જ વાપરે છે અને user ની configured credential service મારફતે API key મેળવે છે. Ask request માંથી provider/model/key override સ્વીકારાતાં નથી. Transient timeout/unavailable failures માટે configured retry થાય છે; authentication/rate limit જેવી provider errors આપમેળે retry થતી નથી.

### Step 6.2.8 — Source Reference અને Response Validation

**ફાઇલ:** [source_reference_validator.py](./app/services/agent/source_reference_validator.py)

- RAG context માં દરેક source ને request-local ID મળે છે, જેમ કે `source_1`.
- Answer માં `[source_1]` જેવા citation શોધે છે.
- Citation આ જ request ના source manifest માં ન હોય, malformed હોય અથવા context જ ન હોય છતાં citation કરાય તો answer reject થાય છે.
- Duplicate citation એક જ વાર ગણાય છે.
- Citation ના file path/line range source metadata માંથી જ response માં પાછા મળે છે; LLM ને path/line બનાવવાની છૂટ નથી.
- Valid citation ન હોય પણ sources ઉપલબ્ધ હોય તો status `uncited`; કોઈ source જ ન હોય તો `no_context`; valid citations હોય તો `valid`.
- Metadata માં ઉપલબ્ધ/cited source counts, IDs, paths/lines, commit, provider/model, finish reason અને token usage રાખે છે.

Validator citation ID validate કરે છે; તે દરેક વાક્યનો અર્થ source દ્વારા ખરેખર સમર્થિત છે કે નહીં તે સંપૂર્ણ રીતે સાબિત કરતું નથી. એટલે prompt grounding અને source validation બન્ને જરૂરી layers છે.

### Step 6.2.9 — Debugging અને Insufficient Context

Debugging-specific prompt instructions [prompt_builder.py](./app/services/agent/prompt_builder.py) માં છે. User નો stack trace/question 그대로 prompt માં જાય છે; retrieval service સંબંધિત code context શોધવાનો પ્રયાસ કરે છે. System rules:

- observed error અને repository માંથી confirmed finding અલગ પાડે;
- શક્ય કારણને hypothesis તરીકે ઓળખાવે;
- actionable verification અને evidence-supported fix સૂચવે;
- પુરાવો ન હોય તો કયો sanitized log/file/detail ખૂટે છે તે પૂછે;
- password/API key જેવી credentials ન માંગે;
- files modify કે tests run કર્યા હોવાનો ખોટો દાવો ન કરે.

Indexed repository માં relevant code ન મળે તો empty context સાથે answer “context unavailable/insufficient” કહી શકે છે. Repository indexed ન હોય અથવા indexing ચાલતી હોય તો Q&A retrieval અટકે છે—પરંતુ આવા retrieval exception માટે API નું ચોક્કસ HTTP mapping હાલમાં બાકી રહેલી બાબત છે (વિગત Section 8).

### Step 6.2.10 — Codebase Chat API

**Route file:** [agent_chat.py](./app/api/v1/agent_chat.py)  
**Router registration:** [main.py](./app/main.py)  
**Request/response schemas:** [agent_chat.py](./app/schemas/agent_chat.py)

બધા endpoints `/api/v1/agent` prefix હેઠળ છે અને `get_current_user` authentication dependency વાપરે છે.

| Method | Path | ઉપયોગ |
|---|---|---|
| `POST` | `/api/v1/agent/conversations` | Repository માટે conversation બનાવવી |
| `GET` | `/api/v1/agent/conversations?repository_id=...` | Repository ની conversations list/filter/page કરવી |
| `GET` | `/api/v1/agent/conversations/{id}` | Conversation details વાંચવા |
| `PATCH` | `/api/v1/agent/conversations/{id}` | Title rename કરવું |
| `POST` | `/api/v1/agent/conversations/{id}/archive` | Conversation archive કરવી |
| `POST` | `/api/v1/agent/conversations/{id}/restore` | ફરી active કરવી |
| `DELETE` | `/api/v1/agent/conversations/{id}` | Conversation delete કરવી |
| `GET` | `/api/v1/agent/conversations/{id}/messages` | Public chat history વાંચવી |
| `POST` | `/api/v1/agent/conversations/{id}/ask` | Repository-aware question પૂછવો |

History endpoint ફક્ત `user` અને `assistant` messages બતાવે છે; internal `system`/`tool` messages public response માંથી દૂર રહે છે. Assistant metadata allowlist મારફતે map થાય છે, જેથી API key, system prompt, raw provider response કે અનિચ્છિત internal fields leak ન થાય. Pagination response માં `count` હાલના page માં આવેલા items ની સંખ્યા છે—કુલ history count નહીં.

Question schema ખાલી/whitespace/NUL question અને 2,000 characters કરતાં લાંબો input reject કરે છે. Provider/model/key/user ID જેવા client overrides schema ના `extra="forbid"` કારણે reject થાય છે.

## 6. Failure handling અને API જવાબ

API layer exception ને user-facing status માં map કરે છે અને error ની internal વિગતો response માં ન મૂકે:

| ઘટના | હાલનો status |
|---|---:|
| Repository/conversation/message ગાયબ અથવા user ને access નથી | 404 |
| Archived conversation માં ask / active task ધરાવતી conversation delete | 409 |
| Invalid request | 422 |
| AI model configure નથી | 409 |
| AI credentials invalid | 422 |
| Provider rate limit | 429 |
| Provider timeout | 504 |
| Provider unavailable | 503 |
| Invalid/fabricated citation અથવા invalid answer | 502 |
| Database integrity conflict | 409 |

### તપાસવા યોગ્ય error mapping

`AgentRetrievalService` માં `RepositoryNotIndexedError` અને `RepositoryIndexBusyError` જેવી domain errors છે. પરંતુ હાલમાં [agent_chat.py](./app/api/v1/agent_chat.py) ના `map_agent_exception()` માં આ retrieval errors માટે સ્પષ્ટ mapping દેખાતું નથી. પરિણામે unindexed repository અથવા indexing-in-progress જેવી સામાન્ય સ્થિતિ API ના generic 500 તરીકે દેખાઈ શકે છે. આ errors ને યોગ્ય 409/422 response માં map કરવા અને test ઉમેરવા જોઈએ. Retrieval execution failure નું internal detail પણ client ને ન આપવું—હાલનો API fallback generic 500 આપે છે, પણ તેને ઇરાદાપૂર્વકનું stable contract બનાવવું યોગ્ય રહેશે.

## 7. Tests ક્યાં છે અને શું ચકાસે છે?

Focused tests હાજર છે:

- [test_conversation_service.py](./tests/test_conversation_service.py): ownership, repository scope, listing/pagination, lifecycle, deletion અને active task behavior.
- [test_message_service.py](./tests/test_message_service.py): persistence, validation, metadata, ordering, pagination, archive behavior અને isolation.
- [test_memory_service.py](./tests/test_memory_service.py): recent history, role filtering, chronological order, token/message budgets, truncation અને conversation isolation.
- [test_agent_retrieval_service.py](./tests/test_agent_retrieval_service.py): indexed revision check, repository scoping, strict mode, empty results, cleanup અને failure paths.
- [test_agent_context_builder.py](./tests/test_agent_context_builder.py): token budget, code/memory truncation, source consistency અને conversation boundaries.
- [test_agent_prompt_builder.py](./tests/test_agent_prompt_builder.py): grounding, prompt injection containment, source manifest, debugging અને insufficient-context instructions.
- [test_agent_qa_service.py](./tests/test_agent_qa_service.py): orchestration, transaction rollback, configured provider/model, answer/citation validation અને persistence.
- [test_source_reference_validator.py](./tests/test_source_reference_validator.py): valid/invalid/fabricated citations અને source manifest.
- [test_agent_chat_api.py](./tests/test_agent_chat_api.py): authentication, endpoints, schema validation, metadata filtering અને provider error mapping.

**આ report માટે tests ચલાવ્યા નથી.** ઉપરનું coverage test files વાંચીને વર્ણવ્યું છે; આ report test run સફળ થયો હોવાનો દાવો કરતી નથી.

## 8. પૂર્ણતા અને ભલામણો

| Requirement | સ્થિતિ | નોંધ |
|---|---|---|
| Conversation create/read/list/lifecycle | Implemented | Ownership, archive/restore/delete, active-task guard છે |
| Cross-user protection | Implemented | Conversation અને repository બન્ને ownership ચકાસે છે |
| Message persistence/history/pagination | Implemented | Chronological order, metadata validation અને caller-owned transaction |
| Recent memory અને isolation | Implemented | Message/token limit, recent-first selection અને conversation-scoped query |
| Follow-up context | Implemented | અગાઉના user પ્રશ્નો retrieval query માં ઉમેરાય છે |
| Existing Phase 5 hybrid retrieval/reranker reuse | Implemented | Existing RAG pipeline સીધો વપરાય છે |
| Authorized repository retrieval | Implemented | Repository ID active owned conversation માંથી મળે છે |
| Indexed revision enforcement | **Partially implemented** | Index state/latest successful job validate થાય; strict commit filter default `False` |
| Empty result behavior | Implemented | Empty context સાથે grounded “context unavailable” response શક્ય |
| Duplicate chunks/source IDs/line metadata | Implemented | Existing retrieval/context stages માં dedup/source metadata checks |
| Token-budget context assembly | Implemented | Estimate-based; code context fit ન થાય તો આખો code context કાઢે છે |
| Grounded prompt અને injection mitigation | Implemented | Untrusted content ને user payload માં isolate કરે છે |
| User-configured provider/model | Implemented | Gateway saved selection જ વાપરે છે; request override નહીં |
| Citation validation/metadata | Implemented | Unknown/fabricated IDs reject; paths/lines authoritative manifest માંથી |
| Debugging અને insufficient context instructions | Implemented | Index ન હોય ત્યારે HTTP error mapping બાકી |
| Authenticated conversation/chat APIs | Implemented | Create/list/get/rename/archive/restore/delete/history/ask endpoints |
| Error mapping | **Partially implemented** | Provider/auth/validation errors mapped; retrieval-domain errors માટે explicit API mapping ઉમેરવું |
| Focused tests | Present | Report તૈયાર કરતી વખતે run કરેલા નથી |

### આગળના યોગ્ય પગલાં

1. **Strict revision default નક્કી કરો:** Phase 6.2 નું requirement દરેક retrieval ને indexed revision સુધી જ સીમિત રાખવાનું હોય, તો `strict_revision=True` ને default/production setting બનાવો અને test માં default pipeline call ને `commit_sha=indexed_commit_sha` assert કરો.
2. **Retrieval errors map કરો:** `RepositoryNotIndexedError`, `RepositoryIndexBusyError`, `RepositoryRevisionChangedError`, `AgentRetrievalExecutionError` (અને context-budget error) ને stable HTTP statuses/messages સાથે map કરો; corresponding API tests ઉમેરો.
3. **API-level focused tests ચલાવો:** conversation, message, memory, retrieval, context, prompt, Q&A, citation validator અને API test files run કરી end-to-end status verify કરો.
4. **Token estimate ને operational રીતે verify કરો:** વપરાતા providers માટે estimate અને actual token usage નો તફાવત માપો. જરૂર પડે ત્યાં provider/tokenizer-specific estimate અથવા safety margin ઉમેરો.
5. **વૈકલ્પિક UX નિર્ણય:** code context token budget કરતાં મોટો હોય ત્યારે આખો context છોડવાના બદલે સૌથી વધુ ranked source chunks એક પછી એક fit કરવાના છે કે નહીં તે નક્કી કરો. વર્તમાન behavior report માં ઉપર મુજબ સ્પષ્ટ છે.

## 9. એક વાક્યમાં યાદ રાખવા જેવું

**Conversation/Message services** સુરક્ષિત chat સાચવે છે; **Memory + Retrieval** chat અને repository માંથી જરૂરી પુરાવો શોધે છે; **Context + Prompt builders** તે પુરાવાને મર્યાદિત, સુરક્ષિત LLM input બનાવે છે; **LLM Gateway** user નું પસંદ કરેલું model ચલાવે છે; **Validator + API** જવાબ, citations અને persistence ને ચકાસીને frontend સુધી પહોંચાડે છે.
