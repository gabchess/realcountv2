# Soft-block runner

realcount/runner.py removes followers by block then unblock, only from a list the owner froze. It never calls X. The caller makes each write and reports the response.

## Loop

    realcount pipeline run next RUN          # what to do next
    # make that write with your transport
    realcount pipeline run record RUN SEQ ACTION OK|FAIL 'RESPONSE' --wait

record journals the response and prints the next step with its wait_s. With --wait it sleeps that long first.

## Rules

| Rule | Where |
| --- | --- |
| Only accounts on the frozen list. | freeze writes targets.csv once and journals its sha256; next stops if the file changes. |
| The owner types the approved count. | freeze --approve N must equal the number of rows. |
| Mutual, verified and protected accounts are refused. | freeze raises RunError. |
| Writes happen in order. | record refuses any step other than the one next returned. |
| An unblock is never skipped. | next returns a pending unblock before any new block. |
| A failed unblock is retried 3 times, 10 s apart. | The third failure stops the run with the account still blocked. |
| 429, 403, 401, locks and challenges stop the run. | Matched in the response text, with no automatic retry. |
| Pace: 5 to 20 s block to unblock, 30 to 40 s between accounts. | Uniform jitter from random.Random. |
| Kill switch. | Any STOP file in the run folder. |
| Private files. | targets.csv, journal.jsonl and STOP are created 0600 in a 0700 folder. |
| Retention. | purge deletes the run files 30 days after the last journal line, never while an account is blocked. |

## Transport

The 2026-12-17 run used an X connector inside an agent session: X's hosted MCP, signed in as the owner, calling the X API v2 block and unblock endpoints. One block then unblock was tested first, and the follower count went from 5,235 to 5,234.

Self-serve X API v2 apps (Pay-per-use) get a 403 on POST and DELETE /2/users/:id/blocking. Those endpoints are Enterprise-only. realcount live execute is the direct path for apps that have that access.

X's Automation Rules and Developer Policy ban bulk or aggressive actions. Keep the pace, act only on accounts you named, and stop on the first refusal.
