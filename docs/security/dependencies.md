# Dependency maintenance review

**28 December 2026 · Local evidence only.** The isolated build used the checked-in manifests and existing local packages. No dependency, lockfile, deployment setting or runtime was changed. The most important support question is which Node release builds and runs the approved service. The local test machine used an end-of-life release. It provides no evidence about the version on Render.

## What was verified

The [offline inventory](../../scripts/enterprise/security_inventory.py) followed the two Python requirement files and applicable installed distribution requirements including enabled extras. All 87 checks across 50 distributions met the declared version constraints in this Linux environment. The Python application requirements include open-ended minimums. The API requirements add five exact pins. A repeat install can still resolve different transitive libraries.

The React lockfile uses version 3. The root package declarations matched. All 110 package entries carried integrity metadata. The installed 60 matched their locked versions. All 50 absent entries were optional. `npm --offline --prefix prototype ls --all` returned success. The production-mode build reproduced the earlier assets. Metadata agreement alone does not authenticate installed files. No package list or application files were sent to a scanner. No local software bill of materials, repository advisory export or fresh independent dependency advisory feed was available for this review. Current advisory clearance is **gray**.

Run these commands from a clean checkout with the intended Python and frontend packages installed. The inventory reads installed package metadata only. It does not load the Field Planner app or read database settings.

```sh
python3 -B -m scripts.enterprise.security_inventory
npm --offline --prefix prototype ls --all
```

## Recommended comparison versions

These are review targets. Retaining the tested build while checking the relevant patch line is appropriate when the review found no evidence supporting a specific version change. Obtain owner approval before any version change. Check the actual target inventory privately, including vendor backports. No listed version is represented as free of security issues.

| Layer and observed version | Recommended target for review | Why and what to retest |
|---|---|---|
| Node 18.19.1, npm 9.2.0 | Evaluate Node 24 LTS, using 24.24.0 as the comparison candidate with its supported npm. Separate major-version approval required. | [Node support table](https://nodejs.org/en/about/previous-releases) lists 18 as end-of-life and 24 as LTS. [Download listings](https://nodejs.org/en/download) identify the candidate. Verify the gateway, build, proxy streaming, hybrid navigation, downloads and video ranges in a separate authorized environment. |
| Python 3.12.3 as reported by the interpreter | Check the OS vendor's patch status first. Compare an up-to-date vendor 3.12 build or upstream 3.12.16 in isolation. | The [3.12 branch receives security fixes](https://devguide.python.org/versions/) and [release history](https://www.python.org/downloads/) lists newer patch builds. Base interpreter numbers do not describe downstream backports. Retest workbook readers, password verification, recovery, concurrent operations and PDF rendering. |
| PostgreSQL 16.16, SQLAlchemy 2.1.10, psycopg and psycopg-binary 3.3.11, psycopg2-binary 2.9.13 | Keep the tested versions as the comparison baseline within their current release lines. | Check [PostgreSQL 16 maintenance](https://www.postgresql.org/support/versioning/) and [SQLAlchemy 2.1 changes](https://docs.sqlalchemy.org/en/21/changelog/changelog_21.html). Both driver families are present. Retest workspace routing, transactions, restore manifests and migrations in a separately authorized lab before changing either. |
| Starlette 1.10.0, Uvicorn 0.54.0, python-multipart 0.0.34, Streamlit 1.67.0, omfiles 1.2.0 | Retain these exact API pins for this patch. Evaluate same-line maintenance updates separately. | Review [Starlette](https://www.starlette.io/release-notes/), [Uvicorn](https://www.uvicorn.org/release-notes/) and [multipart file metadata](https://pypi.org/project/python-multipart/0.0.34/). Check cookie handling, upload cancellation, spooled file cleanup, hybrid login, forecasts, H.264 and browser response headers. |
| Python standard library authentication and secrets helpers, python-dotenv 1.2.4 | Use the approved patched Python line and retain dotenv 1.2.4 for comparison. | No authentication library replacement. Verify login compatibility, isolated configuration failure handling and protected sessions. Password policy needs a separate decision. |
| pandas 3.1.2, openpyxl 3.1.5, xlrd 2.0.2, Pillow 13.0.0, ReportLab 5.2.0 | Record these exact tested versions as the initial constraints candidate. | Changes can affect header inference, dates, formulas, formatting and raster or PDF output. Replay all existing layouts, 15,000-row directory and assignment previews, the source-owner workbook cases and large exports. |
| Folium 1.0.0, streamlit-folium 0.28.1, staticmap 0.5.7, Plotly 7.2.0 | Record the tested versions as initial constraints candidates. | Preserve coordinate, legend, offline fallback, map image and legacy compatibility. Exercise mobile and desktop layouts with controlled providers. |
| React and React DOM 18.3.1, Leaflet 1.9.4, Lucide React 0.468.0, Recharts 2.15.4 | Keep the locked versions together pending a separate compatibility review. | [React release history](https://react.dev/versions) describes the 18 line as previous. Do not infer long-term maintenance from a successful build. Recheck charts, maps, form state, keyboard use, dark mode and clipboard output before moving. |
| Vite 6.4.6, Rollup 4.69.3, esbuild 0.25.12 | Preserve the tested lock here. Review the latest compatible Vite 6.4 patch and its resolved build dependencies in an isolated update. | [Vite's release policy](https://vite.dev/releases) lists security backports for 6.4 at review. Reproduce the build and check asset loading, public media and all lazy-loaded routes. |

## Maintenance decisions

1. Before a pilot, obtain a dated advisory report for the exact runtime, build image and full dependency tree using an approved organizational process. Include optional packages actually installed in that environment. Record each accepted exception, owner and next review date.
2. Separately review a reproducible Python constraint set and [hash-checked installation](https://pip.pypa.io/en/stable/topics/repeatable-installs/). Start with the observed inventory, then resolve for each target platform. Test rebuilding from an approved clean source before adopting it.
3. Schedule periodic patch reviews. Keep dependency updates separate from the diagnostic fixes. No forced update, lockfile regeneration, major upgrade, hosted scan or new service was performed.
