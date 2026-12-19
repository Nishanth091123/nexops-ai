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

## Amendment (2026-12-19, Day 7)
For hosts whose local disk is wiped on every restart (free container plans), a `database`
storage backend was added: every upload and trained model artifact is also written to the
`stored_blobs` table, and a missing local file is restored from there, SHA-256-verified, before it
is read. Reads still go through the same authorised endpoints and the same model checksum check.
This suits a small demo (Postgres free tiers hold about 0.5 to 1 GB); the S3-compatible adapter
remains the choice for real volumes.
