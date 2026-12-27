# Plan a day in Site Visits

Open **Additional Tools → Site Visits** in the workspace that owns the stores. [Watch Site Visits, lesson 24](../prototype/public/training/24.mp4) or open **Help on this page** for the captioned player.

## Plan a route

1. Choose **Plan My Route**. Paste store numbers together, or paste a list with one street address per line. You can mix numbers and addresses. **Search stores** also finds numbers, streets and cities.
2. Check the store number, address, workspace ASM and coordinates. Choose between ambiguous results. Dismiss unresolved entries and search again. A store without coordinates needs an inventory correction before routing. You can still record a visit there.
3. Choose a start. Use a saved place, allow the browser to find your current position, or choose **Home / base**, **Hotel** or **Custom address**. Check the street match before accepting it. Set the finish to the start, another location or the last stop.
4. Choose a route preference. The name, planned date and assumed speed are optional. **Generate & save route** saves the day immediately. Check for confirmation before closing the page.

| Preference | How stops are ordered |
| --- | --- |
| Recommended Round Trip | Looks for a short route between your chosen endpoints. The usual finish is back at the start. |
| Furthest First | Starts at the most distant store and optimizes the rest toward the finish. |
| Closest First | Starts at the nearest store and optimizes the remaining trip. |
| Custom Route | Keeps the order you set. Drag, use arrows, reverse or remove stops. Restore recommended applies on save. |

A day supports up to 100 stops. For a warehouse or meeting, use **Add a non-store destination**. These stops count toward travel and never create a store or a store visit.

## On the road

**Today's Visits** shows the next stop and remaining count. Select a route if there are several. On a phone, choose **Show map** to see the numbered sequence. Purple marks the endpoints, green marks completed stops and blue marks upcoming stops. If street tiles are unavailable, the list, markers and connecting lines still work.

Mileage uses straight lines. Minutes use that distance and the selected planning speed, initially 35 mph. Actual roads, traffic, time on site and breaks can change the day substantially. **Navigate** opens Google Maps for the chosen destination.

- Check the box after visiting. Open **Notes & time** first to enter notes, correct the local time or explicitly link an open appointment. Linking preserves existing checklist findings and appends your notes. For a full audit use **Complete visit** and its existing checklist. Avoid recording the same visit twice.
- Choose **Skip** to retain a stop without counting it as visited. **Edit route** lets you restore skipped stops, reorder, add or remove upcoming stops and change your finish. **Recalculate remaining** starts at the last completed stop. Completed visits keep their recorded order.
- **Saved Routes** lets you resume a different date or review a finished day. Open a route and choose **Duplicate route** for a fresh trip. Check the date and endpoints before saving.
- Changes require connectivity. Reopen the saved route if another device changed it. Unsaved form edits are temporary.

## Record a walk-in

Choose **Quick Record Visit**. Search for the store, confirm the address and choose **Mark visited**. Date and time come from your device. A route and notes are optional. A standalone check-in is unplanned. Linking an appointment records a planned visit.

## Correct or report a visit

Open **Visit History**. **My check-ins** shows your personal route and quick visits. Switch to workspace activity for all completed records, including earlier visits whose source was never recorded. The history labels those as **Existing record**.

- Choose **Correct visit** to edit your date, time or notes. To reverse an accidental check-in, use **Undo completion** or uncheck the completed store on the route. A linked appointment reopens with its previous details. A new visit remains in Visit list as Cancelled.
- Filter by inclusive date range, exact store number, city or state. Repeat visits are visits beyond the first at each store during that period. **Visited stores** shows counts and each store’s most recent visit across all dates. **Not visited in period** lists active stores missed in that range. Excel and PDF include all matching rows.
- **Year plan**, **Plan visits**, **Complete visit**, **Visit list** and authorized **Managed areas** remain available. A personal itinerary alone creates no shared appointment. Checking in records a Site Visit only. It never completes technician work, PMs, BET, Calibration or equipment tasks.

## Location privacy

Routes, names and saved places belong to your account in the selected workspace. Temporary hotels leave account and employee addresses unchanged. A saved route retains its locations. **Save location** adds a reusable shortcut. **Saved Routes → Saved locations → Forget location** removes that shortcut.

**Find address** submits the entered street address to the existing US Census lookup. Enter coordinates directly to avoid address lookup. Current location requires browser permission. The map uses OpenStreetMap tiles for the displayed area. Navigate sends the selected destination to Google Maps. Workspace reports can include visit notes, so keep personal details out of notes.

## Isolated development checks

For existing demonstration workspaces, apply [the additive migration](../database_migrations/react_personal_visits.sql) to the verified disposable PostgreSQL database. React provisioning applies it automatically to newly created workspace schemas. It adds three workspace tables and leaves existing Site Visits rows and files intact. Keep the same-origin API and React build together. The new screens report a missing migration without preventing access to annual tools.

Run the matching checks with `node tests/browser/visit_lookup.mjs`. The PostgreSQL and browser tests in `tests/test_personal_visits.py` use the repository’s disposable fixture. Set `FIELD_PLANNER_DISPOSABLE_POSTGRES=1` and point `FIELD_PLANNER_BROWSER_DIST` at the built React app with Playwright available. Leave database URLs unset. The [lesson production instructions](../scripts/training/README.md) use the fictional Lake District workspace.
