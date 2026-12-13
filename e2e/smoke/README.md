# Browser smoke checks

Real-browser checks of the main flows against a running dev stack with seeded demo data.
They create and change records (tickets, users, roles, categories), so run them on a
development database only. Day 6 turns them into the full Playwright end-to-end suite.

```bash
make seed && make api   # terminal 1 (SEED_DEMO_PASSWORD set)
make web                # terminal 2
cd e2e/smoke && npm i playwright-core
DEMO_PASSWORD=... SHOT_DIR=/tmp node check.mjs   # sign-in, tickets, dashboard, profile, employee limits
DEMO_PASSWORD=... SHOT_DIR=/tmp node admin.mjs   # administration screens and permission checks
```

Each step prints `OK` or `FAIL`, then any browser console errors.
Set `CHROME_PATH` if Chrome is not at `/usr/bin/google-chrome`.
