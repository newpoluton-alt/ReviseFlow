# Architecture

ReviseFlow is organized around one constraint: analysis may suggest a mutation,
but it never receives authority to destroy evidence. The source object,
proposal state, reviewer decisions, and exported projection have distinct
lifecycles.

## System boundaries

```mermaid
flowchart TB
    subgraph client["Untrusted client boundary"]
        browser["React application"]
    end

    subgraph service["ReviseFlow service boundary"]
        api["FastAPI<br/>authorization + orchestration"]
        analyzer["Parser, Pandera validation,<br/>deterministic proposal engine"]
        worker["Celery workers<br/>(async boundary)"]
    end

    subgraph durable["Durable data boundary"]
        postgres[("PostgreSQL<br/>datasets, proposals, audit events")]
        object_store[("S3-compatible storage<br/>original source files")]
        redis[("Redis<br/>ephemeral jobs/results")]
    end

    browser --> api
    api --> analyzer
    api --> postgres
    api --> object_store
    api --> redis
    redis --> worker
    worker --> analyzer
    worker --> postgres
    worker --> object_store
```

Redis is not a system of record. A worker retry must be safe because the
database and object store remain authoritative. The MVP invokes analysis in
the API request and includes a runnable worker boundary for the migration to
background jobs.

## Upload and review lifecycle

```mermaid
sequenceDiagram
    actor Reviewer
    participant API
    participant Objects as S3 / MinIO
    participant Analyzer
    participant DB as PostgreSQL

    Reviewer->>API: Upload CSV/XLSX
    API->>API: Enforce size/type, parse shape, and hash bytes
    API->>Objects: Put original at unique immutable key
    API->>DB: Commit dataset + upload audit event
    API->>Objects: Read original and verify its digest
    API->>Analyzer: Parse, validate, profile
    Analyzer-->>API: Ordered cell proposals
    API->>DB: Commit proposals + analysis audit event
    API-->>Reviewer: Dataset + review summary

    Reviewer->>API: Accept/reject IDs or group
    API->>DB: Lock current state and validate transition
    API->>DB: Update proposal state + append chained event
    API-->>Reviewer: Current authoritative state

    Reviewer->>API: Export
    API->>Objects: Read original
    API->>DB: Read accepted proposal state
    API->>API: Apply ordered patch deterministically
    API-->>Reviewer: Derived file
```

In a production asynchronous variant, the upload transaction records a pending
job and an outbox record. A worker claims that record, performs analysis, and
commits proposals idempotently. A broker publish alone must not be the only
evidence that work exists.

## Data model

```mermaid
erDiagram
    DATASET ||--o{ CORRECTION_PROPOSAL : contains
    DATASET ||--o{ AUDIT_EVENT : records

    DATASET {
        uuid id PK
        string original_filename
        string storage_key UK
        string original_sha256
        int row_count
        int column_count
        string status
        timestamp created_at
    }

    CORRECTION_PROPOSAL {
        uuid id PK
        uuid dataset_id FK
        int row_index
        string column_name
        string group_key
        json original_value
        json proposed_value
        string state
        string decided_by
    }

    AUDIT_EVENT {
        uuid id PK
        uuid dataset_id FK
        int sequence
        string event_type
        string actor
        json payload
        string previous_hash
        string event_hash UK
        timestamp created_at
    }
```

## Invariants

1. **Source bytes are immutable.** The dataset points to one unique original
   object and stores its SHA-256 digest. No correction path writes to that key.
2. **A cell has at most one active proposal.** Dataset, row index, and column
   form a uniqueness boundary.
3. **Transitions are explicit.** Pending proposals can be accepted or rejected;
   rollback is a new event and never deletes the earlier decision.
4. **Export is a projection.** It reads the source and current accepted state;
   it does not mutate either.
5. **Events are ordered.** Each dataset has a monotonic event sequence. Each
   event incorporates the prior hash, making gaps or mutation detectable.
6. **Identity reaches the audit record.** When OIDC is required, only a verified
   token subject can become the actor.
7. **Retries converge.** Future worker tasks require stable idempotency keys and
   database constraints before the synchronous path can move off-request.

## Determinism

Proposal generation and export need canonical representations:

- rows use the parsed source order and zero-based data-row index;
- columns retain source order and names;
- JSON values use a stable serialization before hashing;
- proposal groups derive from rule type and column, not random labels;
- multiple accepted patches apply in row/column order;
- an export verifies and returns the source digest and deterministic
  decision-state hash, and records both in its audit event.

An AI adapter must not bypass these rules. It should return schema-validated
candidate values plus model, prompt, policy, and response provenance. The
deterministic proposal layer remains responsible for resolving cells,
normalizing representations, assigning identifiers, and rejecting suggestions
whose `original_value` no longer matches.

## Production evolution

The included Terraform creates protected S3 and RDS foundations, not a complete
runtime. A production topology should add:

- private application compute with workload identity and no static AWS keys;
- an HTTPS load balancer/API gateway, WAF controls, and deliberate CORS policy;
- an RDS proxy or carefully bounded connection pools;
- an outbox-backed worker handoff, dead-letter handling, and idempotent tasks;
- centralized structured logs, metrics, traces, alerts, and audit checkpoints;
- isolated file parsing with resource limits and malware scanning;
- tested backup restoration and object-retention procedures.
