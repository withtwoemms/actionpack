# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Entries before 1.0.0 are not listed here. They remain in the git tags.

## [Unreleased]

### Changed

- `ROADMAP.md` describes the scope of 1.9.0 and lists process execution as a later candidate.
- `ROADMAP.md` adds reactions that follow their instruction and receive their Action's `Result` to 1.9.0, and lists an awaitable and a resumable `RetryPolicy` as later candidates.

### Added

- `Action.aperform`, an awaitable `perform` that returns the same `Result`. An Action can define `async def instruction`. A synchronous instruction awaited with `aperform` runs on a worker thread, so the event loop stays free. The `aperform` name and the approach of gathering Actions on an event loop come from #157 by @nickflink and @solunaceae.
- An async instruction that runs past its timeout is cancelled. Its `Result` holds a `TimeoutError` and is not `abandoned`, since nothing is left running. Cancelling the caller cancels the instruction.
- `serialized` applies to `aperform`: awaited performs of one instance run one at a time on an event loop.
- `perform` runs an Action with `async def instruction` on an event loop it drives, so a synchronous caller gets cancellation on timeout. This holds in `Procedure` and `KeyedProcedure`, threaded or not. `deadline` works inside such an instruction, and `serialized` holds across threads.
- `Procedure.aexecute` and `KeyedProcedure.aexecute` perform Actions concurrently on the caller's event loop and yield each `Result` as it finishes. `max_concurrency` limits how many run at once. With `stop_on_failure`, the first failure cancels the Actions still running, and the ones waiting for a turn never start. Gathering Actions on an event loop was first proposed in #157 by @nickflink and @solunaceae.
- `deadline` follows async tasks as well as threads. An async instruction awaited with `aperform` sees its deadline, concurrent Actions each see their own, and tasks an instruction starts inherit it.
- `Action.InsideEventLoop`, raised when `perform` is called on an async Action while an event loop is running. Use `aperform` there.

### Fixed

- A release build takes its version from the tag that triggered it, and fails if the built files do not match. A release candidate and a final release can share a commit, with plain or annotated tags.

## [1.8.0] - 2026-12-16

### Changed

- Python 3.8 through 3.14 are supported and tested. Python 3.7 is no longer supported.
- actionpack installs with no dependencies. `Left`, `Right` and `Either` come from `actionpack.either`, and URL validation uses the standard library.
- `MakeRequest` reports an invalid URL with `MakeRequest.InvalidURL`, a `ValueError`.
- Dependency checks use `importlib` instead of a `pip` subprocess, so `requires` works in environments without `pip`.
- Packaging moves to `pyproject.toml`, and the package ships a `py.typed` marker.
- `README.md` covers timeouts, `deadline`, thread safety and the `uv` and `make` development setup, with a migration note for `Action.lock`.
- `ROADMAP.md` lists the planned minor releases and the thread-safety rules for 1.8.0.

### Added

- `Pipeline(..., stop_on_failure=True)` returns the first failure as-is and never constructs the remaining Actions. By default the failure is still handed to the next Action's constructor.
- `Action.timeout` declares a deadline in seconds for every perform of an Action, and `perform(timeout=...)` overrides it for one call. A perform that runs past the deadline returns `Left(TimeoutError)`. The result's `abandoned` flag is set, and the worker thread keeps running because it cannot be stopped. A serialized Action makes later performs wait for it.
- `Action.serialized` opts an Action into running its own performs one at a time.
- `Action.react_when_abandoned` and `perform(react_when_abandoned=...)` choose whether the reaction of a perform that ran past its timeout still runs. It runs by default.
- `actionpack.deadline` lets an instruction running under a timeout stop itself: `remaining()`, `expired()` and `check()`, which raises `TimeoutError` once the deadline has passed.
- `RetryPolicy(..., budget=...)` caps the seconds spent across all attempts and the delays between them. No attempt starts once the budget is spent, and an attempt in flight is not interrupted.

### Removed

- The pinned `OSlash` and `validators` dependencies.
- The process-wide lock around `perform`, including `Action.lock`. Actions run concurrently unless they set `serialized = True`. Callers that share a resource across threads must guard it with their own lock.

### Fixed

- A `Pipeline` shared by threads, or performed more than once, gives each perform its own pass over its Actions and leaves `Pipeline.Fitting` kwargs untouched.
- `RetryPolicy` no longer sleeps after its final failed attempt before giving up.
- `RetryPolicy` reports an invalid `jitter_percentage` with its own message.
- `Procedure` and `KeyedProcedure` run their Actions through `perform` when executing across threads, so `serialized` and `timeout` apply there too.
- `Write` writes the prefix and the data together for bytes in append mode and overwrite mode, and for str in overwrite mode.

## [1.7.15] - 2022-11-28

### Added

- `RetryPolicy.Effort` records the attempts and the culmination of a retry run.

## [1.7.14] - 2022-11-22

### Added

- `RetryPolicy.Backoff` provides constant and exponential backoff strategies.

## [1.7.13] - 2022-10-31

### Changed

- `RetryPolicy` ergonomic improvements.

## [1.7.12] - 2022-10-19

### Fixed

- An expired `RetryPolicy` no longer waits before giving up.

## [1.7.11] - 2022-10-17

### Fixed

- `RetryPolicy` delay proceeds the performance of the wrapped Action.

## [1.7.10] - 2022-10-10

### Changed

- Additional test coverage.

## [1.7.9] - 2022-09-12

### Changed

- Additional `Call` test covering `Closure` with an iterator argument.

## [1.7.8] - 2022-09-07

### Fixed

- A successful `RetryPolicy` records its initial attempt.

## [1.7.7] - 2022-03-02

### Changed

- Improved test coverage.

## [1.7.6] - 2022-02-26

### Added

- Actions can declare reActions.

## [1.7.5] - 2022-02-25

### Added

- `RetryPolicy` records its attempts.

## [1.7.4] - 2022-02-11

### Added

- `mkdir` option on `Write`.

## [1.7.3] - 2022-02-10

### Added

- `Call` Actions can be pipelined.

## [1.7.2] - 2022-01-24

### Fixed

- `Pipeline` can be performed more than once.

## [1.7.1] - 2022-01-21

### Changed

- `Action.Guise` renamed to `Action.Construct`.

## [1.7.0] - 2022-01-21

### Fixed

- A failed `Action` instantiation no longer interrupts.

## [1.6.0] - 2022-01-20

### Changed

- `Procedure` avoids wasteful argument unpacking on instantiation.
- Better object representations for `Procedure` and `Result`.

## [1.5.3] - 2022-01-18

### Changed

- Python buildtooling updated.

## [1.5.2] - 2021-10-24

### Fixed

- `Write` accepts exceptions.

## [1.5.0] - 2021-10-20

### Changed

- `ReadBytes` and `WriteBytes` renamed to `Read` and `Write`.
- `Write` can write to standard out and standard error.
- `Pipeline.Receiver` adds flexibility in choosing `Action` kwargs.

## [1.4.0] - 2021-10-18

### Added

- `Pipeline` abstraction.

## [1.2.2] - 2021-09-29

### Fixed

- `FileExistsError` validation.

## [1.1.0] - 2021-04-14

### Added

- `Action` definitions can declare internal requirements with the `requires` class keyword.

## [1.0.0] - 2021-04-13

### Changed

- `Procedure` execution concurrency is governed by the boolean option `synchronously`.
