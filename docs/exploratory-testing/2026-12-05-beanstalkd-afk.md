# Exploratory testing — beanstalkd AFK pass

Date: 2026-12-05

## Build and starting state

- Repository: `jonbaldie/beanstalkd`, `master` at `9610224` (`v1.0.13`).
- Image: locally built from the repo `Dockerfile` (pinned upstream v1.13 source, checksum-verified; Alpine packages resolved at build time — the project has no dependency lockfile, so the frozen-install rule has no lockfile to apply). `stats` reported `version: "1.13"`, image user `beanstalk`, exposed port `11300`.
- Each journey used fresh, labelled containers on ephemeral loopback ports (`127.0.0.1::11300`, port re-queried after `docker restart`). The persistence journey used a fresh named volume at `/data` with `beanstalkd -b /data -f 0`.
- Driver: raw TCP socket clients speaking the beanstalkd text protocol. Each transcript line names the client (`A-producer`, `B-worker`, …) and shows the command sent and the reply received; bodies are shown as bytes and by SHA-256 prefix. The driver registered every container, volume and image before creation and removed them in `finally`.
- Temporary scripts, fixtures and logs were kept for the whole run in one scratch directory created with `mktemp -d "$TMPDIR/et.XXXXXX"`. Nothing was written outside that directory during exploration. The published copies below are the shipped evidence, not temp files. One deviation occurred in the later review step (see below); exploration itself had none.

## Journeys exercised

### 1. Tube inspection, peek/stats, and priority ordering

Goal: a producer and a worker using the documented tube commands (`use`, `watch`, `ignore`, `peek*`, `stats`, `stats-tube`, `stats-job`, `list-tubes`, `list-tube-used`, `reserve-with-timeout`) can see the right jobs in the right order.

Observed:

- `put` of three `alpha` jobs (priorities 100, 10, 50) and one `beta` job with a binary body (`\x00\xff\r\n` inside) returned `INSERTED 1..4`.
- `peek-ready` returned the highest-priority job per tube (`FOUND 2 10`, `FOUND 4 24`); `peek-buried` and `peek-delayed` returned `NOT_FOUND`. `peek <id>` and `peek-ready` on `beta` returned the exact binary body.
- `stats-job 1` reported `state: ready, pri: 100, tube: "alpha"`; `stats-tube alpha` reported `total-jobs: 3`, `stats-tube beta` reported `total-jobs: 1`; `stats` reported `cmd-put: 4, current-jobs-ready: 4`. `stats-tube nosuchtube123` returned `NOT_FOUND`. `list-tubes` listed `default, alpha, beta`.
- A worker watching only `alpha` reserved in priority order (job 2, then 3, then 1), each `RESERVED …` with the correct body, then `DELETED` each. `ignore` of the last watched tube returned `NOT_IGNORED` and the job stayed reservable. A 200-character tube name was accepted (`USING …`); 201 characters returned `BAD_FORMAT`; `use a b` returned `BAD_FORMAT`.

No bug was confirmed on this journey.

### 2. Counters, delay and state across two restarts

Goal: every job state a worker creates (ready, delayed, released with delay, buried, TTR-expired, buried-then-kicked, in-flight reserved) survives two container restarts on the same volume with its `stats-job` history intact.

Observed (persistent, `-b /data -f 0`, `use main`):

- Before the first restart: the ready job was reservable with `pri: 7, reserves: 1, releases: 1`; the delayed job (`delay: 3`) was `delayed` with `time-left: 1`; the released-with-delay job was `delayed` with `pri: 33, releases: 1`; the buried job was `buried` with `pri: 44, buries: 1`; the TTR-expired job was `ready` with `reserves: 1, timeouts: 1`; the buried-then-kicked job was `ready` with `buries: 1, kicks: 1`; the in-flight job was `reserved` with `reserves: 1, time-left: 29`.
- After the first restart: all states were present with the same priorities and (except the in-flight job, see candidates below) the same counters. The buried job was still buried; the TTR job still had `timeouts: 1`. White-box snapshot diffs for the second restart found no counter drift.
- After the second restart and a drain (kick the buried job, then reserve and delete all seven jobs), every body matched what was put. The rerun (below, driver fault 3) recorded `drained total=7 expected=7`, with each drained body printed beside its job id.

A focused delayed-job replay (10 s delay, 2 s wait, restart) showed `time-left: 7` before and `time-left: 7` after the restart, counting down to `ready` — the remaining delay is preserved, not reset. See the replay evidence below.

### 3. Ownership, disconnect/TTR handoff, and competing workers

Goal: only the reserving worker can `delete`/`release`/`bury`/`touch` a reserved job; a disconnect or TTR expiry hands the job to another worker and makes the stale owner powerless; two workers cannot both take one job; same-priority jobs are handed out in insertion order.

Observed:

- Worker B reserved the job. `delete`, `release`, `bury`/`touch` from workers A and C, and `kick-job` from worker C, each returned `NOT_FOUND`; `stats-job` still showed `state: reserved`. After the 2 s TTR expired, worker C reserved the same job (`RESERVED 1 9`); worker B's subsequent `delete` returned `NOT_FOUND`; worker C's `delete` returned `DELETED`.
- Worker B reserved a new job and disconnected; worker D reserved the same job immediately (no TTR wait) and deleted it.
- For a single race job, worker C got `RESERVED`, worker D got `TIMED_OUT` — exactly one success. Three same-priority jobs were reserved in insertion order.

A short supplementary replay confirmed the operator path the main journeys only touched: `pause-tube email 30` returned `PAUSED`, the worker's `reserve-with-timeout 0` returned `TIMED_OUT`, `stats-tube` showed `pause: 30`; `pause-tube email 0` unpaused it and the worker reserved the job; `touch` returned `TOUCHED` and kept the reservation alive past the original TTR.

Evidence: [journeys.py](evidence/2026-12-05/journeys.py) and [transcript.txt](evidence/2026-12-05/transcript.txt) (three journeys, `CANDIDATES total=0`, `drained total=7 expected=7`); [replay_delayed.py](evidence/2026-12-05/replay_delayed.py) / [replay_delayed.txt](evidence/2026-12-05/replay_delayed.txt); [replay_pause_touch.py](evidence/2026-12-05/replay_pause_touch.py) / [replay_pause_touch.txt](evidence/2026-12-05/replay_pause_touch.txt); [cleanup.txt](evidence/2026-12-05/cleanup.txt); [build.log](evidence/2026-12-05/build.log); [reviewer-fail-2026-12-05.txt](evidence/2026-12-05/reviewer-fail-2026-12-05.txt) and [reviewer-fail-2026-12-05-round2.txt](evidence/2026-12-05/reviewer-fail-2026-12-05-round2.txt) and [reviewer-fail-2026-12-05-round3.txt](evidence/2026-12-05/reviewer-fail-2026-12-05-round3.txt) (Codex FAIL outputs, preserved diagnostics).

## Confirmed bugs

None. No issue was filed.

Before concluding, open and closed issues were listed and searched (`reserve`, `delay`, `touch`, `pause`, `stats`, `peek`, `watch`, `tube`, `reserves/timeouts/restart`). Existing reports were linked instead of duplicated:

- [#36](https://github.com/jonbaldie/beanstalkd/issues/36), [#39](https://github.com/jonbaldie/beanstalkd/issues/39), [#40](https://github.com/jonbaldie/beanstalkd/issues/40), [#41](https://github.com/jonbaldie/beanstalkd/issues/41), [#42](https://github.com/jonbaldie/beanstalkd/issues/42), [#48](https://github.com/jonbaldie/beanstalkd/issues/48) — malformed-command grammar (no new malformed case was probed this pass).
- [#61](https://github.com/jonbaldie/beanstalkd/issues/61), [#66](https://github.com/jonbaldie/beanstalkd/issues/66), [#67](https://github.com/jonbaldie/beanstalkd/issues/67), [#70](https://github.com/jonbaldie/beanstalkd/issues/70), [#76](https://github.com/jonbaldie/beanstalkd/issues/76), [#82](https://github.com/jonbaldie/beanstalkd/issues/82), [#107](https://github.com/jonbaldie/beanstalkd/issues/107), [#112](https://github.com/jonbaldie/beanstalkd/issues/112) — WAL replay and counter persistence (covered by Journey 2, no repeat of the fixed cases).

## Candidates and their lifecycle outcome

| Candidate | What was seen | Outcome |
| --- | --- | --- |
| In-flight `reserves` resets on restart (Journey 2, job 7: `reserved, reserves: 1` before, `ready, reserves: 0` after) | Same shape as the TTR case that #70 fixed, but the plain-reserve path is never written to the WAL, so replay reloads the `put` record. The 2026-10-03 report already noted "reserve is never persisted upstream" and left it as a product decision inside #70; duplicating it would add no signal. | Not filed; linked to #70. Confirmed by Journey 2 and by the dedicated replay in `replay_delayed.py` (asserted `reserved/reserves=1` → `ready/reserves=0`). |
| Short-delay job showed `state: delayed, time-left: 0` after a restart (Journey 2, job 2) | `time-left` is whole seconds (`(deadline_at - now) / 1e9`), so 0 means "less than a second left", and both snapshots were taken within the same `age: 2` second. The 10 s replay showed correct preservation (7 → 7 → ready). | Rejected: timing resolution, replayed clean. |
| `ignore` of the last watched tube | Returned `NOT_IGNORED` and the job stayed reservable — matches the protocol. | Rejected: expected behaviour. |
| `stats-tube` for an unknown tube, 200/201-character tube names, `use a b` | Returned `NOT_FOUND` / `USING` / `BAD_FORMAT` as the protocol and the 2026-10-10 pass record. | Rejected: expected behaviour. |

## Driver faults (not product bugs)

- The first Journey-2 attempt asserted the second reserve would return the second job; a released job with a lower priority value was correctly returned first. The driver was changed to target jobs with `reserve-job` and the journeys were replayed from fresh state; the replay passed (`CANDIDATES total=0`). The failed transcript was overwritten by the passing replay (same file), so only this description is preserved here.
- The delayed replay's second phase used a wrong body length (12 for a 13-byte body) and got `EXPECTED_CRLF`; it stopped before the reserved-counter check in that original attempt. The delayed phase had already passed before that line; in the original attempt the reserved-counter question was answered only by Journey 2, but the fixed replay now answers it directly (see fault 3). The pause/touch replay passed on its first run.
- Independent (Codex) review on the merged tree found a third driver fault: in the original Journey-2 drain the drain client B3 never issued `watch main` after the second restart, so the drain reserved zero jobs, yet the driver still printed `PASS JOURNEY 2` (published transcript `drain TIMED_OUT` then `PASS`). The snapshot assertions before the drain were unaffected, but the claim that all seven bodies were rechecked after the drain was unproven. The report's line about `kick-job` from both A and C was likewise overstated (`kick-job` was only sent by C). Fix: the drain client now watches `main` and ignores `default` before draining, the driver logs `drained total=N expected=7` and records a candidate unless N is 7, and the delayed replay's second half now uses the correct 13-byte body and asserts the observed transition (`reserved/reserves=1` before restart, `ready/reserves=0` after — the #70 known case). All journeys and both replays were rerun from fresh state and now pass with a proven 7/7 drain (see new evidence). The superseded same-session PASS+NOTES comments (PR #115, PR #116) do not count as the independent verdict; the Codex verdict stands as FAIL until the rerun passes a fresh independent check.

## Blocked and unexplored areas

- Crash or power-loss recovery (SIGKILL, host crash, WAL corruption) — a `docker restart` is graceful and does not exercise fsync durability. Not explored.
- Shared-volume locking (two daemons on one volume) and drain mode (`SIGUSR1`) — covered in 2026-10-10 / 2026-10-03, not repeated.
- True simultaneous reserve races (two workers sending at the same instant) — Journey 3 ran the competing reserves sequentially, which proves mutual exclusion but not race behaviour under contention.
- Job sizes at the limit with persistence, custom `-z`/`-s` sizes, IPv6 and remote networks, and Docker image packaging checks beyond build/user/port — covered by prior passes and `test.sh`; not repeated.
- Limitations: single host (OrbStack, aarch64), one-second resolution on `age`/`time-left`, and no instrumented (ASan/UBSan) build this pass.

## Deviation (review step) and correction

During the independent-review step a transient comment file was written to
`/tmp/review115.md` (outside the scratch dir) and passed via
`--body-file` to `gh pr comment` on PR #115. That file was removed immediately
after the comment was posted (verified absent). The file was review input, not
exploration evidence, and no journey result depends on it. Before claiming
completion the affected review checks were rerun entirely inside a fresh
scratch dir (`mktemp -d "$TMPDIR/et.XXXXXX"`): tips, evidence existence and
claim spot-checks, issue-search (no issue filed 2026-12-05), and Docker
directory emptiness all matched the published report. The scratch dir was
then removed. The landed report text above is corrected to match.

## Cleanup

All drivers removed their containers, volumes and images in `finally` and verified absence by label (`docker container ls -a --filter label=exploration=<prefix>` and the volume/image equivalents returned empty). Docker build cache was left in place as shared state. The rerun captured this explicitly in [cleanup.txt](evidence/2026-12-05/cleanup.txt) (label-filtered container/volume/image listings empty, a final post-removal `docker image inspect et-20261205-retry:local` exiting 1 with `No such image` (exit code taken directly from the daemon call, not through a pipe), plus a grep over all container/volume/image names empty). The independent reviewer could not verify the Docker state because its sandbox denied the OrbStack socket; the parent session with socket access captured the empty listings. See appended effect checks below.

## Effect checks

The rerun/full-journeys script prints its own cleanup verification in each transcript (`CLEANUP done` plus empty label-filtered listings), and the consolidated rerun listings are in [cleanup.txt](evidence/2026-12-05/cleanup.txt):

```text
$ docker container ls -a --filter label=exploration=et-20261205-retry
(empty)
$ docker volume ls --filter label=exploration=et-20261205-retry
(empty)
$ docker image ls --filter label=exploration=et-20261205-retry
(empty, after the retry image was removed)
$ docker ... ls | grep -E "et-20261205|et-delay|et-pause"
no matching containers / no matching volumes (grep empty)
```
