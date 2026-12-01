# ADR 0008: S3-compatible object storage

- Status: Accepted (2026-12-01, approved by the project owner as decision D8)

## Context
Attachments and KB documents need durable storage outside the container.

## Decision
A storage interface with a local-disk adapter for development and an S3-compatible adapter (MinIO, Cloudflare R2, GCS interop) for deployment. Uploads are size-limited, type-checked by content, and served only through authorised endpoints.

## Consequences
Same code path everywhere; no public buckets.

## Alternatives considered
Storing files in Postgres.
