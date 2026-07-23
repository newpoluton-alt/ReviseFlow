# Contributing

Thanks for helping improve ReviseFlow. Keep changes small, explain the user or
operator outcome, and preserve the project's data-integrity invariants.

## Development setup

The simplest path is the containerized stack:

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps
```

For local checks, install Python 3.11+, a current Node.js 22+ release, and
Terraform 1.6+:

```bash
make dev-install
make test
make lint
```

Validate platform files with:

```bash
docker compose config --quiet
terraform -chdir=infra/terraform fmt -check -recursive
terraform -chdir=infra/terraform init -backend=false
terraform -chdir=infra/terraform validate
```

## Change expectations

- Add tests for behavior changes and failure paths.
- Do not mutate or delete original file objects.
- Model rollback as a new transition and audit event.
- Keep export derivation deterministic and verify the source digest.
- Do not allow AI or heuristic suggestions to skip validation or human review.
- Never commit credentials, real customer data, Terraform state, or token
  material.
- Update OpenAPI-facing docs and architecture notes when a contract changes.

For schema changes, include an explicit migration before treating the service
as deployable beyond the MVP. Startup-time table creation is development
convenience, not a production migration strategy.

## Pull requests

Describe the motivation, risk, test evidence, and any migration or rollback
steps. UI changes should include a screenshot. Security-sensitive changes
should explain the trust boundary and negative tests without publishing active
secrets or real exploit data.

Use conventional, imperative commit subjects when practical, for example:

```text
Add idempotency key to proposal decisions
```
