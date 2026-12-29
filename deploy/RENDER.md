# Field Planner 2.0 on the existing Render service

This configuration serves the React application at https://github-readyasm.onrender.com and links to the original Streamlit workflows below `/legacy/`. It uses the existing Python Render service and the existing Render PostgreSQL database. Both Python listeners bind to loopback. The Node gateway is the only public listener. Keep the independent Streamlit deployment on `main` and Neon.

| Render setting | Value |
| --- | --- |
| Branch | `field-planner-2.0` |
| Root Directory | Leave blank |
| Build Command | `bash deploy/build.sh` |
| Start Command | `node deploy/serve.mjs` |
| Health Check Path | `/healthz` |
| Auto-Deploy | Off |
| `FIELD_PLANNER_ENV` | `production` |
| `FIELD_PLANNER_DATABASE_INSTANCE_ID` | `field-planner-production` |
| `FIELD_PLANNER_API_ORIGIN` | `https://github-readyasm.onrender.com` |
| `PYTHON_VERSION` | `3.12.16` |
| `NODE_VERSION` | `22.22.2` |
| `DATABASE_URL` | Paste the fresh **Internal Database URL** from `field-planner-db` directly into Render |
| `PORT` | Use the port provided by Render |

The shell build installs the pinned Python serving dependencies, runs npm from the React lockfile, and checks that the production entry page exists. The start command starts both Python applications, forwards only the Streamlit WebSocket endpoint for the configured origin, and stops the whole service if either child exits. The health endpoint checks the API's PostgreSQL connection and Streamlit's health endpoint. The original Streamlit setting for XSRF protection is enabled. React sessions use an opaque HttpOnly cookie with SameSite=Strict and Secure on HTTPS. Streamlit validates the database-backed session on reruns. The fallback login, registration and password recovery still use the existing Streamlit forms.

## Database preparation

1. In **field-planner-db → Info → Credential Rotation**, create a fresh default credential. Copy its **External Database URL** to the Windows clipboard privately. The existing two exposed passwords must be revoked. Do not paste a URL in GitHub, chat, or a shell command.
2. From an Ubuntu checkout of the modernization branch with its Python dependencies installed, run:

   ```bash
   python deploy/windows_database.py
   ```

   A result that says the migrations are pending is expected before the first apply. The permission preflight must pass. The helper validates the endpoint type, database name, instance ID, workspace privileges and historical role dependencies. It runs this initial check in a read-only transaction.
3. While the current site is still live, go to **field-planner-db → Recovery → Create export** and download the completed `.dir.tar.gz`. Keep it in a private folder outside Git. Extract it in that folder. Run PostgreSQL 18's `pg_restore --list` against the extracted directory containing `toc.dat` to verify the archive before applying SQL.
4. Once an authorized operator approves applying the additive SQL, use the same clipboard method and run:

   ```bash
   python deploy/windows_database.py --apply
   python deploy/windows_database.py
   ```

   This applies `react_api_sessions.sql` and `react_attachment_content.sql` in one transaction. The former creates a session table; the latter creates per-workspace attachment payload tables beside the existing metadata. It makes no schedule, assignment, account or attachment-metadata changes. The final read-only command should report the session table present and attachment storage ready in all existing workspaces.
5. Put the fresh **Internal Database URL** into the existing Render web service. Confirm that the current site works on the fresh credential before revoking the ones shared in chat. Render's documented deletion of the original credential revokes its login and preserves its role and owned objects. A later credential can be removed only after confirming it holds no needed objects or grants and other consumers are using the fresh credential. If the preflight reports ownership or inheritance involving that later role, resolve it with the database administrator first. Never drop the original owning role.

## Personal Site Visits on existing workspaces

The public React bundles for Site Visits matched the `fc4115d` build when the upgrade warning was investigated. The older public health response did not identify its Python revision. The warning is an API 409 after workspace authorization when PostgreSQL cannot resolve `personal_routes` in the selected schema. Registration and the demonstration setup installed [the personal tables](../database_migrations/react_personal_visits.sql). The standard session and attachment preflight, build and startup never upgraded existing workspaces. A healthy public endpoint alone cannot confirm the cause in a particular workspace.

1. Check the active deploy commit in Render and the selected workspace with its existing authorized account. Verify Site Visits is enabled. Inspect the authenticated personal GET for the selected date. A 401 requires sign-in, a 403 requires module or workspace access, and a 409 with the upgrade message requires schema inspection. Do not create a replacement account.
2. In the existing private environment use the application role and `python deploy/database.py --personal-visits` (or the private Windows method above with `python deploy/windows_database.py --personal-visits`). This read-only check verifies database identity, permissions, PostgreSQL 15+, and all three personal tables, column types and keys in every workspace. Exit 0 means ready. Exit 2 means incomplete. For other errors, missing annual tables or incompatible existing objects, stop and investigate. Never put connection strings in a ticket, command line or repository.
3. Before any production changes, obtain explicit approval and a fresh private recovery export of the existing Render database. Record its timestamp, database identity and successful completion. Verify the archive is readable with `pg_restore --list` for a custom dump, including public accounts, workspace store and site visit data and attachment tables. Confirm the recovery procedure with the owner. Preserve the export outside Git. Retain counts for comparison. Rehearse on disposable data with `tests/test_personal_visits.py::test_existing_workspace_release`.
4. Only if required, with a verified backup and migration approval, repeat the same personal command with `--apply`. It creates only missing personal tables, sequences, keys and indexes. It uses one transaction, a five second lock timeout and a 45 second statement timeout. A failed validation rolls back. Repeat without `--apply`, require all workspaces ready, compare counts and verify the existing signed-in account gets a successful personal response. Leave the additive tables intact if rolling back application code. Never drop tables or restore over live records automatically.
5. Separately authorize a manual deploy of the verified `field-planner-2.0` commit on the existing service. Compare the first twelve commit characters to the new `X-Field-Planner-Build` response header on `/api/health` and the loaded assets to the build. Sign in to the original workspace, check Plan Visits and its annual records, open Plan My Route and Today's Visits, and verify the personal request returns 200 and the inventory map loads. With permission, save a private route, reload and reopen it. Use only genuine visits for live check-ins. If any check fails, retain logs without addresses or credentials and pause the release.

## GPS storage for Field Planner 2.0

This scope is opt-in. The usual preflight and the original migration command retain their existing scope. Running the build, starting the application or pushing a branch does not apply GPS SQL.

1. Use the existing verified database identity and private connection method from Database preparation. Run `python deploy/windows_database.py --gps` for a read-only check. This selects the same workspace schemas as [gps.sql](../database_migrations/gps.sql) and inspects the five GPS tables, expected column names and four named indexes. Exit code 2 means setup is pending. A failed identity or privilege check must be resolved before any apply.
2. Only with migration authorization and a verified private recovery export, run `python deploy/windows_database.py --gps --apply`. This applies GPS SQL alone in one transaction, with the existing lock and statement timeouts. Incomplete post-apply verification rolls back the transaction. Keep the connection string out of Git, command arguments and logs.
3. Repeat the read-only GPS check. Expect every store workspace ready and exit code 0. React registration and explicit workspace maintenance run the same SQL for just the selected workspace. For schemas created outside those paths, repeat the preflight. In an already configured authorized environment, the equivalent entry point is `python deploy/database.py --gps` with the same optional apply switch.
4. Follow the [GPS acceptance and recovery checklist](../docs/gps-and-report-exports.md) before and after an authorized deployment. An unmigrated workspace shows Setup required. Disabling GPS preserves the tables and original evidence.

## New Site Turnover Survey on existing workspaces

The survey page reports unavailable storage when an authorized store workspace lacks its survey table. New workspace provisioning installs it. A Git push, build or manual web deploy does not install it in existing workspaces.

1. Run `python deploy/windows_database.py --turnover` through the private Windows connection procedure above, or `python deploy/database.py --turnover` in an already configured private environment. This checks identity, permissions, the shared template table and each store workspace's survey columns, keys and named indexes. The check reports counts only. Exit 2 indicates pending storage. Investigate any identity, permissions or connectivity error before proceeding.
2. Obtain explicit approval and verify a fresh recovery export from the correct database. Keep backups and connection details outside the repository. Check the archive with PostgreSQL 18's `pg_restore --list` and verify it includes public accounts and the expected workspace tables.
3. Only after both checks, repeat the selected command with `--turnover --apply`. It runs only [the survey SQL](../database_migrations/react_turnover_v1.sql) in a transaction. If the verification fails, the transaction rolls back. Do not run the default migration as a substitute.
4. Repeat the read-only check. Expect the template table and every store workspace ready. Retry **Additional Tools → New Site Turnover Survey** and check the existing area and authorized management views. Keep the original questionnaire JSON together with the matching application version for recovery.

The isolated [release test](../tests/test_turnover_deployment.py) covers the 503 response, wrong database identity, rollback, a missing index, repeated application and retrieval of a saved inspection.

## Attachment storage

New files added in the hybrid app go into PostgreSQL for both React and legacy Follow-Ups and Deferred Work Orders. Both write paths keep the attachment row and binary together in one transaction. Existing metadata is kept. Legacy file bytes must be located and recovered separately. Entries with missing bytes remain marked unavailable. The missing July 16, 2026 screenshot is a known example. The code adds no Render disk or separate service. Uploads are limited to 10 MB each. Monitor the existing database's storage usage.

## Controlled cutover

Perform these steps only after the fresh database role, backup, additive migrations, branch commit, and local checks are verified.

1. Open the existing **github-readyasm.onrender.com** service in Render. Record the active deploy ID and the old health setting. Set **Auto-Deploy** to **Off** before changing the branch.
2. Set the branch, build command, start command and environment variables to the values in the table. Keep the existing Python runtime, root directory and instance plan.
3. Set **Health Check Path** to `/healthz`. Choose **Manual Deploy → Deploy latest commit**.
4. Wait until the deploy is **Live**. Confirm [the health endpoint](https://github-readyasm.onrender.com/healthz) returns `ok`. Sign in using an existing account, confirm the workspace and dashboard, then open a legacy workflow from React and return through its **Field Planner dashboard** link. Test with a regular user and an admin. Check Render's memory, CPU, HTTP errors and WebSocket stability while exercising normal concurrent workflows.
5. If the instance fails to deploy, the previous release should continue receiving traffic under Render's normal health-checked rollout. If it goes live with a regression, follow the rollback below.

## Rollback

Restore **Branch** to `main`. Leave **Root Directory** blank. Restore **Build Command** to `pip install -r requirements.txt` and **Start Command** to `streamlit run app.py --server.address 0.0.0.0 --server.port $PORT`. Restore the previously recorded health setting. If it was blank, clear the field. Keep the fresh internal database credential and the verified database identity environment variable. Choose **Manual Deploy → Deploy latest commit** on `main`; confirm the original sign-in and an existing workspace at the same URL. Leave the additive tables and any new attachment bytes in PostgreSQL. Older standalone versions may display metadata for these attachments while the hybrid build provides byte downloads. A code rollback does not require database restoration.

## Verification boundary

The integration tests use disposable PostgreSQL and sample accounts on localhost. A local resource measurement is not a production workload test. The preflight must pass with the new unexposed Render credential before the cutover. Registration and recovery use legacy forms, and the source branch continues to serve all original Streamlit pages under `/legacy/`. React navigation links to complete legacy workflows where its integrated screen supports a narrower set of actions.

## Forms & Assessments release

Deploy the latest commit of `field-planner-2.0` on the existing service. A deploy of an older commit will still show just the original turnover survey. Verify a current, restorable database backup before rollout. Keep the existing start command. At the documented production origin only, the gateway runs `python deploy/database.py --forms --apply` before starting either listener. It verifies the Render PostgreSQL host, database name and instance marker, serializes startup checks, skips an already prepared schema and restricts installation to the approved SQL digest. A failed transaction stops the new process. Do not change credentials to bypass a failed check.

For a read-only check run `python deploy/database.py --forms`. Exit 0 means ready, 2 means pending. The original turnover storage has a separate `--turnover` check. Sign in and check Additional Tools → Forms & Assessments, then confirm the original turnover shortcut. Guest collection starts disabled. For application rollback redeploy the previous working revision and retain all new tables and submissions. See docs/forms/operations.md for recovery guidance.
