# Activity query performance repair

Activity uses ordinary shared GET polling through `/apps/email-agent/api/`;
there is no SSE/WebSocket connection to tune for this page. Current live reads
are every 2.5 seconds, full control reads every 10 seconds, usage every 30 seconds.
Neither these intervals nor request deadlines are increased by this repair.

On the affected server, profiling found status/cache SQL doing historical work
while the event loop was healthy. EXPLAIN selected a broad status index for
scoped completed attempts, and a non-covering organization-event index that
required loading/parsing historical detail payloads. Missing/misleading planner
statistics amplified the problem. The two-CPU deployment cap made this expensive
work more visible than on the unrestricted native Windows process; there was
no observed OOM and ample host memory remained. Provider replies continued during
the failure, so a failed Activity request did not prove analysis was stopped.

The repair adds selective/covering indexes without changing message data, saved
responses, task identity, model settings or quality policy. Exact planner
statistics are collected only for relevant indexes; a tiny analysis sample can
seriously underestimate rows per account/status. Saved-response and completed
status reads also avoid letting the broad status index defeat their selective
key/current-review lookup. The JSON outcome join retains its original affinity
and distinct-attempt semantics, including legacy numeric strings and duplicates.

`scripts/optimize_activity_reads.py` applies this metadata-only change to an
existing database, atomically and with a bounded execution budget. It refuses
initialization and conflicting same-name index definitions. An error rolls back.
It neither imports the app nor starts a worker. For a running container with an
older immutable image, mount just the script and index helper from the existing
checkout (do not recreate the agent to improve its UI):

```bash
cd /srv/apps/email-agent
docker compose run --rm -T --no-deps --entrypoint python \
  -v "$PWD/scripts/optimize_activity_reads.py:/app/scripts/optimize_activity_reads.py:ro" \
  -v "$PWD/src/email_agent/infrastructure/database/activity_read_indexes.py:/app/src/email_agent/infrastructure/database/activity_read_indexes.py:ro" \
  agent scripts/optimize_activity_reads.py --root /app
```

The indexes and planner statistics persist in the real database across restarts.
Future images also initialize the indexes and contain the selective SQL guards.
UI deployment copies hashed assets first and changes the HTML entry last; the
running worker is not restarted. Status errors remain visible and stale model
feeds are not displayed as live.

Observed on the actual deployment during ongoing analysis:

| Operation | Before | After |
| --- | ---: | ---: |
| Scoped completed lookup | 2.73 s | 0.080 s |
| Verified-outcome lookup | 2.50 s | 0.033 s |
| Live Activity over the actual portal hostname | timed out after 35 s | median 0.27 s; maximum 1.88 s in 70 requests |

The 70-request authenticated Windows test had no failures, observed current model
leases for Gemini/Mistral and increasing analyzed counters in both accounts.
An additional 24 live requests and full control/UI/API checks passed after UI
deployment. Temporary diagnostic sessions were revoked and rejected afterwards.
This is client HTTP evidence, not an assertion that a phone UI was visually
inspected or that every future provider response will succeed.

Current provider cooldowns are read from unexpired health/contract records and
exposed with retry times. Historical 24-hour failure totals are not used to infer
current stoppage. Cross-file taxonomy publication briefly uses exclusive
super-journals to preserve atomicity; a short publication wait is distinct from
the historical scans above. Do not disable those transactions or force journal
mode changes during publication to make status reads look healthy.
