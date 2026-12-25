"""Tests for TrainingConfig Pydantic model — learning_rate field."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from watermeter.training_manager import TrainingManager, _path_part


class TestTrainingConfigLearningRate:
    """Test the learning_rate field on TrainingConfig."""

    def test_default_learning_rate(self):
        """Default learning rate should be 3e-4."""
        from watermeter.routes.training import TrainingConfig

        config = TrainingConfig(
            model_type="digits",
            architecture="resnet18",
            resolution=128,
            seeds=[42],
        )
        assert config.learning_rate == pytest.approx(3e-4)

    def test_custom_learning_rate(self):
        """Custom learning rate should be accepted."""
        from watermeter.routes.training import TrainingConfig

        config = TrainingConfig(
            model_type="digits",
            architecture="resnet18",
            resolution=128,
            seeds=[42],
            learning_rate=1e-4,
        )
        assert config.learning_rate == pytest.approx(1e-4)

    def test_learning_rate_zero_rejected(self):
        """LR of 0 should be rejected."""
        from watermeter.routes.training import TrainingConfig

        with pytest.raises(ValidationError):
            TrainingConfig(
                model_type="digits",
                architecture="resnet18",
                resolution=128,
                seeds=[42],
                learning_rate=0.0,
            )

    def test_learning_rate_negative_rejected(self):
        """Negative LR should be rejected."""
        from watermeter.routes.training import TrainingConfig

        with pytest.raises(ValidationError):
            TrainingConfig(
                model_type="digits",
                architecture="resnet18",
                resolution=128,
                seeds=[42],
                learning_rate=-1e-3,
            )

    def test_learning_rate_too_high_rejected(self):
        """LR above 1.0 should be rejected."""
        from watermeter.routes.training import TrainingConfig

        with pytest.raises(ValidationError):
            TrainingConfig(
                model_type="digits",
                architecture="resnet18",
                resolution=128,
                seeds=[42],
                learning_rate=2.0,
            )

    def test_learning_rate_passed_through_dict(self):
        """LR should survive .dict() serialization for the training manager."""
        from watermeter.routes.training import TrainingConfig

        config = TrainingConfig(
            model_type="digits",
            architecture="resnet18",
            resolution=128,
            seeds=[42],
            learning_rate=5e-4,
        )
        d = config.dict()
        assert d["learning_rate"] == pytest.approx(5e-4)


REQUEST = {"model_type": "digits", "architecture": "resnet18", "resolution": 64, "seeds": [1]}
PATHS = ["x/../../../../../outside/y", "..", "a/b", "a\\b", "", "a\n", "/etc", ".hidden", "a..b", "x" * 101]


class TestNamesInPaths:
    """Model type and architecture become parts of folder names."""

    @pytest.mark.parametrize("change", [*({"architecture": p} for p in PATHS), *({"model_type": p} for p in PATHS)])
    def test_start_refuses_a_path(self, test_client, monkeypatch, change):
        import watermeter.routes.training as training

        manager = MagicMock()
        monkeypatch.setattr(training, "get_training_manager", lambda: manager)
        response = test_client.post("/api/training/start", json={**REQUEST, **change})
        assert response.status_code == 422
        manager.start_training.assert_not_called()

    def test_every_timm_model_is_accepted(self):
        """The search of the page offers all of them."""
        import timm

        from watermeter.routes.training import TrainingConfig

        for name in {*timm.list_models(), *timm.list_models(pretrained=True)}:
            assert TrainingConfig(**{**REQUEST, "architecture": name}).architecture == name
            assert _path_part(name) == name

    @pytest.mark.parametrize("change", [*({"architecture": p} for p in PATHS), *({"model_type": p} for p in PATHS)])
    def test_failed_training_stays_in_the_model_folder(self, change):
        job = SimpleNamespace(config={**REQUEST, **change}, started_at=None)
        folder = TrainingManager._get_failure_dir(None, job)
        assert folder is None or folder.resolve().parent == Path("/app/models/digits")
