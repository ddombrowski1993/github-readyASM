# How personal routes are calculated

[Planning instructions and lesson 24](personal-site-visits.md)

## Ohio backtracking investigation

The checkpoint `checkpoint/personal-routing-20261226-e959403` used the PMT open-path helper with fixed priority tiers for the start and finish. It included the return to the start. For Recommended Route it compared the entered order with one nearest-neighbor order, then tried segment reversals only on the shorter candidate. A route can reach a point where no single reversal shortens the trip even though relocating stops would help. Custom bypassed optimization. The React editor also selected Custom on reopening or duplicating a trip, even when the only change was appending a destination.

The map and itinerary used the saved sequence. Mileage used great-circle distances with a radius of 3,958.8 miles. Travel time used the planning speed. Neither calculation used streets. The 514.2-mile trip's exact order, coordinates and preference were unavailable for this investigation. These are isolated examples with approximate city locations and synthetic stops.

| Eight stops from Mentor and back | Checkpoint miles | Revised miles | Independent minimum |
| --- | ---: | ---: | ---: |
| Hebron and five Columbus area stops, Wooster seventh, central Columbus last, kept as Custom then reconsidered | 480.3 | 323.0 | 323.0 |
| Same stops, Recommended | 323.0 | 323.0 | 323.0 |
| Second Columbus cluster, Recommended | 339.8 | 330.3 | 330.3 |

The first case reproduces the northward detour in the entered order. The second cluster demonstrates a separate limitation of local reversals. The tests use the spherical law of cosines and enumerate 40,320 permutations independently of the planner. They also check a fixed hotel finish and a free final stop. See [the test coordinates](../tests/test_personal_routing.py). Verify questionable inventory coordinates against the address before relying on a recommendation.

## What changes a route

The objective is total estimated mileage, with time as a tie-breaker. The start, any designated finish, completed prefix, locked positions and required first destination constrain the search. The optimizer uses dynamic programming for up to 12 movable stops, or 14 on Rethink. It evaluates the cost of visiting each subset and continuing from its last stop. For larger sets it tries the existing order, nearby groups from both ends and geographic sweeps. Reversals and exchanges use directional costs. Rethink adds geographic and shuffled candidates and allows more improvements. These bounded searches cannot guarantee an optimum.

Rethink asks whether changing the preference to Recommended would improve the trip. It compares the same origin, finish and available destinations. An equal-distance reversal alone is insufficient. Both the preview and the accepted order are checked against the saved version. A new check-in or edit invalidates a stale proposal. Reconsidering a trip updates only the owner's private route after confirmation. Existing JSON plans still load without new fields. No database migration, backfill or change to scheduling systems is required.

## Optional road estimates

The default calculation is local. No routing provider, hosting service or subscription is enabled by this change. Leave `FIELD_PLANNER_PERSONAL_OSRM_URL` unset unless the organization has an approved HTTPS OSRM server with a driving profile. Configure the base URL server-side only. Keep credentials out of the URL. Do not use a public demonstration endpoint. Review data licensing, attribution, service capacity, retention and logging with the operator before enabling. Coordinates appear in the request path and can include private homes. Restrict logs and access accordingly.

Opting in requests the [OSRM Table service](https://project-osrm.org/docs/v5.24.0/api/#table-service) with distance and duration annotations. Entries represent the modeled driving route for each ordered pair. The application converts meters and seconds into miles and minutes. It rejects redirects, incomplete matrices and fallback cells. Check the server's coordinate limit for up to 100 destinations plus endpoints and any resume locations. A failed request leaves the saved plan alone. Users can explicitly choose geographic estimates instead.

The saved matrix stays in the private route JSON. Reopening a route, checking in, ordinary Rethink comparisons and exports reuse it. New inputs, refreshed previews, saves or a new resume point can require a new table. The API sends the browser itinerary legs and totals, never the full matrix. Neither estimate includes traffic. The map draws visit order. Navigation remains separate.
