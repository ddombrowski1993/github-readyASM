# Plan a day in Site Visits

Open **Additional Tools → Site Visits** in the workspace that owns the stores. [Watch Site Visits, lesson 24](../prototype/public/training/24.mp4) or open **Help on this page** for the captioned player.

**Plan Visits** opens first for annual planning. **Plan My Route** is the second option. **Annual tools** contains Year plan, Complete visit, Visit list and Managed areas for authorized users.

**Year plan** measures coverage of the active stores in this workspace. Two completed visits to one active store this year count once toward coverage. If that store closes or transfers out, its visits remain in the original workspace’s history and no longer reduce the number of active stores left to visit. **Planned future** counts upcoming appointments at active stores. Use **Visit list** to review earlier records.

If **Create visit plan** loses its confirmation, check **Visit list** first. To retry, use the same tab, workspace, start date, daily count, number of days and weekdays. With browser session storage available, this also works after a reload. If the request already succeeded, you’ll see the original count. Confirm another plan with the same settings only when you intend to schedule more visits. A new tab or changed settings can create a separate plan.

For group selection, unfinished store lists, personal route defaults and quick check-ins from the dashboard, see [Using Field Planner each day](everyday-field-planner.md) and [video 46](../prototype/public/training/46.mp4).

## Plan a route

1. Choose **Plan My Route**. The map shows active stores with coordinates in this workspace. Zoom in to separate clusters. Tap a gray store to add it or turn off **Available stores** to focus on your route.
2. Enter a **Starting Address** and check the returned match. Choose a saved place, home, a hotel or your current position if you prefer. Leave **Ending Address** set to **Same as start**, choose **Finish at last stop** or enter another address. Temporary locations stay off your profile.
3. Add destinations using any combination of the methods below. Check the store number, complete address, workspace ASM and coordinates. Resolve ambiguous entries or dismiss them and try a more specific search. Stores missing coordinates need an inventory correction before routing. You can still record a visit there.
4. Leave **Recommended Route** selected for the shortest overall trip the planner can find. To hold a stop at a particular number, choose **Lock** beside it. Name, date and planning speed are optional.
5. Select **Generate Route**. Check the numbered stops, finish and total in the preview. Choose **Edit route** to change inputs, **Rethink Route** to compare alternatives or **Save Route** to keep the trip. Wait for confirmation before closing the page.

### Ways to add stops

- Enter a store number or street address and press **Enter** or **Add**. The field clears for the next entry. **Search inventory** also finds streets, cities and partial numbers.
- **Paste a list** accepts numbers separated by commas, spaces, tabs, semicolons and new lines. Keep each street address on its own line with the city, state and ZIP if available. Pasting into the empty box adds exact matches. For a typed list choose **Add list**.
- **Upload Excel or CSV** previews files up to 5 MB and 1,000 rows. Use **Store Number** or **Address** or both. City, State and ZIP can be separate columns. Choose a sheet if needed. A single column can also be supplied without a header. Preserve leading zeroes as text.
- Check each preview row. Only matches enter your list when you select **Add matched stores**. Duplicate stores, number and address conflicts, ambiguous matches and missing coordinates stay out. Resolve those rows in the file or add them individually. Uploads leave inventory and assignments unchanged.
- To add a hotel, meeting or warehouse, choose **Check as custom destination** for an unmatched address or **Add custom destination**. Verify the match or enter known coordinates. These stops count toward travel and never create a store or store visit.

Routes support up to 100 destinations. Remove stops individually or confirm **Clear route** to clear remaining and skipped stops from the draft. Previously completed stops stay in order.

| Preference | How stops are ordered |
| --- | --- |
| Recommended Route | Minimizes estimated miles from start to finish, including the return leg for a round trip. |
| Furthest First | Starts at the most distant destination and optimizes the rest toward the finish. |
| Closest First | Starts at the nearest destination and optimizes the remaining trip. |
| Closest to Furthest | Orders stops outward from the start. An optional return or separate finish follows the stops. |
| Custom Route | Keeps the order you set. Drag, use arrows, reverse or remove stops. Restore recommended applies on save. |

Locks take priority over automatic ordering. Dragging, moving or reversing the unlocked stops selects Custom Route. Adding a store leaves your preference selected. Older trips retain their saved order. Check **Route preference** if you open a trip saved as Custom.

## Rethink a route

Try **Rethink Route** beside the mileage estimate on the preview or in **Today's Visits** or **Saved Routes**. It checks whether a shorter trip is possible with the same destinations and finish. It can suggest a different first stop, even for Custom or Furthest First. Lock any stops you want to keep in fixed positions. Skipped stops stay skipped.

- Check the current and proposed miles, minutes and savings. A shorter route can take longer on roads. Check both estimates before deciding.
- The proposal appears on the map and list first. **Show Current Route** and **Preview Proposal** switch views. **Keep Current Route** closes the comparison without changing your route.
- **Use Improved Route** accepts the new sequence. On a saved trip, this saves the change. On a new preview, select **Save Route** when ready. **Restore Original Route** brings back the previous order before the next edit or check-in.
- If no shorter trip is found, the planner tells you. Exact searches check every allowed order. Larger searches compare multiple candidates and can still miss a better sequence.

After a visit, Rethink starts at your last completed stop. If you have moved, choose **Rethink from a different location** and select **Current location** or enter and confirm a **Resume Address**. The comparison measures the remaining trip from that same point for both orders. The day total includes the estimated leg to the resume point, marked **R** on the map. **Use New Starting Point** keeps the current order when only the starting point changes. The return address and completed records stay intact.

## On the road

**Today's Visits** shows the next stop, remaining count and recorded activity. Choose an activity date and select a route if there are several. Tap a stop in the itinerary to highlight it on the map, or tap a numbered pin to find the matching row. Purple marks the endpoints, green marks completed stops and blue marks upcoming stops. If street tiles are unavailable, the list, markers and connecting lines still work.

By default, miles are straight-line estimates. Minutes use that distance and the planning speed, initially 35 mph. If your organization has connected a road server, **Use road estimates** uses modeled driving distances and times. Both methods exclude live traffic, site time and breaks. The dashed lines and arrows show sequence only. **Navigate** opens Google Maps for driving directions to the chosen destination.

Download **Excel route**, **PDF route** or **HTML map** from the saved itinerary. The PDF shows a north-up plot of the saved coordinates. The HTML file includes the interactive markers and path. Street tiles need an internet connection. Files include private locations and can be read without signing in. Keep them private and download fresh copies after edits.

- Check the box after visiting. Open **Notes & time** first to enter notes, correct the local time or explicitly link an open appointment. Linking preserves existing checklist findings and appends your notes. For a full audit use **Complete visit** and its existing checklist. Avoid recording the same visit twice.
- Choose **Skip** to retain a stop without counting it as visited. **Edit route** lets you restore skipped stops, reorder, add or remove upcoming stops and change your finish. **Rethink Route** compares the remaining stops before you decide. Completed visits keep their recorded order.
- **Saved Routes** lets you resume a different date or review a finished day. Open a route and choose **Duplicate route** for a fresh trip. Check the date and endpoints before saving.
- Changes require connectivity. Reopen the saved route if another device changed it. Unsaved form edits are temporary.

## Record a walk-in

Choose **Quick Record Visit**. Search for the store, confirm the address and choose **Mark visited**. Date and time come from your device. A route and notes are optional. A standalone check-in is unplanned. Linking an appointment records a planned visit.

## Correct or report a visit

Open **Visit History**. **My check-ins** shows your personal route and quick visits. Switch to workspace activity for all completed records, including earlier visits whose source was never recorded. The history labels those as **Existing record**.

- Choose **Correct visit** to edit your date, time or notes. To reverse an accidental check-in, use **Undo completion** or uncheck the completed store on the route. A linked appointment reopens with its previous details. A new visit remains in Visit list as Cancelled.
- Filter by inclusive date range, exact store number, city or state. Repeat visits are visits beyond the first at each store during that period. **Visited stores** shows counts and each store’s most recent visit across all dates. **Not visited in period** lists active stores missed in that range. Excel and PDF include all matching rows.
- **Year plan**, **Plan Visits**, **Complete visit**, **Visit list** and authorized **Managed areas** remain available. A personal itinerary alone creates no shared appointment. Checking in records a Site Visit only. It never completes technician work, PMs, BET, Calibration or equipment tasks.

## Location privacy

Routes, names and saved places belong to your account in the selected workspace. Temporary hotels leave account and employee addresses unchanged. A saved route retains its locations. **Save location** adds a reusable shortcut. **Saved Routes → Saved locations → Forget location** removes that shortcut.

Starting and ending address checks send the address to US Census when you leave the field or press Enter. Confirm the returned location. For a private lookup-free start, leave the street field empty and choose **Enter coordinates privately**. Current location requires browser permission. The map uses OpenStreetMap tiles for the displayed area. Navigate sends the selected destination to Google Maps. Workspace reports can include visit notes, so keep personal details out of notes.

Road estimates require a separate opt-in. When selected, trip coordinates go to the configured routing service. The private route retains the travel estimates, including any resume points. If a lookup fails, retry or turn off road estimates. See [how route estimates are calculated](personal-route-optimization.md).

## Isolated development checks

For an existing workspace, follow the [read-only preflight, backup and authorized migration procedure](../deploy/RENDER.md#personal-site-visits-on-existing-workspaces). React provisioning applies it automatically to newly created workspace schemas. It adds three workspace tables and leaves existing Site Visits rows and files intact. Keep the same-origin API and React build together. The new screens report a missing migration without preventing access to annual tools.

Run the routing reference checks with `python3 -m pytest tests/test_personal_routing.py`. Run the matching checks with `node tests/browser/visit_lookup.mjs`. The PostgreSQL and browser tests in `tests/test_personal_visits.py` use the repository’s disposable fixture. Set `FIELD_PLANNER_DISPOSABLE_POSTGRES=1` and point `FIELD_PLANNER_BROWSER_DIST` at the built React app with Playwright available. Leave database URLs unset. The [lesson production instructions](../scripts/training/README.md) use the fictional Lake District workspace.
