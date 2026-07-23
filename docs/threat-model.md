# Threat model

This document records the security assumptions for the MVP. It is not a
certification or a claim that ReviseFlow is ready for regulated production use.

## Protected assets

- original and exported dataset contents;
- proposal and reviewer-decision integrity;
- the actor identity associated with a decision;
- OIDC tokens and cloud credentials;
- database and object-store availability;
- audit-event ordering and hash continuity.

## Trust boundaries

Uploads, filenames, spreadsheet contents, HTTP headers, and bearer tokens are
untrusted. The API is the policy-enforcement boundary. PostgreSQL and object
storage are trusted systems of record; Redis is an ephemeral transport. Cloud
administrators and database administrators remain privileged actors.

## Primary threats and controls

| Threat | Current control | Residual risk / next control |
| --- | --- | --- |
| Oversized or unsupported upload | Request-size bound and CSV/XLSX allowlist | Add proxy limits, archive/decompression limits, and per-tenant quotas |
| Malicious spreadsheet parser input | Library parsing with bounded upload size | Parse in an isolated, resource-limited worker and scan content |
| Formula injection in export | Treat values as data during transformation | Prefix dangerous CSV formula cells or provide an explicit export policy |
| Source replacement | Unique object key, versioned storage, and SHA-256 verification on every read | Checkpoint the digest externally and alert on verification failures |
| Silent audit mutation | Append-only ORM guards and per-dataset hash chain | Restrict DB roles and publish signed checkpoints to an independent WORM sink |
| Unauthorized review action | Optional OIDC JWT validation | Enable auth by default outside development; map roles and dataset tenancy |
| Token confusion | Issuer, audience, signature, expiry, and an explicit algorithm allowlist | Narrow algorithms to the identity-provider policy; bound JWKS caching/failure behavior; test multi-issuer denial |
| Cross-tenant data access | Opaque dataset IDs | Add tenant ownership to every query and database row-level policies |
| Object credential theft | Environment-based local credentials; scoped AWS IAM policy | Use workload identity, short sessions, KMS grants, and secret rotation |
| Broker message replay | Broker is not authoritative | Use signed/idempotent tasks, an outbox, and database uniqueness constraints |
| Spreadsheet data in logs | No need to log cell values | Add structured redaction tests and prohibit payload/body logging |
| Resource exhaustion | File-size limit | Add rate limits, row/column limits, timeouts, concurrency and memory caps |

## Audit-chain limitations

A hash chain is tamper-evident only when a verifier knows a trustworthy chain
head. A sufficiently privileged database operator can rewrite all events and
recompute hashes. Production deployments that require non-repudiation should
periodically sign chain heads with a separately controlled key and publish them
to retention-locked storage or an external transparency service.

S3 governance Object Lock prevents ordinary deletion during retention, but a
principal with bypass permission can override it. Compliance mode may be
appropriate where policy and recovery procedures justify the operational risk.

## Deployment checklist

- require OIDC and remove the unauthenticated development actor;
- use HTTPS only and set an exact CORS allowlist;
- put PostgreSQL and workers in private subnets;
- use workload identity instead of static object-storage credentials;
- separate migration, runtime, and audit-reader database roles;
- test restore from RDS backup and object versions;
- set log retention, redaction, metrics, alerts, and an incident owner;
- document dataset retention/deletion policy and legal-hold behavior;
- scan dependencies and container images in CI;
- run application, API authorization, and infrastructure security tests.
