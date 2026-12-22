# OpenAlgo Product-Line Architecture Baseline

**Status:** Proposed architecture baseline for `line/openalgo-gpl`  
**Scope:** Documentation and architecture governance only. This document does not change runtime behavior, broker integrations, database schemas, APIs, or execution permissions.

## 1. Purpose and architectural stance

This document defines the target architecture for the OpenAlgo product line in this repository. It uses selected architecture principles demonstrated by the separate MIT-licensed QuantX project as a reference, but it is an OpenAlgo-native design.

- OpenAlgo remains the product, application, user interface, API, strategy-hosting and broker-integration system.
- Existing OpenAlgo modules and public contracts remain authoritative.
- QuantX is an external architectural reference only. No QuantX source code, tests, comments, generated files, or implementation text is copied into this repository.
- No OpenAlgo-derived or AGPL-covered material may be moved into the separate MIT-licensed QuantX repository.
- Any future integration between the projects must be through a separately reviewed, versioned and independently released interface/package. Any consuming adapter belongs in this OpenAlgo repository.
- The architecture is local-first and Sandbox-first. This document does not authorize Live orders, broker calls, deployment, paid services or release operations.

## 2. Existing OpenAlgo architecture (preserve)

The current application is a modular Flask + React platform. Its established ownership boundaries are:

| Area | Current OpenAlgo owner | Architectural responsibility |
|---|---|---|
| Application composition | `app.py`, app/startup modules | Flask factory, registration, configuration, startup and shutdown |
| Public API | `restx_api/` | Request parsing, schema validation, authentication boundary and HTTP responses |
| Session/UI APIs | `blueprints/` | Session-authenticated workflows, webhooks and page/API surfaces |
| Business orchestration | `services/` | Order/account/data workflows, policy sequencing and normalized results |
| Broker integrations | `broker/<broker>/` | Authentication, vendor transport, broker mapping, broker-specific capabilities |
| Risk policy | `services/risk/` and domain-specific risk services | Deterministic risk evaluation and risk workflow integration |
| Approval workflow | Action Center services and persistence | Human approval and pending operation lifecycle |
| Sandbox | `sandbox/` and sandbox database | Simulated order execution, funds, positions and trades |
| Persistence | `database/`, migration/upgrade modules | Models, database access, schema evolution and transaction boundaries |
| Streaming | `websocket_proxy/`, event bus and subscribers | Market-data transport, normalized events and best-effort consumers |
| Strategy runtime | Python strategy host, Flow and strategy modules | Strategy scheduling, execution and workflow orchestration |
| Frontend | `frontend/` | User interaction, visualization and client-side state; never sole enforcement for server policy |

Do not replace this with a new generic `domain/`, `application/`, `ports/`, `adapters/` tree merely to resemble another project. Introduce a new module only when an observed OpenAlgo responsibility cannot be safely expressed in its current owner.

## 3. Target request and execution flow

The target flow keeps the existing layers while making identity, decisions and outcomes explicit:

```text
Client / UI / Strategy / Webhook
             |
             v
RESTX Resource or Blueprint
  - authenticate caller
  - validate request schema
  - establish trusted user/account context
             |
             v
OpenAlgo Service Orchestration
  - resolve execution mode
  - resolve account and active broker connection
  - evaluate operation eligibility
  - request risk decision where applicable
  - route to approval, sandbox, or broker path
             |
       +-----+------------------+
       |                        |
       v                        v
Action Center                Sandbox
(pending approval)           (simulated lifecycle)
       |                        |
       +------------+-----------+
                    |
             approved/eligible
                    |
                    v
       Broker Plugin Capability Boundary
       - capability validation
       - vendor request mapping
       - transport and broker response mapping
                    |
                    v
       Normalized OpenAlgo Outcome
       - accepted / rejected / pending / unknown
       - broker reference when available
       - timestamps and safe evidence
                    |
                    v
       Persistence and Reconciliation
       - durable state before side effects where required
       - broker/local comparison
       - event publication after authoritative outcome
```

The diagram is a target responsibility flow, not a claim that every current route already follows every step. Each adoption phase must identify the concrete route/service and prove its behavior with tests before describing it as implemented.

## 4. Identity model

### Current OpenAlgo identity model (observed)

The reviewed implementation currently represents identity through existing OpenAlgo records rather than a separate generic account/connection registry:

- **Local user and API key:** `database/user_db.py` owns the local user record. `database/auth_db.py::ApiKeys` binds one API-key record to a unique OpenAlgo `user_id`; API-key verification resolves that local user.
- **Active broker session:** `database/auth_db.py::Auth` is keyed by the OpenAlgo user's `name` and stores the broker identifier, encrypted broker token, revocation state and optional `user_id` value returned by the broker. That optional field is the broker-side account/client identifier; it is not the OpenAlgo local user id.
- **Coherent session read:** `database/auth_db.py::get_session_identity()` reads the token, broker and optional broker account/client id from the same `Auth` row. This prevents separate reads from pairing a token from one login with an account id from another login.
- **Browser sessions:** `ActiveSession` records browser/device sessions independently from the broker's authenticated session.
- **Broker application credentials:** `database/broker_keys_db.py::BrokerKey` stores one credential/configuration row per broker (`broker` is unique). `BrokerLoginState` records an in-progress broker login using nonce/state digests.

The reviewed auth and broker-key schemas do **not** establish a separate durable `BrokerConnectionId` or a multi-connection account registry. The WebSocket adapter pool is a different, process-local mechanism keyed by broker and OpenAlgo user; it is not durable connection identity.

### Target identity invariants

Execution-affecting workflows should preserve these distinctions wherever the relevant value exists:

- **Local user identity:** the authenticated OpenAlgo user resolved from the API key or browser session.
- **Broker account identity:** the broker-reported account/client id, when the broker supplies it and the operation needs it.
- **Broker identity:** the broker integration/provider family.
- **Connection identity:** a future stable identifier only if OpenAlgo needs to represent multiple independent broker sessions/connections for one local user or distinguish reconnect generations. Do not pretend this identifier already exists.
- **Market context:** exchange, segment, product and instrument context relevant to validation and routing.
- **Strategy identity:** optional strategy or automation source responsible for the request.
- **Request/correlation identity:** a stable identifier where the current workflow supports one, used to correlate API, approval, broker and reconciliation records.

Do not assume a broker name uniquely identifies an account. Do not infer a missing broker account id or invent a connection identity. Use the coherent session read for workflows that need token, broker and broker account data together. Before adding a durable connection id, demonstrate the concrete multi-session, reconnect or routing requirement and plan compatibility for current single-session consumers.

## 5. Broker plugin boundary and capabilities

The broker plugin remains the owner of vendor-specific behavior. Shared services must not contain vendor payload shapes or use broker-name conditionals when capability metadata or a plugin adapter can express the difference.

Capability handling should distinguish:

1. capability declared by plugin metadata;
2. capability implemented by the adapter;
3. capability available for the current configured account/session;
4. capability verified for the specific operation and instrument.

A plugin existing or declaring an exchange does not prove that a particular user account is entitled to every operation. Capability absence or uncertainty must be handled explicitly.

Vendor SDK objects, response payloads, transport exceptions and broker-specific status codes stay inside the plugin boundary. Services consume normalized OpenAlgo values and explicit outcomes.

## 6. Order lifecycle and submission uncertainty

Order lifecycle state is a first-class concern. The system must distinguish at least:

- request validated;
- queued for approval;
- approved or refused;
- ready for submission;
- submission attempted;
- broker accepted;
- broker rejected;
- pending/working;
- partially filled;
- filled;
- cancel/modify requested;
- cancelled;
- expired;
- failed before send;
- outcome unknown after a possibly-sent request.

Do not compress transport failure, broker rejection and unknown submission outcome into one generic failure.

For a write request whose response is lost after the request may have reached the broker, the state is **UNKNOWN** until broker order book/trade book or another authoritative source reconciles it. Never automatically retry an uncertain write unless the broker/API provides a verified idempotency mechanism and the relevant contract explicitly guarantees its semantics.

OpenAlgo's current transport behavior already distinguishes pre-send refusal from possibly-sent unanswered writes. Preserve that distinction and expand tests around every execution path rather than introducing a second independent order state machine.

## 7. Risk, approval and execution authority

Risk decisions must be server-side and deterministic. UI validation is advisory only.

- Strategies, Flow, Python scripts and AI agents may propose candidate operations; they do not bypass server-side validation, account policy, approval mode, risk controls or broker capability checks.
- Analyzer/Sandbox state remains isolated from Live broker state.
- Semi-Auto/Action Center approval is a distinct state transition, not a successful broker submission.
- Risk-reducing operations must be evaluated against current position/account evidence and must not accidentally create new exposure.
- A missing or stale risk input is not zero and is not approval.
- A broker adapter reports capabilities and observed broker facts; it does not independently authorize an order.
- Only the existing approved service path may invoke broker write methods.

This document does not enable Live mode or grant execution authorization.

## 8. Persistence, transactions and events

Persisted state is authoritative for workflows that must survive request completion, process restart or a user navigating away.

- Persist pending approval and operation identity before relying on asynchronous notification.
- Do not let best-effort notifications determine whether an order or approval record succeeded.
- Keep database transaction boundaries explicit and short; do not hold transactions open across slow broker network calls.
- Record lifecycle transitions and safe correlation evidence where the current schema supports them.
- Publish events after the authoritative state transition. Subscriber/notification failure must not rewrite a completed trading outcome.
- Process-local caches, locks and singletons are not cross-process durability or coordination mechanisms.
- New schema changes require the repository's registered upgrade/migration path, idempotent behavior, status reporting and coverage for fresh and populated databases.

Do not add event sourcing, an outbox, a new database, or a distributed message broker without a demonstrated failure mode and a bounded migration proposal.

## 9. Startup, health and recovery

Application readiness is not the same as process liveness.

- Liveness answers whether the process can respond.
- Readiness answers whether required application components and persisted state are safe to serve their intended operations.
- A dependency that is optional for a specific feature must not block unrelated read-only features.
- A required dependency that is unavailable must not be reported as ready.
- Background workers, schedulers, WebSocket proxy clients and monitoring tasks require explicit lifecycle ownership, observable startup failure, and deterministic shutdown.
- Recovery/reconciliation must be read-only unless a separately reviewed operation explicitly changes broker state.
- Recovery must never submit an order as a side effect.

Any new startup gate must be scoped to the operation it protects. Do not make the entire UI unavailable because an optional broker connection is offline.

## 10. Data and market boundaries

Keep OpenAlgo's existing symbol, exchange, product, instrument master and broker mapping contracts. The market/exchange context must remain explicit in validation and routing.

Do not assume all brokers share identical exchange coverage, lot sizes, tick sizes, product codes, order types, market-data entitlements, rate limits or session lifetimes. These facts belong to broker/market metadata and validated adapter behavior, not universal route conditionals.

Unknown instrument or broker constraints must remain unknown until supplied by an authoritative OpenAlgo source, broker metadata or verified adapter response.

## 11. Observability and audit evidence

For execution-affecting operations, logs and persisted evidence should make it possible to establish:

- which user/account/connection/strategy context was used;
- which mode and approval path applied;
- which capability and risk checks were evaluated;
- whether the request was sent or rejected before send;
- the normalized broker outcome and broker reference, when available;
- whether reconciliation is required or complete.

Never log API keys, decrypted broker tokens, secrets, or full sensitive request payloads. Audit records should use safe identifiers and redacted fields. Timestamps should be explicit and consistently timezone-aware.

## 12. Testing strategy

Tests are layered around OpenAlgo's actual module boundaries:

- schema/resource tests: request shape, authentication and HTTP contract;
- service tests: mode routing, policy sequencing, normalized outcomes;
- broker adapter contract tests: capability mapping, request/response normalization, error classification;
- deterministic transport tests: before-send refusal, response loss after possible send, retry prohibition for writes;
- lifecycle tests: approval, submission, partial fill, modify/cancel, unknown outcome and reconciliation;
- persistence tests: transactions, migrations, restart and teardown;
- sandbox tests: financial and order lifecycle correctness without broker access;
- frontend tests: display and workflow behavior without treating UI state as server authority;
- end-to-end tests: only against deterministic fakes or Sandbox.

No real broker order submission is permitted for architecture validation. No hosted or paid CI is required by this baseline. Validation records must name the exact tested commit SHA, commands, exit codes, counts and skips. Missing or stale evidence is UNKNOWN, not PASS.

## 13. QuantX reference map (principles only)

The following separate QuantX documents are reference material for design reasoning, not source files to copy:

| Reference theme | QuantX reference | OpenAlgo interpretation |
|---|---|---|
| Integration/package boundaries | QuantX architecture 44 and 47 | Keep vendor behavior in `broker/<broker>/`; preserve OpenAlgo services as orchestration owners |
| Explicit account/connection identity | QuantX architecture 47 | Audit OpenAlgo user, broker session and account persistence; add identity only where currently missing |
| Evidence-based readiness | QuantX architecture 50 | Scope readiness to OpenAlgo features and startup owners; do not import QuantX runtime abstractions |
| Capability-based broker adapters | QuantX ADR-006 | Strengthen plugin metadata/adapter consistency and per-account capability evidence |
| Explicit market separation | QuantX architecture 32 | Keep exchange/segment/instrument semantics explicit using OpenAlgo's current contracts |
| Programmatic library versus product surfaces | QuantX ADR-008 | Not directly transferable: OpenAlgo is an application product, so retain its Flask, UI, strategy and API surfaces |

The QuantX references describe a separate MIT-licensed project. OpenAlgo architecture decisions must be authored and implemented independently here. No dependency on QuantX is introduced by this document.

## 14. Adoption roadmap

This is an ordered investigation and implementation plan, not a declaration that these milestones are complete.

### A0 — Baseline and architecture inventory
- Record product branch SHA and repository/license identity.
- Inventory the current route → service → broker/sandbox path for each execution family.
- Map current user/account/session/connection identity fields.
- Inventory order/pending/approval state transitions and persistence tables.
- Inventory current risk enforcement points and broker capability metadata.
- Identify existing tests and known gaps without changing runtime behavior.

**Exit evidence:** reviewed inventory, source links/paths, behavior matrix, and unresolved questions clearly marked.

### A1 — Contracts and lifecycle consistency
- Define normalized operation outcome vocabulary using existing response contracts where possible.
- Verify before-send versus possibly-sent transport outcomes across place/modify/cancel/basket/split/strategy paths.
- Verify Action Center transitions and idempotent approval handling.
- Add missing deterministic tests before changing shared execution services.

**Exit evidence:** contract tests prove existing behavior and identify any approved compatibility changes.

### A2 — Identity and capability enforcement
- Resolve current account and connection identity model.
- Audit capability declaration versus implementation versus account/session entitlement.
- Eliminate unsafe cross-account/session fallback where evidence demonstrates it exists.
- Keep the plugin interface backwards-compatible unless a versioned migration is required.

**Exit evidence:** mapping matrix and per-plugin contract coverage, with unknown capabilities rejected or reported accurately.

### A3 — Persistence, reconciliation and recovery
- Audit durable order/pending state and reconciliation sources.
- Define safe handling for unknown submission outcomes.
- Verify migrations, restart behavior and read-only recovery.
- Add durable audit evidence only where it solves a demonstrated gap.

**Exit evidence:** deterministic restart/reconciliation tests; no automatic broker writes during recovery.

### A4 — Application lifecycle and operational readiness
- Inventory all long-lived processes, schedulers, sockets, monitors and event subscribers.
- Establish explicit ownership/start/stop/health behavior.
- Separate process liveness from feature readiness.
- Ensure failures are surfaced without disabling unrelated features.

**Exit evidence:** lifecycle and teardown tests, documented feature readiness semantics.

### A5 — Strategy, Flow and AI integration discipline
- Confirm all strategy surfaces share the same server-side order, risk and approval authority.
- Ensure AI-generated recommendations remain proposals until the same deterministic server controls accept them.
- Verify Sandbox-first execution and strategy restart behavior.

**Exit evidence:** cross-surface contract tests proving no strategy or AI path bypasses policy.

## 15. Change-control rules

1. Inspect current implementation and tests before proposing a new abstraction.
2. Make one bounded change per branch/PR; keep documentation, behavior and schema changes separated when practical.
3. Preserve current public API, broker plugin and persisted-data compatibility unless a migration is explicitly designed and tested.
4. No bulk architecture rewrite, speculative package tree, broker adapter rewrite or database replacement.
5. No runtime behavior is considered implemented because this document describes it.
6. Every adopted invariant must have a test at the narrowest authoritative boundary and regression coverage at relevant callers.
7. Keep the upstream mirror and product branch roles separate. Product changes target `line/openalgo-gpl`.
8. Do not introduce a permanent `develop` branch.
9. Keep all implementation changes inside this AGPL-3.0 OpenAlgo repository.
10. Never copy OpenAlgo-derived implementation into MIT QuantX.

## 16. Non-goals for this baseline

- Replacing Flask/React or the current database layout.
- Converting OpenAlgo into a library-only runtime.
- Building a new generic execution engine alongside current services.
- Enabling Live execution, placing real orders, broker API tests or deployment.
- Adding paid APIs, hosted CI, paid infrastructure or external market-data dependencies.
- Introducing a runtime dependency on QuantX.
- Migrating AGPL-covered source into QuantX.
- Claiming account isolation, idempotency, recovery or readiness is complete before code and tests prove it.
