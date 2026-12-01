# ADR 0005: bge-small-en-v1.5 embeddings (384-dim) and bge-reranker-base

- Status: Accepted (2026-12-01, approved by the project owner as decision D5)

## Context
RAG needs good English retrieval on CPU with small vectors.

## Decision
Sentence Transformers with BAAI/bge-small-en-v1.5 (384 dimensions, stored in pgvector with an HNSW cosine index) plus bge-reranker-base for re-ranking. If the model cannot be loaded, search falls back to keyword-only (Postgres full-text) and the API reports `search_mode: keyword_only`.

## Consequences
Runs on CPU, no paid embedding API. The column size is fixed at 384; changing the model needs a re-embedding migration.

## Alternatives considered
Gemini embeddings (paid, network dependent); larger bge-base (slower).
