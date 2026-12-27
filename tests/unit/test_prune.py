"""Unit tests for deleting the candidates of a prune preview, and its routes. The preview: test_image_filter.py."""

import json

from tests.unit.test_image_filter import dial


class TestConfirmPrune:
    """Test that confirm_prune actually deletes the right files."""

    def test_deletes_candidates(self, tmp_path):
        """Candidates listed in preview should be deleted."""
        gt_base = tmp_path / "ground_truth"
        class_dir = gt_base / "3"
        class_dir.mkdir(parents=True)

        # Create files
        (class_dir / "keep.jpg").write_bytes(b'keep')
        (class_dir / "remove1.jpg").write_bytes(b'remove1')
        (class_dir / "remove2.jpg").write_bytes(b'remove2')

        # Write hash cache
        cache_data = {"keep.jpg": "1", "remove1.jpg": "2", "remove2.jpg": "3"}
        (class_dir / ".hashes.json").write_text(json.dumps(cache_data))

        preview = {
            "classes": {
                "3": {
                    "before": 3,
                    "after": 1,
                    "removable": 2,
                    "candidates": ["remove1.jpg", "remove2.jpg"],
                }
            }
        }

        from watermeter.image_filter import confirm_prune
        result = confirm_prune(gt_base, preview)

        assert result["total_deleted"] == 2
        assert result["total_errors"] == 0
        assert (class_dir / "keep.jpg").exists()
        assert not (class_dir / "remove1.jpg").exists()
        assert not (class_dir / "remove2.jpg").exists()

    def test_missing_file_counts_as_error(self, tmp_path):
        """If a candidate file is already gone, it's counted as an error."""
        gt_base = tmp_path / "ground_truth"
        class_dir = gt_base / "5"
        class_dir.mkdir(parents=True)

        # Don't create the file -- simulate already deleted
        preview = {
            "classes": {
                "5": {
                    "before": 1,
                    "after": 0,
                    "removable": 1,
                    "candidates": ["ghost.jpg"],
                }
            }
        }

        from watermeter.image_filter import confirm_prune
        result = confirm_prune(gt_base, preview)

        assert result["total_deleted"] == 0
        assert result["total_errors"] == 1

    def test_empty_preview(self, tmp_path):
        """Empty preview should produce zero deletions."""
        gt_base = tmp_path / "ground_truth"
        gt_base.mkdir(parents=True)

        preview = {"classes": {}}

        from watermeter.image_filter import confirm_prune
        result = confirm_prune(gt_base, preview)

        assert result["total_deleted"] == 0
        assert result["total_errors"] == 0

    def test_multiple_classes(self, tmp_path):
        """Confirm prune across multiple classes."""
        gt_base = tmp_path / "ground_truth"
        for cls_name in ("0", "1", "2"):
            cls_dir = gt_base / cls_name
            cls_dir.mkdir(parents=True)
            (cls_dir / "a.jpg").write_bytes(b'a')
            (cls_dir / "b.jpg").write_bytes(b'b')
            (cls_dir / ".hashes.json").write_text(
                json.dumps({"a.jpg": "1", "b.jpg": "2"})
            )

        preview = {
            "classes": {
                "0": {"before": 2, "after": 1, "removable": 1, "candidates": ["b.jpg"]},
                "1": {"before": 2, "after": 1, "removable": 1, "candidates": ["a.jpg"]},
                "2": {"before": 2, "after": 2, "removable": 0, "candidates": []},
            }
        }

        from watermeter.image_filter import confirm_prune
        result = confirm_prune(gt_base, preview)

        assert result["total_deleted"] == 2
        assert not (gt_base / "0" / "b.jpg").exists()
        assert (gt_base / "0" / "a.jpg").exists()
        assert not (gt_base / "1" / "a.jpg").exists()
        assert (gt_base / "1" / "b.jpg").exists()
        assert (gt_base / "2" / "a.jpg").exists()
        assert (gt_base / "2" / "b.jpg").exists()


# ---------------------------------------------------------------------------
# Tests for confirm_prune path traversal protection
# ---------------------------------------------------------------------------

class TestConfirmPrunePathTraversal:
    """Test that confirm_prune blocks path traversal attempts."""

    def test_confirm_prune_blocks_path_traversal_filename(self, tmp_path):
        """Filename containing '../' should be blocked, not deleted, counted as error."""
        gt_base = tmp_path / "ground_truth"
        class_dir = gt_base / "3"
        class_dir.mkdir(parents=True)

        # Create a file that the traversal path would try to reach
        secret = tmp_path / "secret.txt"
        secret.write_bytes(b'secret_data')

        # Also create a normal file in the class dir
        (class_dir / "keep.jpg").write_bytes(b'keep')
        (class_dir / ".hashes.json").write_text(json.dumps({"keep.jpg": "1"}))

        preview = {
            "classes": {
                "3": {
                    "before": 2,
                    "after": 1,
                    "removable": 1,
                    "candidates": ["../../secret.txt"],
                }
            }
        }

        from watermeter.image_filter import confirm_prune
        result = confirm_prune(gt_base, preview)

        assert result["total_deleted"] == 0
        assert result["total_errors"] == 1
        assert result["classes"]["3"]["errors"] == 1
        # The secret file outside gt_base must still exist
        assert secret.exists()
        # The normal file must still exist
        assert (class_dir / "keep.jpg").exists()

    def test_confirm_prune_blocks_path_traversal_classname(self, tmp_path):
        """Class name containing '../' should be skipped entirely."""
        gt_base = tmp_path / "ground_truth"
        gt_base.mkdir(parents=True)

        # Create a file outside gt_base that traversal would target
        outside_dir = tmp_path / "etc"
        outside_dir.mkdir(parents=True)
        (outside_dir / "passwd").write_bytes(b'root:x:0:0')

        preview = {
            "classes": {
                "../../../etc": {
                    "before": 1,
                    "after": 0,
                    "removable": 1,
                    "candidates": ["passwd"],
                },
                # Also include a backslash variant
                "..\\etc": {
                    "before": 1,
                    "after": 0,
                    "removable": 1,
                    "candidates": ["passwd"],
                },
            }
        }

        from watermeter.image_filter import confirm_prune
        result = confirm_prune(gt_base, preview)

        # Both malicious classes should be skipped entirely (not in result)
        assert result["total_deleted"] == 0
        assert result["total_errors"] == 0
        assert result["classes"] == {}
        # The file outside gt_base must still exist
        assert (outside_dir / "passwd").exists()


# ---------------------------------------------------------------------------
# Tests for API endpoints
# ---------------------------------------------------------------------------

class TestPruneAPIEndpoints:
    """Test /api/training-data/prune/preview and /confirm endpoints."""

    def test_preview_invalid_type(self, test_client):
        """Preview with invalid type should return 400."""
        resp = test_client.post(
            "/api/training-data/prune/preview",
            json={"type": "invalid"},
        )
        assert resp.status_code == 400
        data = resp.json()
        assert data["success"] is False

    def test_confirm_invalid_type(self, test_client):
        """Confirm with invalid type should return 400."""
        resp = test_client.post(
            "/api/training-data/prune/confirm",
            json={"type": "invalid"},
        )
        assert resp.status_code == 400

    def test_confirm_without_preview(self, test_client):
        """Confirm without prior preview should return 409."""
        # Clear any stored previews
        import watermeter.routes.models as models_mod
        models_mod._prune_previews.clear()

        resp = test_client.post(
            "/api/training-data/prune/confirm",
            json={"type": "digits"},
        )
        assert resp.status_code == 409
        data = resp.json()
        assert "preview" in data["message"].lower()

    def test_preview_returns_structure(self, test_client, tmp_path):
        """Preview should return expected JSON structure."""
        # Set up a fake ground_truth dir
        gt_base = tmp_path / "training" / "digits" / "ground_truth"
        cls_dir = gt_base / "0"
        cls_dir.mkdir(parents=True)
        (cls_dir / "a.jpg").write_bytes(b'a')
        (cls_dir / ".hashes.json").write_text(json.dumps({"a.jpg": "abcd"}))

        # Patch training path
        import watermeter.routes.models as models_mod
        svc_mock = models_mod.watermeter_service.get_service()
        svc_mock.config = {
            'low_confidence': {
                'save_path': str(tmp_path / "training"),
                'dedup_threshold': 10,
            }
        }

        resp = test_client.post(
            "/api/training-data/prune/preview",
            json={"type": "digits"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True
        assert "total_before" in data
        assert "total_after" in data
        assert "total_removable" in data
        assert "median_class_size" in data
        assert "classes" in data

    def test_preview_then_confirm(self, test_client, tmp_path):
        """Full workflow: preview then confirm."""
        gt_base = tmp_path / "training" / "arrows" / "ground_truth"

        # Class "0.0": 10 images, 5 of them copies of another one
        cls_dir = gt_base / "0.0"
        cls_dir.mkdir(parents=True)
        for i in range(5):
            (cls_dir / f"unique_{i}.jpg").write_bytes(dial(i * 2))
        for i in range(5):
            (cls_dir / f"unique_0_copy_{i}.jpg").write_bytes(dial(0, seed=i + 1))
        (cls_dir / ".hashes.json").write_text("{}")  # left by an older version

        # Class "1.0": 1 image (small class, pulls median down)
        cls_dir2 = gt_base / "1.0"
        cls_dir2.mkdir(parents=True)
        (cls_dir2 / "solo.jpg").write_bytes(dial(1))

        import watermeter.routes.models as models_mod
        svc_mock = models_mod.watermeter_service.get_service()
        svc_mock.config = {
            'low_confidence': {
                'save_path': str(tmp_path / "training"),
                'dedup_threshold': 10,
            }
        }

        # Step 1: Preview
        # median of [10, 1] = 5 (int of 5.5)
        # class "0.0" has 10, can go to 5 -> max 5 removable, has 5 dups -> actual 5
        resp = test_client.post(
            "/api/training-data/prune/preview",
            json={"type": "arrows"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_removable"] == 5

        # Step 2: Confirm
        resp = test_client.post(
            "/api/training-data/prune/confirm",
            json={"type": "arrows"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_deleted"] == 5

        # Verify correct number of files remain
        remaining = list(cls_dir.glob("*.jpg"))
        assert len(remaining) == 5

    def test_confirm_clears_preview(self, test_client, tmp_path):
        """After confirm, stored preview should be cleared."""
        gt_base = tmp_path / "training" / "digits" / "ground_truth"
        cls_dir = gt_base / "1"
        cls_dir.mkdir(parents=True)
        (cls_dir / "a.jpg").write_bytes(b'a')
        (cls_dir / ".hashes.json").write_text(json.dumps({"a.jpg": "1234"}))

        import watermeter.routes.models as models_mod
        svc_mock = models_mod.watermeter_service.get_service()
        svc_mock.config = {
            'low_confidence': {
                'save_path': str(tmp_path / "training"),
                'dedup_threshold': 10,
            }
        }

        # Preview
        test_client.post("/api/training-data/prune/preview", json={"type": "digits"})

        # Confirm
        test_client.post("/api/training-data/prune/confirm", json={"type": "digits"})

        # Second confirm should fail -- preview was cleared
        resp = test_client.post(
            "/api/training-data/prune/confirm",
            json={"type": "digits"},
        )
        assert resp.status_code == 409
