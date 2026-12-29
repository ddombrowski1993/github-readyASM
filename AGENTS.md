# Field Planner release handoff

The existing React Render service deploys from GitHub `field-planner-2.0`. The independent Streamlit site uses `main`. Keep them separate.

- Work and test in isolation. Check the latest remote deployment tip before integrating. Preserve local work and create a recovery checkpoint.
- Before handoff, build the production frontend, run applicable regressions and rehearse migration and startup changes on disposable PostgreSQL. Resolve required permissions and any operator setup before calling a release ready.
- When the user authorizes publishing for Render, push the exact tested SHA to `refs/heads/field-planner-2.0` on origin using a non-forced fast-forward. A feature branch alone is insufficient. If the target advanced, reconcile and retest first. Never push without authorization.
- From the clean tested checkout run `python3 deploy/check_handoff.py TESTED_COMMIT` with the actual tested SHA. A mismatch or unreachable remote blocks a ready claim. Report the verified SHA. The user's normal remaining step is Manual Deploy → Deploy latest commit.
- Distinguish ready from live. After deployment verify the service revision and health, then check the changed workflow where authorized. Do not assume a successful push or a green health check proves the new pages are live.
