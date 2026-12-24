"""Training E2E integration tests.

These tests start real training jobs. They finish within a few minutes on the ground-truth slice of a self-started
container; against --base-url they train on everything that instance has. On a slow host raise the limit with
WATERMETER_TEST_TRAINING_TIMEOUT (seconds).
"""

import os
import time

import pytest

from .cooldown import post_after_cooldown

pytestmark = pytest.mark.integration

# Small config for fast training
FAST_TRAINING_CONFIG = {
    "model_type": "digits",
    "architecture": "mobilenetv3_small_050",
    "resolution": 32,
    "seeds": [42],
    "epochs": 1,
    "batch_size": 8,
    "step_size": 1.0,
    "notes": "integration-test",
    "auto_benchmark": False,
}

TRAINING_TIMEOUT = int(os.environ.get("WATERMETER_TEST_TRAINING_TIMEOUT", "300"))


def _has_enough_ground_truth(api, model_type="digits", min_images=10):
    """Check if enough ground truth data exists. Returns (bool, count)."""
    stats = api.get("/api/training-data/stats").json()
    gt = stats.get("ground_truth", {}).get(model_type, {})
    total = sum(gt.values()) if isinstance(gt, dict) else 0
    return total >= min_images, total


def _poll_training_status(api, timeout=TRAINING_TIMEOUT):
    """Poll until training is no longer running. Returns final status dict."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = api.get("/api/training/status")
        assert r.status_code == 200
        status = r.json()
        training = status.get("training")
        if not training or training.get("status") not in ("running", "starting"):
            return status
        time.sleep(3)
    pytest.fail(f"Training did not complete within {timeout}s")


def _model_ids(api):
    r = api.get("/api/models", params={"model_type": "digits"})
    assert r.status_code == 200
    return {m["id"] for m in r.json()["models"]}


@pytest.fixture(autouse=True)
def remove_trained_models(api):
    """Delete every model (and failed or cancelled leftover) that a test created on the instance."""
    before = _model_ids(api)
    yield
    for model_id in _model_ids(api) - before:
        api.delete(f"/api/models/digits/{model_id}")
    assert _model_ids(api) == before


def _get_logs(api, job_id):
    """Fetch training logs for a job."""
    r = api.get(f"/api/training/logs/{job_id}")
    if r.status_code == 200:
        return r.json().get("logs", [])
    return []


def test_training_e2e(api):
    """Full training cycle: start -> poll -> verify model created -> cleanup."""
    enough, total = _has_enough_ground_truth(api)
    if not enough:
        pytest.skip(f"Not enough digits ground truth data ({total} images)")

    before = _model_ids(api)

    # Start training
    r = post_after_cooldown(api, "/api/training/start", **FAST_TRAINING_CONFIG)
    assert r.status_code == 200
    data = r.json()
    assert data["success"] is True
    job_id = data["job_id"]

    # Poll until done
    final = _poll_training_status(api)
    training = final.get("training")

    if training and training["status"] == "failed":
        logs = _get_logs(api, job_id)
        log_tail = "\n".join(logs[-20:]) if logs else "(no logs)"
        pytest.fail(f"Training failed. Last logs:\n{log_tail}")

    if training:
        assert training["status"] in ("completed", "idle")

    # The trained model appears in the model list (remove_trained_models deletes it afterwards)
    new_models = _model_ids(api) - before
    assert len(new_models) == 1 and not next(iter(new_models)).startswith("_failed_"), new_models

    # Check logs were recorded
    r = api.get(f"/api/training/logs/{job_id}")
    assert r.status_code == 200


def test_training_cancel(api):
    """Start training and immediately cancel it."""
    enough, total = _has_enough_ground_truth(api)
    if not enough:
        pytest.skip(f"Not enough digits ground truth data ({total} images)")

    r = post_after_cooldown(api, "/api/training/start", **FAST_TRAINING_CONFIG)
    assert r.status_code == 200
    job_id = r.json()["job_id"]

    # Cancel
    r = api.post("/api/training/cancel", params={"job_id": job_id})
    assert r.status_code == 200
    assert r.json()["success"] is True

    # The flag is checked between batches, so wait until the job has really stopped
    training = _poll_training_status(api).get("training")
    if training:
        # "failed" is acceptable if training failed before cancel took effect
        assert training["status"] in ("cancelled", "idle", "completed", "failed")


def test_training_queue(api):
    """Start two jobs, verify queue, then clean up."""
    enough, total = _has_enough_ground_truth(api)
    if not enough:
        pytest.skip(f"Not enough digits ground truth data ({total} images)")

    # Start first job
    r = post_after_cooldown(api, "/api/training/start", **FAST_TRAINING_CONFIG)
    assert r.status_code == 200
    job1_id = r.json()["job_id"]

    # Start second job — should be queued
    r = api.post("/api/training/start", json=FAST_TRAINING_CONFIG)
    assert r.status_code == 200
    data = r.json()
    assert data["success"] is True
    assert data.get("queued") is True

    # Verify queue has entries
    r = api.get("/api/training/status")
    queue = r.json().get("queue", [])
    assert len(queue) >= 1

    # Clear queue
    r = api.delete("/api/training/queue")
    assert r.status_code == 200

    # Cancel running job
    api.post("/api/training/cancel", params={"job_id": job1_id})

    # Wait for cleanup
    _poll_training_status(api)
