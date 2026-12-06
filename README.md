# Autarch

Autarch is a personal AI admin assistant built on a lightweight, framework-free Python agent runtime.

Instead of wrapping a heavy agent framework, Autarch implements the core runtime primitives directly on top of the OpenAI SDK (via OpenRouter), FastAPI, SQLite, and React—with a focus on **safe tool execution**, **prompt-injection isolation**, and **checkpointed human-in-the-loop approvals**.

> **Status:** Early working prototype. The core agent runtime, safety architecture, and live UI are built and working end-to-end; external integrations (like email) are currently mocked while the runtime is being finalized.

---

## Why I Built It This Way

Most personal assistant demos give an LLM raw access to emails and tools and hope the prompt holds up. Autarch is built around a few simple safety and architecture ideas:

- **Framework-free orchestrator:** A clean `while tool_calls -> execute -> repeat` loop in Python (`AgentRuntime`) with full control over state, checkpointing, and context.
- **Quarantined workflows for untrusted inputs:** Untrusted data (like emails) never enters the main orchestrator raw. It passes through a semi-deterministic `StateGraph` (`fetch -> deterministic HTML/injection sanitizer -> zero-tool structured LLM extraction`) before the orchestrator sees a safe digest.
- **Deny-by-default policy + checkpointed approvals:** Every tool has a risk level (`LEVEL_0`–`LEVEL_4`). Internal reads/writes (`LEVEL_0`–`LEVEL_2`) run automatically; external side effects (`LEVEL_3`–`LEVEL_4`, like sending an email) pause the agent, checkpoint its message history to SQLite (`WAITING_APPROVAL`), and resume seamlessly once approved or rejected in the UI.
- **Scoped read-only subagents:** The orchestrator can delegate domain inspection to an ephemeral subagent (`spawn_subagent`) restricted to `LEVEL_0` read-only tools and an isolated context window.
- **Simple hybrid memory:** Durable user preferences and short-term notes live in two plain markdown files (`persistent.md`, `working.md`), combined at runtime with live SQLite state (open todos, pending approvals, recent tasks).

For a deeper architectural breakdown and system diagram, see [`DESIGN.md`](DESIGN.md).

---

## What's Done

### Core Runtime & Safety (`backend/app/`)
- [x] **Multi-turn Orchestrator (`runtime/agent.py`)** — Native tool-calling loop with SQLite message checkpointing and `resume_after_approval`.
- [x] **Deny-by-Default Policy Engine (`policy/engine.py`)** — Deterministic risk-based gating (`ALLOW`, `REQUIRE_APPROVAL`, `DENY`).
- [x] **Human-in-the-Loop Approvals (`approval/manager.py`)** — Persists pending approvals, appends approval/rejection results back into the paused conversation, and resumes execution.
- [x] **Lightweight `StateGraph` & Quarantine Pipeline (`runtime/workflow.py`, `quarantine/`, `features/email_triage.py`)** — 3-node `email_ingestion` workflow that strips HTML/scripts, flags prompt-injection patterns and sender/body mismatches, and extracts structured digests with zero tools.
- [x] **Scoped Subagents (`runtime/subagent.py`)** — Dynamic `spawn_subagent` tool with isolated context and domain-filtered read-only (`LEVEL_0`) tools.
- [x] **Hybrid Memory & Context Injection (`runtime/context.py`)** — Reads/writes local markdown memory (`memory_write`) and injects live SQLite state into each run.
- [x] **Persistence & Audit Log (`db/`)** — Async SQLite (SQLModel) storing `tasks`, `approvals`, `todos`, and an append-only `audit_log`.
- [x] **Built-in Tools (`tools/`)** — `todo_create`, `todo_list`, `memory_write`, `workflow_ingest_emails`, `email_send`, and `spawn_subagent`.

### API & Frontend (`backend/app/api/`, `frontend/`)
- [x] **FastAPI + SSE Backend** — REST endpoints for tasks, approvals, todos, and tools, plus `/api/events` for live Server-Sent Events.
- [x] **React + TypeScript + Tailwind UI** — Chat interface paired with a live runtime inspector (real-time agent steps, tool calls, workflow steps, Todo manager, and inline Approve/Reject controls).

### Current Limitations (Keeping It Real)
- **Email is mocked:** `MockEmailProvider` uses an in-memory inbox (including sample prompt-injection and sender-spoofing emails to test quarantine behavior) and simulated outbound sending.
- **Local single-user prototype:** Runs locally on SQLite with development CORS and no authentication layer yet.
- **Minimal hardening:** Core modules are intentionally kept minimal while the architecture settles; comprehensive test coverage and retry/error-recovery logic are still to come.

---

## What's Planned Next

- [ ] **Real External Integrations:** Replace the mock email provider with real Gmail / IMAP+SMTP, and add calendar and additional personal admin tools behind the same policy/approval gateway.
- [ ] **Scheduled & Event-Driven Triggers:** Background polling/webhooks (e.g., periodic inbox triage or daily briefings) that create tasks and queue approvals asynchronously.
- [ ] **Multi-Turn Chat Threads:** Group tasks into persistent conversation sessions rather than independent single-task runs.
- [ ] **Richer Policy Rules & Inspector Views:** Parameter-level policy rules (e.g., recipient allowlists, rate limits) plus UI tabs to inspect the `audit_log` and edit markdown memory directly.
- [ ] **Testing & Production Hardening:** End-to-end test suite, structured error handling/retries, and authentication for non-local deployment.

---

## Tech Stack

- **Backend:** Python 3.12+, `uv`, FastAPI, Uvicorn, SQLModel + `aiosqlite` (SQLite), OpenAI Python SDK (OpenRouter), Pydantic, `sse-starlette`
- **Frontend:** React 19, TypeScript, Vite 8, Tailwind CSS v4

---

## Running Locally

### 1. Backend
```bash
cd backend
uv sync
uv run uvicorn app.main:app --reload
```

Create `backend/.env` with:
```env
OPEN_ROUTER_API_KEY=your_openrouter_key
MODEL=your_preferred_model_id
```

### 2. Frontend
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` (Vite proxies `/api` requests to `http://localhost:8000`).

### Try It Out
- *"Check my emails and summarize anything urgent, add legitimate action items to my todos."* — triggers the quarantined `workflow_ingest_emails` state graph (notice how it flags the injected/spoofed mock emails without acting on them).
- *"Reply to Sarah Chen confirming we'll review the Q4 architecture doc by 5 PM."* — triggers `email_send` (`LEVEL_3`), pauses in `WAITING_APPROVAL`, and lets you approve or reject it in the UI before resuming.
