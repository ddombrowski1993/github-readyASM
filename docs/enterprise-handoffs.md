# Store ownership under simultaneous requests

A controlled exercise on a **separate 15,899-store PostgreSQL clone** produced one accepted owner change when two ASMs requested the same store and two sessions submitted the same approval. Eleven independent checks of the active owner map across all 30 areas matched the expected map, including the temporary closure of another store. At every checkpoint, every active number had exactly one owner.

The important operational limit concerns the return journey. The last transfer could be reversed. The application blocked reversing the earlier transfer after the store had moved again. A return to an inactive record with existing assignments also required review. Plan for the receiving ASM to confirm service assignments and resolve exceptions with the sending ASM.

## What happened

The completed exercise used three authenticated ASM accounts in four sessions through the local React application API. All writes used supported application actions. Inventory comparisons and historical row checks used separate database reads.

| Operation | Observed outcome |
|---|---|
| Another ASM attempted to close store 32761 in ASM 30 | HTTP 403. |
| ASM 30 closed 32761, retried with an old version, then reopened it using the current version | Active inventory fell to 15,898. The stale edit returned 409. Reopening restored 15,899 and retained the original store ID and assignments. No stops were removed. |
| ASM 02 and ASM 16 independently previewed requests for store 27733 from ASM 30 | Each saw the number and address in the review row. The ownership map remained unchanged. |
| Both sessions confirmed their requests together | One 200 and one 409 in 606 ms for the pair. ASM 02 won this run. A retry after both responses correctly identified the pending transfer. |
| The requester and the other ASM each attempted to approve the request | Both returned 403. The owner also could not deactivate the store during the pending request, returning 409. |
| Two signed-in sessions for ASM 30 submitted the reviewed approval together | One 200 and one 409 in 624 ms for the pair. Replaying the confirmation after the decision returned 403. The transfer recorded one acceptance. |
| ASM 02 offered the store to ASM 16, which accepted | ASM 16 became the only owner. The original reversal and a direct offer back to ASM 30 each returned 409. The original inactive record retained service assignments. |
| ASM 16 reversed its leg | ASM 02 regained the same local store ID. The earlier reversal to ASM 30 returned 409 because the intervening changes invalidated its review. Only ASM 02 remained active for this number. |

The measured times span the release and completion of two concurrent requests, including local thread startup. Each was observed once. A nonblocking ownership lock can report another update in progress before it can display the newly pending request. In an initial diagnostic attempt, the checker expected the pending message immediately. The successful requester cancelled that test request through the API. The completed run verified both the immediate conflict and the later retry, without discarding the earlier audit entry. Different runs may have a different winner.

## Preservation and access

Store 27733 started with six completed visits, one still scheduled, eight equipment records and eight tracked order records. The sender's approval review showed seven schedule rows. The receiver's local schedule history was empty and the receiver could not read the original workspace's schedule endpoint. ASM 30 retained all seven visits. Both receiving records had empty local service assignments. The test used the default request workflow and did not request retention on the onward offer.

All values in **10,860 schedule items, 2,304 equipment rows, 1,154 order snapshots and 2,880 GPS events** across the three involved workspaces matched the baseline after the chain. These are full-table counts for the participating areas. They are not all associated with store 27733. These three areas had no PMT backlog rows to test. The accepted request's audit showed pending and accepted. The onward offer additionally showed reversed. No extra transfer was inserted by either retry.

The test demonstrates conflict handling in a small controlled case. It does not establish that every concurrency pattern is safe. The origin keeps operational evidence after a handoff. A valid owner transfer alone does not reassign every unfinished service or certify that old work is resolved. Use the [history review](enterprise-history.md) to identify risks in the larger simulation.

## Repeat in a separate disposable clone

Use the national seed 20270101 after the complete simulation, with the lab idle and all connections to its template closed. Set `ROOT` to the private Unix-socket directory printed by the simulation and `TEMPLATE` to the completed disposable database name. The rehearsal used `nationalmature` as its template. Run from the repository root using the simulation environment.

```sh
createdb -h "$ROOT" -p 5432 -T "$TEMPLATE" nationalmoves
python3 -m scripts.enterprise.handoffs "$ROOT"
```

Use an unused clone name as shown. Stop if the clone creation fails. The checker targets only `nationalmoves` within the private lab, verifies database identity, verifies that the service listens only on its local socket and blocks external connections. It leaves that clone available for inspection. Do not add these diagnostic transfers and closures to the main two-year event totals.
