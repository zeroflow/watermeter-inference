"""Runs the recognition beside the event loop, and notices when it hangs.

A call into the driver that never returns cannot be ended. So it runs in a thread that nobody has to wait for, and
the lock of the models knows for how long the current position has been running.
"""

import asyncio
import logging
import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING, Any

from .health import format_age

if TYPE_CHECKING:  # config_utils imports this module
    from .camera_position import Picture

logger = logging.getLogger(__name__)

HANG_S = 120  # one position; it normally takes about 10 ms
WAIT_S = 5  # how long a page waits behind one position
_LOOK_S = 1

_exit = os._exit  # replaced in tests


class RecognitionHangs(RuntimeError):
    """One position takes far too long. The call behind it may never return."""

    def __init__(self, seconds: float, consequence: str = ""):
        super().__init__(f"The recognition has not answered for {format_age(seconds)}{consequence}")


class ModelLock:
    """One user of the models at a time. Never waits longer than ``wait_s`` behind a single position."""

    def __init__(self):
        self._lock = threading.RLock()
        self._since: float | None = None  # start of the current position; only the holder of the lock writes it

    @property
    def busy_s(self) -> float:
        """How long the current position has been running, whoever asked for it. 0 while models are loaded."""
        since = self._since
        return 0.0 if since is None else time.monotonic() - since

    def check(self) -> None:
        """Raise RecognitionHangs if the current position takes too long."""
        if (busy := self.busy_s) > HANG_S:
            raise RecognitionHangs(busy)

    @contextmanager
    def models(self, wait_s: float = HANG_S, consequence: str = "") -> Iterator[None]:
        """Hold the lock to load or change the models, which can take any time."""
        while not self._lock.acquire(timeout=0 if self.busy_s > wait_s else _LOOK_S):
            if (busy := self.busy_s) > wait_s:
                raise RecognitionHangs(busy, consequence)
        try:
            yield
        finally:
            self._lock.release()

    @contextmanager
    def position(self, wait_s: float = HANG_S) -> Iterator[None]:
        """Hold the lock to recognize one position."""
        with self.models(wait_s):
            self._since = time.monotonic()
            try:
                yield
            finally:
                self._since = None


async def _in_thread(lock: ModelLock, function: Callable, *args) -> Any:
    """Result of ``function``, or RecognitionHangs. The event loop goes on in the meantime."""
    lock.check()  # no further thread that would only wait
    loop = asyncio.get_running_loop()
    outcome = loop.create_future()

    def finish(set_outcome: Callable, value: Any) -> None:
        if not outcome.done():
            set_outcome(value)

    def work() -> None:
        try:
            arguments = outcome.set_result, function(*args)
        except BaseException as e:
            arguments = outcome.set_exception, e
        with suppress(RuntimeError):  # the event loop was closed in the meantime
            loop.call_soon_threadsafe(finish, *arguments)

    # Not asyncio.to_thread(): those threads are waited for at the end of the process
    threading.Thread(target=work, name="recognition", daemon=True).start()
    try:
        while not (await asyncio.wait({outcome}, timeout=_LOOK_S))[0]:
            lock.check()
        return outcome.result()
    finally:
        outcome.cancel()  # no effect on a result


async def recognize_image(inference, model_type: str, image: bytes) -> dict:
    """Prediction for one image that somebody waits for on a page."""
    return await _in_thread(inference.lock, lambda: inference.predict_from_bytes(model_type, image, wait_s=WAIT_S))


async def recognize_reading(
    inference,
    config: dict,
    images: dict[str, tuple[bytes, str]],
    dials: dict | None,
    picture: "Picture | None" = None,
) -> dict[str, dict]:
    """Predictions for all positions of a reading, ``images`` are (image, "digits" or "arrows") by position.

    ``dials`` are the regions of the dials and ``picture`` what the images show, for the check of the calibration.

    A position that fails gets the class ERROR. Raises RecognitionHangs if one does not come to an end.
    """
    logger.info(f"Running inference on {len(images)} images")
    given_up = threading.Event()
    try:
        predictions = await _in_thread(inference.lock, _recognize_all, inference, config, images, dials, picture, given_up)
    finally:
        given_up.set()
    if any("error" not in prediction for prediction in predictions.values()):
        inference.has_worked = True
    logger.info(f"Inference completed for {len(predictions)} images")
    return predictions


def _recognize_all(
    inference, config: dict, images: dict, dials: dict | None, picture: "Picture | None", given_up: threading.Event
) -> dict[str, dict]:
    # ROI edits replace the config without reloading the backend: re-check calibrated arrows
    inference.update_arrow_rois(dials, picture)
    correction = config.get("correction", {})
    top_k = correction.get("top_k", 3) if correction.get("enabled", False) else None
    predictions: dict[str, dict] = {}
    for position, (image, model_type) in images.items():
        if given_up.is_set():
            break
        prediction = {"id": position, "class": "ERROR", "confidence": 0.0, "model": model_type, "image_bytes": image}
        try:
            if top_k is None:
                result = inference.predict_from_bytes(model_type, image, image_id=position)
            else:
                results = inference.predict_detailed_from_bytes(model_type, image, top_k=top_k, image_id=position)
                result = results[0]
                prediction["top_k"] = results
            # bin_width: floored class of a discrete dial model (calculate_total); digit: counts as read (whole_number)
            kept = ("class", "confidence", "bin_width", "digit")
            prediction.update({key: result[key] for key in kept if key in result})
            logger.debug(f"{position}: {result['class']} ({result['confidence']:.3f})")
        except RecognitionHangs:
            raise
        except Exception as e:
            logger.error(f"Inference failed for {position}: {e}")
            prediction["error"] = str(e)
        predictions[position] = prediction
    return predictions


def end_process(say_goodbye: Callable[[], None]) -> None:
    """End now, so that the restart policy of the container starts the app again.

    A normal end would wait for the thread that hangs. ``say_goodbye`` tells Home Assistant.
    """
    logger.critical(
        "The recognition hangs, so the app ends now. The restart policy of the container starts it again; a running "
        "training is lost"
    )
    try:
        say_goodbye()
    except Exception as e:
        logger.error(f"Home Assistant could not be told: {e}")
    finally:
        _exit(1)
