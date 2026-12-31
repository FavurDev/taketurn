# Proposal: a lease for recording the desktop

**Status: proposed.** Nothing in TakeTurn's public API depends on it. `taketurn.window.selkies_video`
takes any object with the three methods below, and TakeTurn ships none.

## Why

TakeTurn records with the desktop's own H.264 recorder, which needs no viewer. It films the whole
desktop, with every application on it. So the program in charge of the desktop has to allow each
recording, and has to know when it is over.

## What TakeTurn asks of the lease

```python
class RecordingLease(Protocol):
    def acquire(self, timeout_s: float) -> None: ...  # raises when it is refused or late
    def held(self) -> bool: ...
    def release(self) -> None: ...  # safe to call twice, never raises
```

1. TakeTurn calls `acquire` right before the recorder starts, and not when a sequence asks for no
   video. If it raises, nothing is recorded, and the sequence runs without a video.
2. `held` is asked ten times a second, from another thread. When the lease has ended, or `held` raises,
   the recorder is stopped and the file is deleted.
3. `release` follows once the recorder has said that it is off. If it does not answer, TakeTurn reports
   that, gives the film up, keeps the lease, and tries once a second to stop it.
4. One TakeTurn object makes one film at a time. A second sequence that wants one at the same time runs
   without it, and its result says so.

## What we propose on the wire

The local socket that Favur's ghost viewer already has, unchanged:

- A Unix socket, by default `/config/.XDG/favur-recording.sock`, that only the desktop's user can open.
- The client connects. The other side answers `ready\n` when the lease begins, or closes the
  connection to refuse it.
- The lease lasts as long as the connection. Either side ends it by closing. When a process dies, the
  system closes its connection, so no lease is left behind.
- **If the connection ends and the recorder is still on, the side that gave the lease stops it.** TakeTurn
  does that itself in every other case. It cannot when it was killed.
- One lease at a time.

## To decide together

1. **Is the ghost viewer needed?** TakeTurn's recorder does not read `/tmp/pixelflux_record` and works
   with no viewer at all. The lease could then be a permission only, and start no encoder.
2. **Where does the path of the socket come from?** We propose that the caller gives it to TakeTurn, with
   no default inside the SDK.
3. **What does a refusal look like?** Closing the connection says no, without a reason. One line such as
   `busy\n` before it would give one.
4. **May the other side end a lease early?** We propose yes. TakeTurn then deletes that recording.
5. **How long may one lease last?** TakeTurn's limit is the time limit of the sequence.

After that, the socket client can become a part of TakeTurn. Until then it exists only in the live test,
where the recorder is found off when a lease begins and off when it ends.
