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
NO_AI=1 DEMO_PASSWORD=... node ai.mjs            # KB + "not configured" AI states (API without a key)
DEMO_PASSWORD=... node ai.mjs                    # KB, Copilot, triage, solutions (API with a model)
DEMO_PASSWORD=... node automation.mjs            # Day 5: approvals, simulated runs, retry, Copilot proposal, ML risk
```

`automation.mjs` also needs trained models (`make train`) and resets the simulated environment.

`ai.mjs` needs a model behind the API. Without a real key, use the scripted test double
(canned replies, for checks only, never for a real deployment):

```bash
python3 e2e/smoke/fake_llm.py 9900
FALLBACK_LLM_BASE_URL=http://127.0.0.1:9900 FALLBACK_LLM_MODEL=scripted-test-double make api
make worker
```

Each step prints `OK` or `FAIL`, then any browser console errors.
Set `CHROME_PATH` if Chrome is not at `/usr/bin/google-chrome`.
