# ADR 0011: Tailwind, shadcn/ui, Recharts, React Hook Form, Zod, Lucide, Vitest

- Status: Accepted (2026-12-01, approved by the project owner as decision D11)

## Context
The UI must match the dark navy dashboard reference and be accessible.

## Decision
React + TypeScript + Vite, Tailwind with design tokens from docs/design-system, shadcn/ui (Radix) primitives, Recharts, TanStack Query, React Router, React Hook Form + Zod, Lucide icons, Vitest + Testing Library, Playwright for end-to-end.

## Consequences
Accessible primitives and consistent tokens; we own the component code.

## Alternatives considered
MUI / Ant Design (heavier, harder to match the reference).
