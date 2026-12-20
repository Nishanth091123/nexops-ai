# PraganyaDesk AI design system

Direction: the dark navy support dashboard reference (KPI cards, charts, Copilot side panel).
Tokens are implemented once, as a Tailwind v4 `@theme` block in `frontend/src/styles/tokens.css`,
which also exposes them as CSS variables for charts. Components never use raw hex values.

## 1. Colour tokens

| Token | Hex | Use |
|---|---|---|
| `bg` | `#0B1230` | App background |
| `surface` | `#121A3F` | Cards, panels, sidebar |
| `surface-2` | `#18224D` | Raised elements, table header, inputs |
| `border` | `#24305E` | Card and input borders, dividers |
| `text` | `#E6EAF5` | Primary text (15.3:1 on bg) |
| `text-muted` | `#9AA4C7` | Secondary text, labels (6.2:1 on surface-2) |
| `text-subtle` | `#6B76A0` | Non-text only: disabled icons, chart gridlines (below 4.5:1) |
| `primary` | `#3B82F6` | Focus rings, links on bg, selected states, chart series 1 |
| `primary-strong` | `#2563EB` | Primary button fill (white text 5.2:1) |
| `primary-soft` | `#93C5FD` | Small text on tinted primary backgrounds |
| `ai` | `#8B5CF6` | Everything AI-generated: badges, Copilot accents, suggestion borders |
| `ai-strong` | `#7C3AED` | AI button fill (white text 5.7:1) |
| `ai-soft` | `#C4B5FD` | AI text on dark backgrounds (8.3:1+) |
| `teal` | `#14B8A6` | Success-adjacent info, "resolved", chart series 2 |
| `success` | `#22C55E` | Success states, "within SLA" |
| `warning` | `#F59E0B` | At-risk SLA, pending approval, "Simulated" and "Synthetic" labels |
| `danger` | `#EF4444` | Breached SLA, P1, destructive actions |
| `danger-soft` | `#FCA5A5` | Small danger text on surfaces |

Contrast rule (WCAG 2.1 AA): body text uses `text`, `text-muted` or a `*-soft` colour.
The 500-level brand colours (`primary`, `ai`, `danger`) are for fills, icons, borders and text
of 18px+ only, because they fall to about 3.6–4.6:1 on `surface-2`.

Priority colours: P1 `danger`, P2 `warning`, P3 `primary`, P4 `text-muted`.
SLA states: within `success`, at risk `warning`, breached `danger`, paused `text-muted`.

## 2. Typography
- UI: **Inter** (400, 500, 600, 700). Code, IDs, logs: **JetBrains Mono**.
- Scale (px / line-height): 12/16 caption, 14/20 body (default), 16/24 body-lg, 18/28 h4,
  20/28 h3, 24/32 h2, 30/36 h1 (page title), 36/40 KPI value.
- Numbers in tables and KPIs use `tabular-nums`.

## 3. Spacing, radius, elevation
- 4px grid: 4, 8, 12, 16, 20, 24, 32, 40, 48, 64.
- Radius: 6px inputs and buttons, 10px cards, 14px modals and the Copilot panel, full for pills.
- Elevation is by surface colour plus a 1px `border`; shadows only on overlays (menus, modals).
- Layout: 248px sidebar (72px collapsed), 64px top bar, content max width 1440px, 24px gutters.
  Copilot panel 400px on the right at 1280px+, a full-screen sheet below that.
- Breakpoints: 640, 768, 1024, 1280, 1536.

## 4. Honesty labels (required by the master prompt)
These badges are part of the system, not optional decoration:
- **AI suggestion** (`ai` outline + sparkle icon): any AI output that a person has not accepted.
  Always shows confidence and a "Why?" popover with the reasons.
- **Not verified** (`warning`): Copilot answer with no supporting citation.
- **Synthetic data** (`warning` pill): any chart, table or KPI computed from `is_synthetic` rows.
- **Simulated** (`warning` pill): automation executed against the simulated IT environment.
- **Not configured** (`text-muted` card with a setup link): integration or AI provider without credentials.
  Shows which environment variable is missing, never a fake result.

## 5. Components
Built on shadcn/ui (Radix) primitives, themed with the tokens above.

| Component | Variants / notes |
|---|---|
| Button | primary, secondary (surface-2 + border), ghost, ai, danger; sizes sm 32px, md 36px, lg 40px; loading spinner keeps width |
| Input, Textarea, Select, Combobox | surface-2 fill, border, focus ring 2px `primary`; error text `danger-soft` below with icon |
| Badge / Pill | status, priority, SLA, honesty labels (section 4) |
| KPI card | label, value, delta vs previous period (arrow + %), sparkline; skeleton state; "Synthetic data" pill when applicable |
| Chart card | title, period selector, Recharts chart, accessible data table toggle, empty state |
| Data table | sortable headers, sticky header, row hover, cursor pagination, column visibility, bulk select (engineers) |
| Ticket timeline | comments, internal notes (amber left border, "Internal"), history events, AI events (`ai` border) |
| AI suggestion card | suggested value, confidence bar, reasons, Accept / Edit / Reject; shows who decided after |
| Citation chip | numbered, opens the source chunk with article title and link |
| Copilot panel | conversation, streaming steps ("Searching knowledge base…"), citations, proposed actions as cards needing explicit approval |
| Approval card | workflow, parameters, risk level, requester, Approve / Reject with reason; self-approval disabled with tooltip |
| Toast | success, error, info; errors include the request ID |
| Modal / Sheet / Popover / Tooltip | Radix, focus-trapped, Esc closes |
| Empty state | icon, one sentence, primary action |
| Skeleton | for every async block |

## 6. Screen specs
Every screen defines four states: **loading** (skeletons matching the layout), **empty**
(explains why and offers the next action), **error** (plain message, retry, request ID) and
**success** (the data). Permission-denied shows a 403 page, not a broken screen.

| Screen | Roles | Content |
|---|---|---|
| Sign in / reset password / accept invitation | all | Email + password, lockout message, reset flow; dev mailbox notice when SMTP is not configured |
| Dashboard | engineer, admin | KPI row (open, new today, SLA breached, at risk, avg resolution, CSAT), ticket trend, category split, SLA compliance, team workload, recent activity |
| My tickets | employee | Own tickets, status filter, "New ticket" button, Copilot entry |
| New ticket | employee+ | Title, description, attachments; AI category/priority suggestion appears inline as an "AI suggestion" card; similar tickets and KB articles |
| Ticket queue | engineer, admin | Filterable table (status, priority, SLA, group, assignee, category), saved views, bulk assign |
| Ticket detail | all (scoped) | Header (number, status, priority, SLA timer), timeline, reply / internal note, side panel with AI suggestions, similar tickets, related KB, SLA risk |
| Knowledge base | all (visibility scoped) | Search (shows `hybrid` or `keyword only` mode), categories, article view with rating |
| KB admin | engineer, admin | Article editor, document upload with ingestion status and flagged-chunk count |
| Copilot | all | Full-page version of the Copilot panel with conversation history |
| Automation | engineer, admin | Workflow catalogue, request form, approvals inbox, execution log with steps ("Simulated") |
| Analytics | engineer, admin | Trends, SLA, category and team analytics, CSV export |
| Predictions | engineer, admin | SLA-breach risk list with model version and metrics, or "Model not trained yet" |
| Admin | admin | Users, invitations, roles, departments, categories, assignment groups, SLA policies, integrations (status + test), AI usage and prompts, audit log |
| Notifications | all | Bell menu and list; live updates |

## 7. Accessibility
- WCAG 2.1 AA: contrast per section 1, visible focus on every control, full keyboard use,
  skip-to-content link, landmarks, labelled form fields, `aria-live` for toasts and Copilot streaming.
- Charts always have a text summary and a data-table view.
- Respect `prefers-reduced-motion`.
- Hit targets at least 32px (40px on touch).
