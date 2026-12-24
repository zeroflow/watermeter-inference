"""Unit tests for synthetic data generation API routes."""

from unittest.mock import MagicMock

import pytest

import watermeter.routes.synthetic as synthetic_module


class TestSyntheticRoutes:
    """Tests for /api/synthetic/* endpoints."""

    @pytest.fixture(autouse=True)
    def isolated_generation(self, monkeypatch):
        """Own status for every test, and no real generation.

        A generation thread outlives the test that started it and resets ``running`` in a later one.
        """
        status = synthetic_module._GenerationStatus(
            {
                "running": False,
                "job_id": None,
                "progress": 0,
                "total": 0,
                "message": "Idle",
                "type": None,
            }
        )
        monkeypatch.setattr(synthetic_module, "_generation_status", status)
        monkeypatch.setattr(synthetic_module, "_run_generation", lambda config, job_id: None)

    def test_generate_endpoint_exists(self, test_client, monkeypatch):
        mock_tm = MagicMock()
        mock_tm.active_training_job = None
        monkeypatch.setattr(synthetic_module, "get_training_manager", lambda: mock_tm)

        response = test_client.post(
            "/api/synthetic/generate",
            json={
                "type": "digits",
                "count_per_class": 5,
                "seed": 42,
            },
        )
        assert response.status_code == 200

    def test_generate_returns_job_id(self, test_client, monkeypatch):
        mock_tm = MagicMock()
        mock_tm.active_training_job = None
        monkeypatch.setattr(synthetic_module, "get_training_manager", lambda: mock_tm)

        response = test_client.post(
            "/api/synthetic/generate",
            json={
                "type": "digits",
                "count_per_class": 5,
                "seed": 42,
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert "job_id" in data
        assert data["success"] is True

    def test_generate_invalid_type(self, test_client):
        response = test_client.post(
            "/api/synthetic/generate",
            json={
                "type": "invalid",
                "count_per_class": 5,
                "seed": 42,
            },
        )
        assert response.status_code == 422

    def test_status_endpoint_exists(self, test_client):
        response = test_client.get("/api/synthetic/status")
        assert response.status_code == 200

    def test_status_returns_fields(self, test_client):
        response = test_client.get("/api/synthetic/status")
        data = response.json()
        assert "running" in data
        assert "job_id" in data
        assert "progress" in data
        assert "message" in data

    def test_delete_endpoint_exists(self, test_client, monkeypatch):
        mock_gen = MagicMock()
        mock_gen.delete_synthetic.return_value = 0
        monkeypatch.setattr(synthetic_module, "SyntheticGenerator", lambda base_dir: mock_gen)

        response = test_client.delete("/api/synthetic/digits")
        assert response.status_code == 200

    def test_delete_returns_count(self, test_client, monkeypatch):
        mock_gen = MagicMock()
        mock_gen.delete_synthetic.return_value = 42
        monkeypatch.setattr(synthetic_module, "SyntheticGenerator", lambda base_dir: mock_gen)

        response = test_client.delete("/api/synthetic/digits")
        data = response.json()
        assert "deleted" in data
        assert data["deleted"] == 42

    def test_delete_invalid_type(self, test_client):
        response = test_client.delete("/api/synthetic/invalid")
        assert response.status_code == 400

    def test_generate_conflict_when_running(self, test_client, monkeypatch):
        """POST /generate returns 409 when generation is already running."""
        synthetic_module._generation_status["running"] = True

        response = test_client.post(
            "/api/synthetic/generate",
            json={
                "type": "digits",
                "count_per_class": 5,
                "seed": 42,
            },
        )
        assert response.status_code == 409

    def test_generate_conflict_when_training(self, test_client, monkeypatch):
        """POST /generate returns 409 when training is active."""
        mock_job = MagicMock()
        mock_job.status.value = "running"
        mock_tm = MagicMock()
        mock_tm.active_training_job = mock_job
        monkeypatch.setattr(synthetic_module, "get_training_manager", lambda: mock_tm)

        response = test_client.post(
            "/api/synthetic/generate",
            json={
                "type": "digits",
                "count_per_class": 5,
                "seed": 42,
            },
        )
        assert response.status_code == 409

    def test_delete_conflict_when_running(self, test_client, monkeypatch):
        """DELETE returns 409 when generation is running."""
        synthetic_module._generation_status["running"] = True

        response = test_client.delete("/api/synthetic/digits")
        assert response.status_code == 409
