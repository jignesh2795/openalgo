# A0 — OpenAlgo Architecture Baseline Inventory

| Field | Value |
|---|---|
| Repository | `jignesh2795/openalgo` |
| Branch under review | `line/openalgo-gpl` |
| Source snapshot | `d4fb84b236e2f68784d5a45073f7c8261fa07bc2` |
| Audit type | Remote source and documentation inspection; read-only with respect to runtime code |
| Disposition | A0 architecture inventory documented; runtime behavior not modified |

## 1. Scope and evidence boundary

This inventory checks the existing OpenAlgo implementation against the proposed [Product-Line Architecture Baseline](ARCHITECTURE-BASELINE.md). It deliberately treats QuantX as an architectural reference only.

- No QuantX implementation, tests, comments, generated output or source files are copied into OpenAlgo.
- No OpenAlgo/AGPL-derived implementation is moved to the separate MIT-licensed QuantX repository.
- No runtime code, public API, broker integration, database schema, migration, order behavior or execution permission is changed by this A0 work.
- No test suite was run. The findings below are based on the inspected source, documentation, Git tree and existing test contents; they are not runtime validation or acceptance PASS evidence.
- A later local validation must name the exact local SHA, commands, exit codes, counts and skips. Missing evidence remains UNKNOWN.

The inventory is bounded to the current product branch and does not attempt a complete line-by-line audit of all broker modules, routes, strategies or migrations.

## 2. Existing architecture and ownership

| Responsibility | Current OpenAlgo owner | Observed role |
|---|---|---|
| Composition and startup | `app.py`, startup helpers | Validates installation configuration, creates the Flask application, registers RESTX and blueprints, initializes databases, loads plugin metadata and restores background services |
| HTTP/API boundary | `restx_api/`, `blueprints/` | Parses requests, applies authentication/session checks and schemas, returns HTTP responses |
| Business orchestration | `services/` | Resolves order mode, routes to Action Center or Sandbox/broker paths, coordinates order/account/data services and normalizes results |
| Broker REST integration | `broker/<broker>/api/`, `mapping/` | Owns vendor authentication, request/response mapping and broker-specific API semantics |
| Broker metadata | `broker/<broker>/plugin.json`, `utils/plugin_loader.py` | Declares broker type, supported exchanges and leverage configuration for startup discovery |
| WebSocket integration | `websocket_proxy/`, `broker/<broker>/streaming/` | Resolves streaming adapters through its own registry/import convention and optional pooling |
| Risk and approval | `services/risk/`, `services/order_router_service.py`, Action Center services | Applies deterministic application-side policy and Semi-Auto approval routing |
| Sandbox | `sandbox/`, sandbox database | Owns simulated orders, fills/trades, positions, funds and settlement; remains separate from broker execution |
| Persistence | `database/`, `upgrade/` | Owns SQLAlchemy/DuckDB records, queries, scoped-session cleanup and the registered upgrade sequence |
| Events and side effects | EventBus, `events/`, `subscribers/` | Publishes normalized events; notifications and other subscribers are not the authoritative order result |
| User experience | `frontend/` | Presents state and initiates workflows; client-side checks do not replace server-side authorization or risk policy |

This is a modular Flask/React application, not a library-only execution kernel. QuantX's package layout should not be transplanted into OpenAlgo as a new parallel `domain/application/ports/adapters` tree.

Primary documentation: [Design principles](20-design-principles/README.md), [directory structure](00-directory-structure/README.md), [service layer](27-service-layer/README.md), [application startup](34-app-startup/README.md).

## 3. Identity model — current facts and gap

The existing model is more specific than a generic account/connection model:

1. `database/user_db.py::User` represents the local OpenAlgo user.
2. `database/auth_db.py::ApiKeys` binds an API key to one unique local `user_id`; the order-mode value is stored with that API-key row.
3. `database/auth_db.py::Auth` stores the active broker session for the OpenAlgo user: broker identifier, encrypted auth/feed token, revocation state and optional broker-reported account/client id in its `user_id` column.
4. `get_session_identity()` returns token, broker and broker account/client id from one coherent read of that Auth row.
5. `ActiveSession` tracks browser/device sessions separately.
6. `database/broker_keys_db.py::BrokerKey` stores one application-credential row per broker. Broker login state is persisted separately.

**Important gap:** the reviewed auth and key schemas do not contain a separate durable broker-connection identifier or a general multi-connection account registry. The WebSocket pools are keyed by broker and local OpenAlgo user and are process-local; they are not a durable connection registry.

**Architecture disposition:** preserve the existing coherent `get_session_identity()` behavior. Do not add a generic connection registry or schema field just to mirror QuantX. First establish a concrete requirement for multiple simultaneous broker connections, reconnect generations or explicit connection routing; then design a compatible migration and caller transition if needed.

Source: `database/auth_db.py`, `database/broker_keys_db.py`, `database/user_db.py`, `websocket_proxy/broker_factory.py`.

## 4. Broker plugin metadata and adapter boundaries

### 4.1 Manifest inventory

The product branch's `broker/` Git tree was inspected recursively. It contains **39 broker directories, each with a `plugin.json` manifest**. The exact manifest inventory is:

`aliceblue`, `angel`, `arrow`, `compositedge`, `definedge`, `deltaexchange`, `dhan`, `dhan_sandbox`, `firstock`, `fivepaisa`, `fivepaisaxts`, `flattrade`, `fyers`, `groww`, `hdfcsecurities`, `hdfcsky`, `ibulls`, `iifl`, `iiflcapital`, `indmoney`, `jainamxts`, `kotak`, `motilal`, `mstock`, `nubra`, `nuvama`, `paytm`, `pocketful`, `rmoney`, `rupeezy`, `sahi`, `samco`, `shoonya`, `tradejini`, `tradesmart`, `upstox`, `wisdom`, `zebu`, `zerodha`.

Two architecture pages said 38. This PR corrects both to 39. The code tree and manifest count, rather than an old prose count, are the evidence for the correction.

### 4.2 What the manifest currently means

`utils/plugin_loader.py::load_broker_capabilities()` reads broker manifests at startup and includes a broker when `supported_exchanges` is present. The cached record currently exposes:

- broker name;
- broker type (defaulting to `IN_stock` when omitted);
- supported exchanges;
- leverage configuration.

This is useful broker/market metadata. It is **not** a universal per-operation capability contract proving that a particular account can place every order type, modify/cancel orders, use GTT, access a depth level or obtain a data entitlement.

### 4.3 REST and WebSocket adapters are distinct today

- REST order/data services dynamically import broker modules such as `broker.<broker>.api.order_api`; order workflows remain coordinated by `services/`.
- WebSocket streaming uses `websocket_proxy/broker_factory.py`, which has a separate adapter class registry, module/class naming convention and legacy fallback.
- WebSocket pools are keyed by broker and local OpenAlgo user. Their process-local state is not an authoritative broker-account or durable connection identity.

**Architecture disposition:** retain these existing boundaries. A0 does not recommend merging the REST and streaming adapter factories. A future capability audit should compare manifest declarations, actual imported methods, broker/account entitlements and the specific operation being requested.

Sources: `utils/plugin_loader.py`, `broker/*/plugin.json`, `services/place_order_service.py`, `websocket_proxy/broker_factory.py`.

## 5. Order path, approval and lifecycle evidence

### 5.1 Normal request path

The public PlaceOrder resource validates the request with `OrderSchema` and delegates to `services.place_order_service.place_order()`. The service checks Semi-Auto routing, validates order data, resolves the broker token/broker for API-key calls, and delegates vendor-specific behavior to the broker module. Other order families have corresponding services for smart, basket, split, options and GTT flows.

### 5.2 Fail-closed order-mode and approval behavior

- `services/order_router_service.py::order_mode_for_api_key()` resolves the API key's local user and order mode.
- `database/auth_db.py::get_order_mode()` returns `UNKNOWN` when the row cannot be read, is missing or contains an unsupported value; UNKNOWN is not cached.
- The order router refuses the operation when mode is unreadable rather than treating it as Auto.
- Semi-Auto creates a durable `PendingOrder` in the Action Center. Approval/rejection transitions use conditional database updates to prevent concurrent approval and rejection from both winning.
- `claim_pending_order_for_execution()` atomically changes `broker_status` from empty to `submitting` only for an approved item. Only the caller that wins the conditional update may send; a second approval cannot resend an already-claimed item.
- A row left in `submitting` is not automatically resubmitted. The Action Center UI tells the operator to inspect the broker order book and not place the order again while the outcome is unclear.

These are valuable OpenAlgo-native safety mechanisms and should be extended, not replaced with an independent execution state machine.

### 5.3 Confirmed A1 finding: Action Center can collapse an unknown write into `rejected`

The ordinary PlaceOrder service has a transport-level distinction between a write known not to have left OpenAlgo and a write that may have reached the broker but whose response was lost:

- `utils/httpx_client.py::watch_for_unanswered_writes()` records a possibly-sent write whose response was lost.
- `services/place_order_service.py` converts that condition into `UNANSWERED_ORDER_MESSAGE` and HTTP 502. The message explicitly says the order may have been placed and the broker order book must be checked before another order is sent.
- `test/test_unanswered_order_writes.py` tests this service-level behavior with fake transports and asserts that the POST is not retried.

The Action Center execution path currently loses that distinction:

1. `services/pending_order_execution_service.py::execute_approved_order()` wins the `submitting` claim and dispatches the approved request through the normal order service.
2. For an unsuccessful result, it special-cases a recorded pre-send broker-pacer refusal (HTTP 429 plus `RefusalRecorder`) so the item can safely return to pending.
3. Other non-success results are written to `PendingOrder.broker_status` as `rejected`, including the PlaceOrder service's possible-send HTTP 502 result.
4. The frontend's `isClaimed()` / `isSendNotConfirmed()` logic recognizes the unresolved state only when the order remains `status === 'approved'` and `broker_status === 'submitting'`. The 502-to-`rejected` mapping therefore removes the explicit “Status unclear / check the order book / do not place again” presentation.

**Impact, stated narrowly:** this does not make the Action Center automatically resend the order—the conditional claim requires `broker_status IS NULL`, and the non-null rejected value prevents another claim. It does, however, misclassify a possibly accepted broker write as a conclusive rejection and hides the UI's unresolved-outcome warning. That is an evidence/state-model defect with a duplicate-manual-submission risk if the operator interprets the rejection as proof that nothing reached the broker.

**Required A1 work before changing behavior:**

- Add deterministic Action Center service tests for a possibly-sent PlaceOrder result (including a broker adapter that catches the transport failure and returns an error).
- Prove pre-send refusal, definite broker rejection, invalid/capability refusal and possibly-sent unknown outcomes remain distinct.
- Define the canonical persisted representation for an unresolved Action Center send and align server serialization and UI display/controls with it.
- Preserve the no-automatic-resend invariant. Never infer safe retry from a generic HTTP status alone; the outcome classification must be backed by the transport/service evidence.
- Re-run existing Action Center, unanswered-write, basket/split, GTT and relevant strategy tests at the exact code SHA before accepting a runtime change.

The current `test/test_pending_order_execution_service.py` exercises order dispatch, multi-order summaries, GTT capability failure and notification isolation; it does not include a test that carries the unanswered PlaceOrder outcome through the Action Center state update. This gap should be closed before a runtime fix is merged.

Source: `utils/httpx_client.py`, `services/place_order_service.py`, `services/pending_order_execution_service.py`, `database/action_center_db.py`, `frontend/src/pages/ActionCenter.tsx`, `test/test_unanswered_order_writes.py`, `test/test_pending_order_execution_service.py`.

## 6. Persistence, migrations and process lifecycle

- The documented persistence model has six workload stores: main SQLite, traffic SQLite, latency SQLite, health SQLite, sandbox SQLite and Historify DuckDB.
- Action Center records are in the main database; simulated orders and positions are isolated in the sandbox store.
- There is no general Alembic migration layer in this branch. Schema changes must use an idempotent script under `upgrade/`, be registered in `upgrade/migrate_all.py`, provide the documented status behavior and be tested on fresh and populated databases.
- SQLAlchemy scoped-session removal is registered through `app.py`. New database sessions must join that teardown inventory or provide an explicit closing lifecycle.
- Startup validates installation secrets before importing security/database modules, then builds the Flask application and runs `setup_environment()` for database initialization, plugin metadata, schedulers, strategy/Flow/Historify restoration, sandbox workers and other configured services.
- Production process behavior is process-aware: the documented Gunicorn configuration uses one worker per instance, while the WebSocket proxy can run in a child process. Process-local caches, singletons and adapter pools are not cross-process coordination or durability mechanisms.

Sources: `docs/design/18-database-structure/README.md`, `docs/design/34-app-startup/README.md`, `upgrade/migrate_all.py`, `app.py`.

## 7. QuantX reference disposition

The following themes are useful design references, but OpenAlgo keeps its own application contracts and source layout:

| QuantX reference theme | OpenAlgo adaptation |
|---|---|
| Integration boundaries and vendor isolation | Keep broker request/response mapping inside `broker/<broker>/`; keep product orchestration in existing services |
| Explicit account and connection identity | Reuse local user/API-key and coherent broker-session identity; add durable connection identity only for a demonstrated multi-connection requirement |
| Capability-based adapter reasoning | Extend the current manifest and adapter checks with evidence about actual operation support and per-account entitlement; do not assume plugin presence is enough |
| Evidence-based readiness/recovery | Scope readiness to OpenAlgo's application features and existing startup owners; do not import QuantX runtime abstractions |
| Explicit market context | Preserve exchange/segment/instrument context in current OpenAlgo contracts; do not transplant QuantX's market package tree |
| Programmatic library scope | Not directly transferable: OpenAlgo remains a Flask/React application with API, UI, sandbox, strategies and integrations |

QuantX is a separate MIT-licensed repository. No code dependency or source transfer is introduced.

## 8. Prioritized adoption decisions

| Priority | Work | Disposition |
|---|---|---|
| A1 | Action Center unknown-write outcome handling | Highest priority. Design and test the state transition before changing runtime behavior |
| A2 | Broker capability evidence | Inventory manifest declarations versus actual REST/streaming methods and per-account entitlements |
| A3 | Account/connection identity | Preserve coherent current session reads; add durable identity only with a demonstrated need |
| A4 | Persistence and recovery | Audit pending states, restart handling and broker/local reconciliation without automatic broker writes |
| A5 | Strategy/Flow/AI enforcement | Verify all strategy surfaces use the same server-side validation, risk and approval authority |
| A6 | Startup/readiness ownership | Separate process liveness from feature readiness; do not block unrelated read-only features for an optional broker outage |

## 9. A0 result and limitations

**A0 architecture inventory: documented from the remote product-branch source snapshot.** This is not a test PASS and does not certify all runtime behavior.

Confirmed in this pass:
- Existing OpenAlgo module ownership and primary request/execution/persistence boundaries.
- Current local-user, broker-session and browser-session identity representation.
- 39 broker `plugin.json` manifests.
- Independent REST and WebSocket adapter resolution mechanisms.
- Existing Action Center conditional approval claim and no-automatic-resend protection.
- The Action Center possibly-sent PlaceOrder outcome classification gap described in §5.3.

Still UNKNOWN / not completed in this pass:
- Exhaustive operation-capability coverage for every broker, account and exchange.
- Full route-by-route consistency of order lifecycle outcomes across place, modify, cancel, basket, split, multi-order and GTT.
- All broker-specific reconciliation semantics and authoritative broker order-book recovery.
- Full startup failure-injection and process-restart validation.
- Full local Windows test suite at the source snapshot or at the eventual PR head.

No runtime tests were run from GitHub source inspection. The next behavioral change must be made on a focused branch with deterministic fake-broker tests, then validated locally by the repository owner at the exact candidate SHA.
