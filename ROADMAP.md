# Roadmap

actionpack names each minor release after an action movie, in alphabetical order. The GitHub release is the lowercase slug of the title, and patch releases share their minor's codename.

## Released

| Version | Codename | Release |
|---|---|---|
| 1.8.0 | Gravity | [`gravity`](https://github.com/withtwoemms/actionpack/releases/tag/1.8.0) (current) |
| 1.7.x | Fantastic Planet | [`fantastic-planet`](https://github.com/withtwoemms/actionpack/releases/tag/1.7.0) |
| 1.6.0 | Ex Machina | [`ex-machina`](https://github.com/withtwoemms/actionpack/releases/tag/1.6.0) |
| 1.5.0 | The Deer Hunter | [`deer-hunter`](https://github.com/withtwoemms/actionpack/releases/tag/1.5.0) |
| 1.4.0 | Con Air | [`con-air`](https://github.com/withtwoemms/actionpack/releases/tag/1.4.0) |
| 1.1.0 | Beverly Hills Cop | [`beverly-hills-cop`](https://github.com/withtwoemms/actionpack/releases/tag/1.1.0) |
| 1.0.0 | Alita: Battle Angel | [`alita-battle-angel`](https://github.com/withtwoemms/actionpack/releases/tag/1.0.0) |

## Planned

**Packaging and dependencies (complete, shipped in 1.8.0).** No API changes.
- Python 3.8 through 3.14 supported, with a `pyproject.toml` and modern packaging.
- Dependency checks use `importlib` instead of a `pip` subprocess, so actionpack works in environments without `pip`.
- The pinned OSlash and validators dependencies are removed. `Left` and `Right` stay importable.
- CI and publishing modernized.

**1.8.0 Gravity (complete).** Timeouts and real concurrency.
- A timeout is declared with `Action.timeout` or passed to `perform(timeout=...)`. Past the deadline, `perform` returns `Left(TimeoutError)`, and `Result` reports `abandoned=True` if the work is still running. This is timeout return: the work is not stopped unless it checks the deadline.
- A cooperative `deadline` helper lets long Actions check the clock between steps and stop themselves.
- `RetryPolicy` accepts a total time `budget`.
- `Pipeline` can stop at its first failure with `stop_on_failure`.
- The process-wide lock is removed. See the thread safety notes below.

**1.9.0 Hellboy.** Async Actions, which bring cancellation on deadline.
- An Action can define `async def instruction`, and `await action.aperform()` returns the same `Result` as `perform()`.
- When an async Action runs past its timeout, the work is cancelled. The `Result` holds a `TimeoutError` with `abandoned=False`, since nothing is left running.
- The instruction and the call are chosen independently, which gives four modes:

  | | `perform()` | `aperform()` |
  |---|---|---|
  | `def instruction` | Runs on the caller's thread. A timeout abandons the work. | Runs on a worker thread, so the event loop stays free. A timeout abandons the work. |
  | `async def instruction` | Runs on an event loop that `perform()` drives. A timeout cancels the work. | Runs on the caller's event loop. A timeout cancels the work. |

- `perform()` on an async Action from inside a running event loop is an error that points to `aperform()`.
- To follow: a reaction runs the way its own instruction is written. Under `aperform` it is awaited, so an async reaction runs on the event loop and a synchronous one runs on a worker thread. Under `perform` it is performed as before.
- To follow: `reaction=` accepts a callable that receives the Action and its `Result` and returns the Action to perform. The reaction then fires after the `Result` is built, so it can record what happened or compensate only on failure.
- To follow: async execution for `Procedure` and `KeyedProcedure`, with a concurrency limit and cancellation of the remaining Actions at the first failure, and a `deadline` that follows async tasks as well as threads.

**1.10.0 Iron Man.** `actionpack.actions` moves to a separate contrib package. This is a breaking change.
- To decide: whether `RetryPolicy` stays in core.

**Later candidates.** Not scheduled.
- Process execution for synchronous Actions. A process can be stopped, which a thread cannot, so this is the route to cancelling synchronous work. The Action and its result would need to be picklable.
- An awaitable `RetryPolicy`. It awaits the wrapped Action and sleeps on the event loop, where today it holds a worker thread while it waits.
- A `RetryPolicy` that can start from a recorded attempt count and start time, so a caller that journals attempts can continue a retry after a restart.

## Thread safety in 1.8.0

The global lock protected every `perform` call. Removing it means thread safety is the caller's responsibility, with these rules.

- An Action instance can be performed from several threads only if its state does not change during a perform. Set `name` and any other attributes before sharing it.
- `RetryPolicy` is single-use and serialized. Concurrent performs of one instance run one at a time, and performing it a second time is an error.
- `Procedure` objects hold iterators. Build one per thread, or use the per-instance lock below.
- Actions that touch shared resources, such as writing the same file, need their own locks.
- For Actions that must run one at a time, set `serialized = True` on the class. Each instance then gets its own lock, and `perform` calls on that instance run in sequence.

The timeout worker keeps running after the caller gives up. If the Action is `serialized`, later performs on that instance wait for the worker to finish. Otherwise they can overlap with it.
