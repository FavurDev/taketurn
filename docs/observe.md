# Observation (`tt.observe`)

Capture window-focused PNG observations of the session's bound window,
then crop regions or resolve grid cells for coordinate mapping.

```python
from taketurn import TakeTurn

tt = TakeTurn(storage_root="./storage")
try:
    session_id = tt.window.attach_window(title_contains="Calculator")
    observation = tt.observe.capture(session_id, label="post_input")
    print(observation.observation_id)
    print(observation.client_bounds.width, observation.client_bounds.height)
    cropped = tt.observe.crop(session_id, observation, {"x": 0, "y": 0, "width": 100, "height": 100})
    print(cropped.observation_id)
finally:
    tt.shutdown()
```

Captures never include background clutter: only the bound window's client
area is recorded. `grid` resolves a cell reference such as `"B2"` into
`Bounds` within the client area for anchored clicks.
