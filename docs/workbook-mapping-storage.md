# Workbook mapping storage

React and the same-origin Streamlit comparison forms share workspace-owned column mappings for Employees and Stores. The two optional tables preserve named mappings across Render restarts. Neither is created at startup. The independent Streamlit site keeps its own mapping file.

Older global mappings lack a workspace owner. The hybrid app leaves that file untouched and does not display it to other accounts. To reuse a format, select the intended workspace, preview the original workbook, check Advanced column mapping and save the mapping there. Do this separately for each authorized workspace.

## Before any production change

An Admin can inspect **Settings → Status** on the existing website. Employee and store workbook mappings are checked separately. **Temporary server files** means the corresponding optional table is absent. **Database privileges verified** confirms the expected column types, primary key and application role privileges. Test a saved mapping after reload to verify actual persistence. Review other results before changing the database. **Recheck database access** refreshes these read-only checks and the PMT reconciliation TEMP permission.

1. Obtain approval for each missing table. Keep external database access blocked. Use the existing internal connection and verify the app's database identity guard succeeds for `field-planner-production`.
2. Create a current Render PostgreSQL backup and verify its archive listing. Before restarting the service, preserve any surviving workspace mapping files under `data/workspace_import_mappings` in approved private storage outside Git. The database backup cannot recover those files.
3. Check both table names with the read-only query below. Review an existing table's definition before reusing it.

```sql
SELECT to_regclass('public.react_store_import_patterns'),
       to_regclass('public.react_employee_import_patterns');
```

## Approved installation

Use the existing Render shell with the verified internal database environment. Run only the command for each approved missing table. These commands pass the URL through the process environment and stop on SQL errors.

```bash
PGDATABASE="$DATABASE_URL" psql -X -v ON_ERROR_STOP=1 --single-transaction -f database_migrations/react_store_import_patterns.sql
PGDATABASE="$DATABASE_URL" psql -X -v ON_ERROR_STOP=1 --single-transaction -f database_migrations/react_employee_import_patterns.sql
```

Each file creates one table referencing the existing application account. No production data is rewritten. Use the application role for creation or verify its SELECT, INSERT and UPDATE privileges before using the forms.

## Verification and rollback

The first database-backed save for each workspace and workbook type copies its valid surviving local mappings without overwriting existing database entries. Preserve the original files until the saved choices have been verified. If a file was lost before installation, recreate its mapping from a source workbook. Never share a global mapping directory across accounts.

If the table is absent, the form explicitly warns that server files are temporary. On failure, retain the database tables and files, roll back the application release if necessary and review the failure. Do not drop tables or restore over the live database.
