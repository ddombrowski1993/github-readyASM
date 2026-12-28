# Workbook mapping storage

**Production installation verified by the owner in the Render Shell.** The installer reported both libraries verified in PostgreSQL. Keep any private backups. The installation instructions below are for a future environment missing the tables. Do not repeat the installation on the current service.

React and the same-origin Streamlit comparison forms share workspace-owned column mappings for Employees and Stores. The two optional tables preserve named mappings across Render restarts. Neither is created at startup. The independent Streamlit site keeps its own mapping file.

Older global mappings lack a workspace owner. The hybrid app leaves that file untouched and does not display it to other accounts. To reuse a format, select the intended workspace, preview the original workbook, check Advanced column mapping and save the mapping there. Do this separately for each authorized workspace.

For React employee imports, use clear headers such as **Full Name**, **Employee Number** and **Team**. Separate **First Name** and **Last Name** also work. The preview leaves a field unselected when its only clue to an employee identity or team is the pattern of values in a column. For a custom heading, choose it under **Advanced column mapping** and review the sample before importing. Check older saved formats for accidentally mapped memo columns. Previously saved mappings and team memberships stay in place until reviewed.

## Keep a private copy before restarting Render

1. In the selected workspace open Employees → Review employee workbook or Stores → Review store workbook.
2. Choose **Back up saved mappings**. The button appears when saved mappings are available. Keep the JSON file in approved private storage. It contains the workspace number, mapping names and headers. A header may contain sensitive text.
3. To recover a mapping, scan a workbook in the same workspace and directory. Open **Advanced column mapping → Recover mappings from a backup**. Choose the JSON file (up to 5 MB), select a mapping and click **Preview backup mapping**.
4. Check missing or renamed columns, update the preview and save the reviewed mapping under a new name. Repeat for each needed mapping. The preview does not import any employees or stores.

## Before any production change

**Read only** means existing mappings can be applied or backed up. New names and changes cannot be saved. If access or the table definition needs review, the workbook can still be scanned, mapped manually and imported. The form blocks writes to an incompatible table. Keep private copies of any surviving file mappings.

An Admin can inspect **Settings → Status** on the existing website. Employee and store workbook mappings are checked separately. **Temporary server files** means the corresponding optional table is absent. **Database privileges verified** confirms the expected column types, primary key and application role privileges. Test a saved mapping after reload to verify actual persistence. Review other results before changing the database. **Recheck database access** refreshes these read-only checks and the PMT reconciliation TEMP permission.

1. Obtain approval for each missing table. Keep external database access blocked. Use the existing internal connection and verify the app's database identity guard succeeds for `field-planner-production`.
2. Create a current Render PostgreSQL backup and verify its archive listing. Before restarting the service, preserve any surviving workspace mapping files under `data/workspace_import_mappings` in approved private storage outside Git. The database backup cannot recover those files.
3. Check both table names with the read-only query below. Review an existing table's definition before reusing it.

```sql
SELECT to_regclass('public.react_store_import_patterns'),
       to_regclass('public.react_employee_import_patterns');
```

## Manual installation

The existing Render service shell can check both libraries together at the repository root. The helper uses the service's existing internal URL. Do not paste credentials into the shell. Avoid editing saved formats during installation.

```bash
python -m deploy.workbook_mappings
```

If both results are `database`, skip installation. If the only other result is `temporary`, proceed **only after the fresh archive and private mapping backups have been verified**. Other results require review. Run the following commands manually in the same shell.

```bash
python -m deploy.workbook_mappings --install-after-verified-backups
python -m deploy.workbook_mappings
```

The installer checks the database identity and runs only the missing mapping scripts in one transaction. It checks both definitions and the application's access before commit. It never runs at build or startup. After installation both results should say `database`. In Settings → Status choose Recheck database access. Confirm each library says Database privileges verified. Test saving and reusing each mapping after reloading. Do not rerun the initial session or attachment installation.

## Verification and rollback

Restore a saved library after installation without uploading a directory workbook. In the original workspace, open **Employees → Review employee workbook** or **Stores → Review store workbook**. Expand **Restore missing mappings to this workspace**. Choose the matching private JSON file and click **Review saved mappings**. The preview shows every name, the mapped column count and the action. **Keep existing** protects a different mapping with the same name. To keep both versions, use the individual workbook preview under Advanced column mapping and choose a new name.

Check the count before confirming **Restore missing mappings**. Reload and verify that the mappings appear in the saved list. A changed preview or a conflict during the save cancels the whole restoration. Restoring formats does not update employee or store records.

The updated installer prints local mapping counts for employees and stores. During installation it copies missing formats into their original workspaces and checks the stored values directly in PostgreSQL before committing. Conflicting names, ambiguous owners, invalid files or changed inputs abort the transaction. No local files are deleted.

An older installer that prints no local counts only creates the tables. If it is already running on Render, preserve private backups first. Restore missing formats from those backups before any restart. If a file was lost before installation, recreate its mapping from a source workbook. Never share a global mapping directory across accounts.

If the table is absent, the form explicitly warns that server files are temporary. On failure, retain the database tables and files, roll back the application release if necessary and review the failure. Do not drop tables or restore over the live database.

For US stores, check the latitude and longitude column order. A pair like −81.3 latitude and 41.7 longitude can put an Ohio marker in the wrong hemisphere. Field Planner asks you to correct that reversal on import or manual edit. It never swaps the numbers automatically. Verify the source address and state before retrying. Other misplaced coordinates can still pass numeric checks.
