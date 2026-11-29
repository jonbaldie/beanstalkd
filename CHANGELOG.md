# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.13] - 2026-11-29

### Fixed
- WAL replay now rejects records that change an existing job's body size,
  closing a heap-buffer overflow (#107). `patches/replay-body-size.patch`
  checks the immutable size before updating job metadata in both replay
  readers, including short records. `ct-tests/replay-body-size.c` covers
  v5/v7 full and short records.
- WAL replay after a restart with a smaller `max-job-size` (`-z`) now skips
  the oversized framed record and replays later jobs in the same binlog
  instead of stopping the file (#112). `patches/replay-max-job-size.patch`
  skips exactly the stored body size without allocating the body; the job
  is still not created. `ct-tests/replay-max-job-size.c` covers legal jobs
  after the oversized record, and the `verify-wal-replay` CBMC harness
  asserts skip-without-allocation.
- The Dockerfile build stage now upgrades packages (`apk upgrade
  --no-cache`), so its zlib reaches 1.4-r0 like the runtime stage, and
  `test.sh` `zlib_fixed` fails if the installed zlib is below 1.4-r0 (#109,
  #111). See `docs/security/zlib-1.4-applicability.md` for the per-fix
  applicability evidence.

### Changed
- WAL persistence integration tests 15-18 share one conformance seam
  through `tests/persistence.py` over the shared protocol client, with
  structured job/restart/field diffs (#74, #110).
- Added a CBMC formal verification skill for WAL replay size acceptance
  and rejection (`verify-wal-replay`, #106). No daemon behaviour changed
  by this entry alone.

## [1.0.12] - 2026-11-08

### Changed
- Share a beanstalk protocol client across integration tests while retaining
  malformed-command, stream synchronization, and persistence checks (#51, #104).

## [1.0.11] - 2026-11-04

### Changed
- Apply daemon patches in the order declared by `patches/series`, with inventory
  validation shared by the image build and standalone C tests (#57, #99).
- Keep the `reserve-job` client connected until daemon shutdown in the
  persistence restart regression test (#64, #100).
- Select integration cases with `test.sh --test` and route Docker operations
  through an injectable command (#52, #101).
- Record worker recovery exploratory testing and evidence (#102).

## [1.0.10] - 2026-10-27

### Changed
- Run the patched upstream C tests standalone or during the Docker build using a
  shared, manifest-driven test assembly (#85, #93).
- Share test resource ownership receipts across the integration harness so
  cleanup checks distinguish owned resources from unrelated Docker resources
  (#86, #88, #92, #94).
- Add queue recovery exploratory reports and evidence (#91, #95).

## [1.0.9] - 2026-10-11

### Fixed
- Jobs whose body is `max-job-size` or `max-job-size - 1` bytes now survive a
  daemon restart when persistence is enabled (`-b <wal_dir>`), together with
  every later job in the same binlog file (#82). `put` stores a job with its
  trailing CRLF, but WAL replay compared that stored size against
  `max-job-size` itself, rejected the job as too big and stopped reading the
  file. Upstream v1.13 and master still have this bug, so the image now also
  applies `patches/replay-max-job-size.patch`, which allows for the CRLF.
  Binlogs written before the fix replay correctly. `test.sh` and the image's
  `make check` now cover jobs at the boundary and the jobs after them.

## [1.0.8] - 2026-10-07

### Changed
- The `Makefile` now owns the image reference as one overridable `IMAGE`
  variable (default `jonbaldie/beanstalkd:latest`). `make test` passes it to
  every integration script, so `IMAGE=<tag> make test` tests the image it just
  built, and CI pushes through a new `make push` target instead of naming the
  tag itself (#65). `test_makefile.sh` checks that `build`, `test` and `push`
  share the same image.

## [1.0.7] - 2026-10-04

### Fixed
- Jobs released with delay 0 (`release <id> <pri> 0`) now persist their new
  priority and their `reserves` and `releases` counters to the Write-Ahead Log
  (WAL) when persistence is enabled (`-b <wal_dir>`), instead of reverting to
  their pre-release priority and zeroed counters upon daemon restart (#66).
  `OP_RELEASE` only wrote to the WAL for a nonzero delay; the Alpine package's
  daemon (1.13) and upstream master still have this bug, so the image now also
  applies `patches/release-wal-persistence.patch`, which writes every release
  to the WAL.
- `test.sh` now asserts that a job released with delay 0 keeps its new
  priority and counters across a daemon restart on a persistent volume (#66).
- Buried jobs no longer gain an extra `buries` count in `stats-job` on every
  daemon restart when persistence is enabled (`-b <wal_dir>`) (#67). WAL
  replay restored buried jobs through `bury_job()`, which counts a new bury on
  top of the count already read from the WAL; the Alpine package's daemon
  (1.13) and upstream master still have this bug, so the image now also
  applies `patches/replay-bury-count.patch`, which keeps the recovered count.
- `test.sh` now asserts that a job buried once still reports `buries: 1` after
  two daemon restarts on a persistent volume (#67).
- Jobs whose reservation timed out (TTR expired) now keep their `timeouts` and
  `reserves` counters in `stats-job` across a daemon restart when persistence
  is enabled (`-b <wal_dir>`), instead of reverting to 0 (#70).
  `conn_timeout()` returned the job to the ready queue without writing the
  WAL; the Alpine package's daemon (1.13) and upstream master still have this
  bug, so the image now also applies
  `patches/ttr-timeout-wal-persistence.patch`, which writes the updated job
  record to the WAL on TTR expiry.
- `test.sh` now asserts that a job whose TTR expired once still reports
  `reserves: 1` and `timeouts: 1` after a daemon restart on a persistent
  volume (#70).
- Jobs whose TTR expires while their worker stays connected no longer
  intermittently stay `reserved` forever, with a negative `time-left` (#76).
  When the daemon checked the job at exactly its deadline, `conn_timeout()`
  treated it as not yet expired and never rescheduled the connection; the
  Alpine package's daemon (1.13) and upstream master still have this bug, so
  the image now also applies `patches/ttr-expiry-tick-boundary.patch`, which
  expires a job once its deadline is reached.

## [1.0.6] - 2026-09-30

### Fixed
- Jobs reserved from the buried or delayed state via `reserve-job` now persist
  their updated state to the Write-Ahead Log (WAL) when persistence is enabled
  (`-b <wal_dir>`), preventing them from reverting back to `Buried` or `Delayed`
  upon daemon restart or crash recovery (#61). The Alpine package's daemon (1.13)
  still has this bug, as does upstream master, so the image now builds the daemon
  from pinned upstream `v1.13` source plus `patches/reserve-job-wal-persistence.patch`,
  which reserves WAL space and writes the job's transition to the WAL when
  reserving from `Buried` or `Delayed`; the patched binary replaces the package
  binary and everything else about the package is unchanged.
- `test.sh` now asserts that buried and delayed jobs reserved via `reserve-job`
  and returned to ready (or held in-flight during restart) persist across a
  daemon restart on a persistent volume and recover as `Ready` (#61).

## [1.0.5] - 2026-09-23

### Changed
- Unified `test.sh` container startup, port checks, readiness checks, and
  persistent-volume restarts behind one helper, with clearer failure diagnostics.
- Extended `test_cleanup.sh` to verify container logs are reported when Docker
  creates a container and then returns a failed `docker run` result.

## [1.0.4] - 2026-09-20

### Fixed
- Malformed `put` commands whose declared body size exceeds max-job-size
  (such as `put 0 0 0 70000 ` with trailing whitespace, or
  `put 0 0 0 70000 foo` with an extra argument) are now rejected with
  `BAD_FORMAT` instead of hanging in bit-bucket mode waiting for a body
  the client never sends (#48). The Alpine package's daemon (1.13) still
  has this bug, as does upstream master, so the image now builds the
  daemon from pinned upstream `v1.13` source plus
  `patches/put-oversize-trailing-garbage.patch`, which validates
  command-line syntax before considering `JOB_TOO_BIG`; the patched
  binary replaces the package binary and everything else about the
  package is unchanged.
- `test.sh` now asserts that malformed oversize `put` commands return
  `BAD_FORMAT` without hanging, that a pipelined valid `put` after the
  malformed line is executed rather than swallowed, and that a
  well-formed oversize `put` still returns `JOB_TOO_BIG` (#48).

## [1.0.3] - 2026-09-13

### Fixed
- Command lines beginning with `quit` that are not exactly `quit\r\n`
  (such as `quitgarbage` or `quit foo`) are now rejected with `BAD_FORMAT`
  instead of silently closing the connection (#42). The Alpine package's
  daemon (1.13) still has this bug, as does upstream master, so the image now
  builds the daemon from pinned upstream `v1.13` source plus
  `patches/quit-prefix.patch`, which adds the same trailing-garbage length
  guard to the `OP_QUIT` dispatch case that `OP_STATS` already has; the
  patched binary replaces the package binary and everything else about the
  package is unchanged.
- `test.sh` now asserts that malformed quit prefixes return `BAD_FORMAT`,
  that `statsgarbage` continues to return `BAD_FORMAT`, and that a valid
  `quit\r\n` still closes the connection without a reply (#42).
- Commands without space delimiters between `pause-tube` and the tube argument
  (such as `pause-tubedefault 5`) are now rejected with `UNKNOWN_COMMAND`
  instead of pausing the tube (#41). The Alpine package's daemon (1.13) still
  has this bug, as does upstream master, so the image now builds the daemon
  from pinned upstream `v1.13` source plus `patches/pause-tube-delimiter.patch`,
  which defines `CMD_PAUSE_TUBE` as `"pause-tube "` so a space delimiter is
  required after the command name; the patched binary replaces the package binary
  and everything else about the package is unchanged.
- `test.sh` now asserts that `pause-tube` commands lacking a space delimiter
  return `UNKNOWN_COMMAND`, leave tube pause state and stats unmutated, and that
  valid `pause-tube` commands continue to succeed (#41).
- Fixed daemon hang when a command line splits `\r\n` across the 224-byte
  read buffer boundary (`LINE_BUF_SIZE`): `c->cmd_read == LINE_BUF_SIZE`
  previously discarded `c->cmd` by resetting `c->cmd_read = 0`, discarding the
  `\r` at index 223, and `scan_line_end()` did not inspect index 223. The daemon
  hung in `STATE_WANT_ENDLINE` waiting for a line terminator already received,
  and swallowed subsequent commands as the missing terminator (#40).
  The image now builds with `patches/split-buffer-hang.patch`, which preserves
  a trailing `\r` across the transition to or continuation of `STATE_WANT_ENDLINE`
  and loops in `scan_line_end()` across all occurrences of `\r`.
- `test.sh` now asserts that split-boundary command lines, chunked deliveries,
  multiple-boundary splits, and pipelined commands return `BAD_FORMAT` immediately
  and preserve protocol stream synchronization (#40).
- Malformed `reserve-with-timeout` bounds are now rejected with `BAD_FORMAT`
  instead of mutating the ready queue: `reserve-with-timeout 1garbage`
  (trailing garbage), `... 0 foo` (trailing argument), and `... 0 ` (trailing
  whitespace) previously returned `RESERVED id bytes` and moved a ready job to
  reserved (#39). The Alpine package's daemon (1.13) still has this bug, as
  does upstream master, so the image now builds the daemon from pinned
  upstream `v1.13` source plus `patches/reserve-timeout-bound.patch`, which
  validates the bound with the daemon's own `read_u32()` full-consumption
  check (passing `NULL` for the end pointer, as the final argument of every
  other command is validated); the patched binary replaces the package binary
  and everything else about the package is unchanged.
- `test.sh` now asserts both the response and the queue state for malformed
  and valid `reserve-with-timeout` bounds, so a future parser regression
  cannot pass by checking response text alone (#39).

## [1.0.2] - 2026-09-10

### Fixed
- Malformed `kick` bounds are now rejected with `BAD_FORMAT` instead of
  mutating the buried queue: `kick 1garbage` (trailing garbage) and `kick -1`
  (negative bound) previously returned `KICKED n` and kicked every buried job
  to ready (#36). The Alpine package's daemon (1.13) still has this bug, so the
  image now builds the daemon from pinned upstream `v1.13` source plus
  `patches/kick-bound.patch`, which validates the bound with the daemon's own
  `read_u32()`; the patched binary replaces the package binary and everything
  else about the package is unchanged.
- `test.sh` now asserts both the response and the queue state for malformed
  and valid `kick` bounds, so a future parser regression cannot pass by
  checking response text alone (#36).
- `test.sh` and `test_busy_port.sh` now bind all test-only beanstalkd port
  mappings to `127.0.0.1`, preventing temporary queues from being reachable on
  other host interfaces (#32).
- `test.sh` now scopes the default-run volume regression check to mounts on its
  own test container, so it no longer treats unrelated host volumes as leaks
  or deletes them (#31).
- `test.sh` now names its Docker resources with a random per-run suffix and tags
  them with an ownership label, and teardown removes only labelled resources.
  Previously every name was derived from `$$` alone and cleanup force-removed
  those names unconditionally, so a recycled PID let the suite adopt and then
  destroy a container or volume a user already owned (#30).
- `test.sh` refuses to reuse a pre-existing persistence volume instead of
  silently adopting it, and now also cleans up on `HUP`/`INT`/`TERM` (#30).

## [1.0.1] - 2026-09-08

### Fixed
- `test.sh` maps a random localhost port instead of host :11300, so `make test`
  no longer fails with docker exit 125 when that port is already allocated (#25, #28).
- Removed `VOLUME ["/data"]` from the image: a default (non-persistent) run
  attached an unused anonymous volume to `/data`, and `docker rm -f` never
  deletes anonymous volumes, so they accumulated on the host (#24, #27). Named-volume
  persistence (`docker run -v vol:/data ... beanstalkd -b /data`) is unchanged;
  the beanstalk-owned `/data` directory in the image is what makes it work.
- `test.sh` cleans up anonymous `/data` volumes on teardown using `docker rm -fv` (#26).
- `test.sh` assigns container names before execution to guarantee cleanup of
  created containers even when `docker run` fails early (#22).
- Pre-created `/data` with `beanstalk:daemon` ownership in `Dockerfile`, allowing
  the unprivileged `beanstalk` daemon user to acquire WAL locks when using
  Docker-managed named persistence volumes (#21).
- Added pre-flight check in `test.sh` to fail fast with a clear error message
  when host dependency `python3` is missing (#19, #20).
- Fixed `test.sh` process inspection to query the daemon's effective user in the
  container process table (`ps -o user,comm`) rather than evaluating a transient
  `whoami` exec process (#9, #14).
- Inlined package installation in `Dockerfile` via `apk add --no-cache beanstalkd`,
  resolving Hadolint DL3020 and eliminating temporary `install.sh` artifacts from
  intermediate layers (#10, #13).
- Fixed `test.sh` EXIT trap quoting (ShellCheck SC2064) and double-quoted variable
  expansions (ShellCheck SC2086) (#11, #12).

### Security
- Upgraded Alpine base image packages during build (`apk upgrade --no-cache`) to
  resolve CVE-2026-14456 in `libcrypto3` and `libssl3` (#8, #15).

### Changed
- Replaced Beads issue tracking with GitHub Issues and added agent skills
  configuration documentation in `docs/agents/` (#16).

## [1.0.0] - 2026-09-06

### Added
- Integration test suite in `test.sh` verifying:
  - Beanstalkd daemon responds with `OK` to `stats` command on port 11300 over TCP.
  - Process executes as unprivileged `beanstalk` user rather than `root`.
  - Temporary installation script `/install.sh` is removed from final image.
  - Container image metadata explicitly declares `EXPOSE 11300/tcp`.
  - Image size guard enforcing Alpine lightweight footprint under 20 MB (current: ~8 MB).
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) replacing deprecated Travis CI.
- Automated Docker Hub publishing pipeline pushing `jonbaldie/beanstalkd:latest` on push to `master`.
- Issue and task tracking integration with Beads (`bd`).

### Changed
- Migrated base image package installation to use `apk add --no-cache`.
- Switched default `CMD` to exec array format `["beanstalkd", "-p", "11300"]`.

### Security
- Added non-root user `USER beanstalk` to run the daemon with unprivileged permissions.
- Removed deprecated `MAINTAINER` instruction from `Dockerfile`.

[1.0.11]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.10...v1.0.11
[1.0.10]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.9...v1.0.10
[1.0.9]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.8...v1.0.9
[1.0.8]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.7...v1.0.8
[1.0.7]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.6...v1.0.7
[1.0.6]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.5...v1.0.6
[1.0.5]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.4...v1.0.5
[1.0.4]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.3...v1.0.4
[1.0.3]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/jonbaldie/beanstalkd/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/jonbaldie/beanstalkd/releases/tag/v1.0.0
