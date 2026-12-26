"""Model management integration tests."""

import pytest

pytestmark = pytest.mark.integration


def test_suggested_architectures(api):
    entries = api.get("/api/models/architectures").json()
    assert "resnet18" in [entry["name"] for entry in entries]
    assert all(entry["group"] and "parameters" in entry["facts"] and entry["text"] for entry in entries)


def test_list_architectures(api):
    """All matches, not only the first 50. Needs the file that is created with the image."""
    r = api.get("/api/models/architectures", params={"q": "resnet"})
    assert r.status_code == 200
    entries = r.json()
    assert len(entries) > 50
    assert all("resnet" in entry["name"] and "parameters" in entry["facts"] for entry in entries)


def test_list_architectures_short_query_returns_empty(api):
    """Query too short (<2 chars) returns empty list."""
    r = api.get("/api/models/architectures", params={"q": "r"})
    assert r.status_code == 200
    assert r.json() == []


def test_list_digits_models(api):
    r = api.get("/api/models", params={"model_type": "digits"})
    assert r.status_code == 200
    data = r.json()
    assert data["success"] is True
    assert "models" in data


def test_list_arrows_models(api):
    r = api.get("/api/models", params={"model_type": "arrows"})
    assert r.status_code == 200
    data = r.json()
    assert data["success"] is True
    assert "models" in data


def test_training_data_stats(api):
    r = api.get("/api/training-data/stats")
    assert r.status_code == 200
    data = r.json()
    assert data["success"] is True
    assert "ground_truth" in data


def test_model_not_found(api):
    r = api.get("/api/models/digits/nonexistent_model_xyz_999")
    assert r.status_code == 404
