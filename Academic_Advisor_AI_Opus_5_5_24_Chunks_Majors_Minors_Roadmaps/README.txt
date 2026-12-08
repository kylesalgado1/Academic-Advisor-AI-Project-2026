ACADEMIC ADVISOR AI — CLAUDE OPUS 5.5 — 24 SEQUENTIAL PROMPTS

This archive REPLACES the prior 21-chunk ZIP. Run 0001.txt to 0024.txt IN ORDER with Claude Opus 5.5 and the SAME repository. Each chunk targets only its own work and runs relevant tests. Do not combine this archive with the old prompt ZIP.

MVP scope: Sacramento State Computer Science or Health Science major plus OPTIONAL Mathematics minor, personalized course start/placement, node-based course completion, rectangle/circle visualization, merged prerequisite graph, chat-confirmed actions, verified SQL degree audit and offline Ollama RAG explanations. Other minors later via data ingestion rather than branching code.

CHUNK MAP
0001.txt — Repository architecture
0002.txt — SQL schema and migrations
0003.txt — Persistence and repositories
0004.txt — Starting-point domain service
0005.txt — Catalog retrieval
0006.txt — Catalog extraction
0007.txt — Catalog validation
0008.txt — Minor catalog ingestion
0009.txt — Prerequisite eligibility
0010.txt — Major degree audit
0011.txt — Combined major/minor degree audit
0012.txt — Course state transitions
0013.txt — Shared course action and confirmation
0014.txt — API and minor endpoints
0015.txt — Frontend state
0016.txt — Onboarding UI
0017.txt — Rectangle roadmap
0018.txt — Circle roadmap
0019.txt — Minor selector and combined paths
0020.txt — Animations
0021.txt — RAG index and retrieval
0022.txt — Ollama chatbot intentions
0023.txt — Confirmed chat actions
0024.txt — Full integration and smoke tests

CRITICAL SCENARIOS
- A CS student adds a Mathematics minor: graph adds the minor pathway; courses shared across both paths appear exactly once and may satisfy both requirement groups only when the university policy permits.
- Completed MATH courses can become green when the verified minor counts them; orange is reserved for courses with no confirmed applicable requirement, after checking major, minor, GE and electives.
- Math minor removed: prior course history remains intact, node colors re-evaluated; selected circle/rectangle mode persists.
- No presumed credit from selecting MATH 31 as a starting level or from self-taught experience.
- Chat 'Add a math minor' leads to a proposed action and confirmation; never silent mutation.
- Degree audit calculations are deterministic. Ollama is optional and handles questions, explanations and proposed actions only.

LOCAL MODEL DEFAULTS
ollama pull qwen3:8b
ollama pull embeddinggemma
ollama serve
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_CHAT_MODEL=qwen3:8b
OLLAMA_EMBED_MODEL=embeddinggemma

Use qwen3:4b if needed for low-RAM testing. All university rules must be officially sourced, catalog-year aware and validated before definitive roadmap eligibility/degree-audit claims.
