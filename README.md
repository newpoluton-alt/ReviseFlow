# ReviseFlow

**Reversible data-quality review for CSV and Excel files.**

ReviseFlow turns a risky “clean this spreadsheet” operation into an explicit
review workflow. It preserves the uploaded source, identifies suspicious cells,
proposes deterministic corrections, and records every accept, reject, and
rollback decision in a tamper-evident audit chain.

The project is a portfolio-grade vertical slice of a larger AI-assisted data
quality platform: React and TypeScript in the browser, FastAPI and Pandera for
the API, PostgreSQL for workflow state, S3-compatible object storage for the
original source, and a Celery/Redis worker boundary for longer-running analysis.

> **MVP status:** the current correction engine is deterministic and
> heuristic-based; it is not connected to an external language model.
> AI-generated suggestions with provenance and policy guardrails are on the
> roadmap. Review, per-cell/group decisions, rollback, export, source
> preservation, OIDC token validation, and hash-chained audit events are the
> core implemented workflow.

## Why this project

Most preprocessing scripts overwrite a file or produce a new file with little
explanation. That is uncomfortable when a corrected value affects reporting,
operations, or model training. ReviseFlow treats a correction as a proposal,
not a fact:

- the source file is stored once and verified against its SHA-256 digest;
- analysis produces explicit `before → after` cell proposals;
- a reviewer accepts or rejects a cell, a selected set, or a proposal group;
- rollback adds a new decision instead of erasing history;
- export deterministically applies the accepted proposal state to the source;
- audit events are append-only through the application and linked by hashes.

## Architecture

```mermaid
flowchart LR
    reviewer["Reviewer"] --> web["React review workspace"]
    idp["OIDC identity provider"] -. "JWT / JWKS" .-> api
    web -->|"REST + file upload"| api["FastAPI API"]
    api --> validation["Pandera + deterministic analyzer"]
    api --> db[("PostgreSQL<br/>workflow + audit")]
    api --> objects[("S3 / MinIO<br/>original source")]
    api --> broker[("Redis")]
    broker --> worker["Celery worker boundary"]
    worker --> validation
    validation -->|"cell proposals"| db
```

The API is authoritative for proposal state. The original source remains in
object storage, while exports are materialized on demand; PostgreSQL stores the
source identity and SHA-256 digest, proposals, reviewer decisions, and a
per-dataset audit hash chain. The worker is deployed and ready for asynchronous
tasks, while the MVP upload/analysis path currently runs synchronously. See
[the architecture notes](docs/architecture.md) for invariants, boundaries, and
the production evolution path.

## What you can demo

1. Upload a `.csv` or `.xlsx` file, such as the synthetic
   [`examples/customer-accounts.csv`](examples/customer-accounts.csv) fixture.
2. Review inferred issues such as whitespace, blank markers, boolean/date/email
   normalization, numeric coercion, semantic range violations, and outliers.
3. Compare original and proposed values with confidence and issue metadata.
4. Accept or reject individual changes or a complete proposal group.
5. Roll an accepted change back without deleting the earlier decision.
6. Export a corrected file derived from the untouched source.
7. Inspect the ordered audit trail for the dataset.

The frontend includes a representative demo state so the review experience is
visible even before a backend is running; connection status makes that fallback
explicit.

## Quick start

Requirements: Docker Engine with Compose v2, `make`, and approximately 2 GB of
free memory.

```bash
cp .env.example .env
docker compose up --build
```

Or use the convenience target:

```bash
make up
```

Once health checks pass:

- review UI: [http://localhost:5173](http://localhost:5173)
- OpenAPI: [http://localhost:8000/docs](http://localhost:8000/docs)
- API health: [http://localhost:8000/health](http://localhost:8000/health)
- MinIO console: [http://localhost:9001](http://localhost:9001)

The defaults in `.env.example` are intentionally local-only. Change every
credential before using a shared environment. The loopback-bound Compose stack,
including its standalone MinIO service, is an evaluation environment rather
than a production deployment. `docker compose down` preserves named volumes;
inspect and back up data before intentionally removing them.

### Run checks

Local checks additionally require Python 3.11+, Node.js 22+, and Terraform
1.6+. Install the application dependencies, run the quality gate, then
initialize providers for Terraform's schema-aware validation:

```bash
make dev-install
make check
make tf-init
make tf-validate
```

## API overview

All workflow routes are under `/api/v1`; the generated OpenAPI document is the
source of truth for request and response schemas.

| Method | Route | Purpose |
| --- | --- | --- |
| `POST` | `/datasets` | Upload, preserve, parse, validate, and analyze a CSV/XLSX file |
| `GET` | `/datasets` | List datasets and review status |
| `GET` | `/datasets/{id}/review` | Load proposals, summary, and audit history |
| `POST` | `/datasets/{id}/changes/accept` | Accept selected cell changes |
| `POST` | `/datasets/{id}/changes/reject` | Reject selected cell changes |
| `POST` | `/datasets/{id}/proposal-groups/decision` | Accept or reject a complete proposal group |
| `POST` | `/datasets/{id}/proposal-groups/rollback` | Roll back the accepted cells in a proposal group |
| `POST` | `/datasets/{id}/rollback` | Roll back an acceptance event without erasing it |
| `GET` | `/datasets/{id}/export` | Materialize the current accepted state as a download |
| `GET` | `/datasets/{id}/original` | Download the preserved original file |
| `GET` | `/datasets/{id}/audit-events/verify` | Verify audit-event sequence and hash continuity |
| `GET` | `/health` | Report API liveness |

Example upload:

```bash
curl --fail-with-body \
  --form "file=@./examples/customer-accounts.csv" \
  http://localhost:8000/api/v1/datasets
```

## Authentication

Authentication is off by default for a frictionless local demo. To validate
OIDC access tokens, set:

```dotenv
AUTH_REQUIRED=true
OIDC_ISSUER=https://id.example.com/
OIDC_AUDIENCE=reviseflow-api
OIDC_JWKS_URL=https://id.example.com/.well-known/jwks.json
```

Production clients should send `Authorization: Bearer <token>`. The API uses
the verified subject as the audit actor. `DEVELOPMENT_ACTOR` exists only for
local unauthenticated mode and must not be treated as an identity control.

## Integrity and security principles

- **Preserve the source.** Correction state never overwrites the original
  object. Local MinIO and the AWS reference enable versioning and retention.
- **Make changes reproducible.** A proposal identifies a row, column, original
  value, proposed value, rule, confidence, and stable group.
- **Append decisions.** Audit events include actor, time, prior-event hash, and
  event hash. ORM guards reject audit updates/deletes.
- **Keep authority human.** No suggestion is applied until explicitly accepted.
- **Minimize access.** The AWS reference keeps RDS private and emits a scoped
  runtime IAM policy that cannot delete object versions.
- **Fail within limits.** Upload size is bounded and file types are allowlisted;
  additional malware scanning and decompression limits are production work.

Hash chaining detects unexpected mutation when the chain is independently
verified, but a database administrator can still alter both rows and hashes.
For regulated evidence, stream signed events to an independently controlled
WORM sink. Read [the threat model](docs/threat-model.md) and
[security policy](SECURITY.md) before exposing the service.

## AWS reference deployment

[`infra/terraform`](infra/terraform/README.md) provisions the durable data layer:

- a DNS-enabled VPC across two or three availability zones;
- private application/data subnets and an S3 gateway endpoint;
- a private encrypted RDS PostgreSQL instance whose password is generated into
  AWS Secrets Manager;
- an S3 bucket with versioning, KMS encryption, public-access blocking,
  TLS-only access, lifecycle policy, and governance-mode Object Lock;
- security groups and a least-privilege storage IAM policy to attach to a
  separately selected application runtime.

It deliberately leaves compute, ingress, TLS certificates, DNS, monitoring,
and CI/CD as deployment-specific decisions. Review costs and protection
settings before applying.

## Roadmap

- move upload analysis onto Celery and expose job progress;
- accept organization-authored Pandera/Great Expectations rules;
- add an LLM proposal adapter with model/prompt/version provenance and strict
  structured-output validation;
- isolate untrusted spreadsheet parsing and add antivirus/content scanning;
- add dataset-level RBAC, tenant boundaries, and OIDC role mapping;
- generate signed audit checkpoints into an independent retention-locked sink;
- add large-file streaming, pagination, and columnar preview;
- deploy the application runtime with TLS, autoscaling, observability, and
  disaster-recovery exercises.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Architectural changes should preserve
the invariants in [docs/architecture.md](docs/architecture.md): immutable
source bytes, explicit proposal state, deterministic export, and append-only
decision history.

## Suggested GitHub metadata

**Description:** `Reversible, auditable data-quality review for CSV and Excel`

**Topics:** `data-quality`, `fastapi`, `react`, `typescript`, `postgresql`,
`pandera`, `celery`, `minio`, `audit-log`, `human-in-the-loop`

## License

[MIT](LICENSE)
