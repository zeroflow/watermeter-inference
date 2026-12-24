# Project guide

Complements the root `CLAUDE.md` (commands, architecture, git). Only what the code does not show belongs here.

**Core value:** the value Home Assistant shows is either correct and current, or visibly flagged as not. It is never silently wrong or frozen.

## Constraints

- **Compatibility:** other people run this image at home and upgrade by pulling `:latest`/`:dev`. Config and `/data` must keep working without manual edits, except setting the password on first visit.
- **Stack:** stay within FastAPI/Starlette, Jinja2, HTMX and vanilla JS. Add minimal dependencies.
- **Secrets:** the password hash must not live in the user-editable `config.yaml`.

## Conventions

- **Reading loop:** expected failures never raise into it. Record the failure, keep the previous value.
- **State:** only `WatermeterService` mutates `current_state` and `previous_value`; routes call its methods. Each JSON file under `/data` has one writer (`StateStore`, `FailureStore`, `PipelineMetrics`).
- **Facade:** put new logic in a focused module, not in `watermeter_service.py`.
- **Concurrency:** `asyncio.Lock` for async-only state, `threading.Lock` for state shared with training threads. Blocking work in async code goes through `asyncio.to_thread`.
- **Circular imports:** `app.py` imports the routers at the bottom on purpose. New route modules get the service from `watermeter_service.py`, not from `app.py`.
- **Labels and IDs:** positions are `digit_1`…, `analog_1`…; class labels are strings.
- **Calibration files:** bump `CALIBRATION_VERSION` when the on-disk shape changes.
- **Style:** `X | None` and `list[str]` in new code, dataclasses for multi-field results, no `print` in the service. Keep the quote style of the file; do not reformat unrelated lines.

## Planning

- Changes are planned in `openspec/` (order in `openspec/config.yaml`).
- `.planning/` is the archive of the former GSD workflow: read it for the reasoning behind earlier decisions, do not update it.
