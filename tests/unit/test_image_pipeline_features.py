"""
Unit tests for ImagePipeline's feature-alignment integration (alignment.method).
"""

from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytest

import watermeter.image_pipeline as ip

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "meter_snapshot.jpg"

DIGIT_ROIS = [{"x": 0.29 + i * 0.07, "y": 0.28, "width": 0.07, "height": 0.13} for i in range(5)]
ANALOG_ROIS = [
    {"x": 0.62, "y": 0.48, "width": 0.14, "height": 0.17},
    {"x": 0.56, "y": 0.66, "width": 0.14, "height": 0.17},
    {"x": 0.41, "y": 0.73, "width": 0.14, "height": 0.17},
    {"x": 0.23, "y": 0.66, "width": 0.14, "height": 0.17},
]


def make_config(method="features", markers=None, rotation=0.0, fisheye=0.0):
    return {
        "detection": {
            "digits": {"count": len(DIGIT_ROIS), "rois": DIGIT_ROIS},
            "analogs": {"count": len(ANALOG_ROIS), "rois": ANALOG_ROIS},
            "markers": markers or [],
            "rotation": rotation,
            "fisheye_correction": fisheye,
        },
        "alignment": {"method": method, "min_inliers": 30, "min_inlier_ratio": 0.3},
    }


def encode(img):
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    assert ok
    return buf.tobytes()


def shifted(img, dx=14, dy=-9, angle=1.5):
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    M[0, 2] += dx
    M[1, 2] += dy
    return cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REPLICATE)


@pytest.fixture
def reference_img():
    img = cv2.imread(str(FIXTURE))
    assert img is not None
    return img


@pytest.fixture
def pipeline_factory(tmp_path, reference_img):
    ref_path = tmp_path / "reference_raw.jpg"
    cv2.imwrite(str(ref_path), reference_img, [cv2.IMWRITE_JPEG_QUALITY, 95])

    def _make(config):
        p = ip.ImagePipeline(config)
        p.REFERENCE_PATH = ref_path
        return p

    return _make


def decode(b):
    return cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)


class TestFeatureMethod:
    def test_aligns_shifted_frame_and_crops_same_content(self, pipeline_factory, reference_img):
        pipeline = pipeline_factory(make_config())
        images, alignment = pipeline.process_whole_image(encode(shifted(reference_img)))

        assert alignment.success is True
        assert alignment.method == "features"
        assert alignment.inliers >= 30
        assert alignment.marker_confidences == [pytest.approx(alignment.inlier_ratio)]
        assert images is not None and set(images) >= {"digit_1", "analog_1"}

        ref_images, _ = pipeline_factory(make_config(method="template")).process_whole_image(encode(reference_img))
        diff = np.mean(np.abs(decode(images["digit_3"][0]).astype(int) - decode(ref_images["digit_3"][0]).astype(int)))
        assert diff < 12, f"aligned crop differs from reference crop (mean abs diff {diff:.1f})"

    def test_reference_gets_same_rotation_and_fisheye_as_live_frame(self, pipeline_factory, reference_img):
        # Live frame is the raw reference itself; both must go through rotation + fisheye
        pipeline = pipeline_factory(make_config(rotation=18.4, fisheye=-0.16))
        images, alignment = pipeline.process_whole_image(encode(reference_img))
        assert alignment.success is True, alignment.error_reason
        assert np.allclose(alignment.homography, np.eye(3), atol=2e-2)

    def test_failure_without_markers_is_fail_closed(self, pipeline_factory, reference_img):
        pipeline = pipeline_factory(make_config())
        images, alignment = pipeline.process_whole_image(encode(np.full_like(reference_img, 128)))
        assert images is None
        assert alignment.success is False
        assert alignment.method == "features"
        assert alignment.error_reason == "insufficient_matches"

    def test_failure_with_markers_falls_back_to_template(self, pipeline_factory, reference_img):
        markers = [{"x": 0.1, "y": 0.1, "width": 0.05, "height": 0.05}] * 2
        pipeline = pipeline_factory(make_config(markers=markers))
        blank = np.full_like(reference_img, 128)
        template_ok = ip.AlignmentResult(success=True, image=blank, marker_confidences=[0.9, 0.9])
        with patch.object(pipeline, "_align_with_markers", return_value=template_ok) as tmpl:
            images, alignment = pipeline.process_whole_image(encode(blank))
        tmpl.assert_called_once()
        assert alignment.success is True
        assert alignment.method == "template"
        assert images is not None


def _broken_reference(kind: str, path: Path) -> None:
    whole = FIXTURE.read_bytes()
    if kind == "missing":
        path.unlink()
    elif kind == "grey":
        path.write_bytes(encode(np.full((480, 640, 3), 128, np.uint8)))
    elif kind == "directory":
        path.unlink()
        path.mkdir()
    else:
        path.write_bytes({"empty": b"", "half": whole[: len(whole) // 2], "text": b"<html>Not found</html>"}[kind])


BROKEN_REFERENCES = {
    "missing": "reference_missing",
    "empty": "reference_unusable",
    "half": "reference_unusable",
    "text": "reference_unusable",
    "grey": "reference_unusable",
    "directory": "reference_unusable",
}
MARKER = {"x": 0.1, "y": 0.1, "width": 0.05, "height": 0.05}


class TestReferenceNotUsable:
    """Configured alignment never switches itself off."""

    @pytest.mark.parametrize("markers", [[], [MARKER]], ids=["no marker", "one marker"])
    @pytest.mark.parametrize("kind, reason", BROKEN_REFERENCES.items())
    def test_without_two_markers_the_reading_fails(self, pipeline_factory, reference_img, kind, reason, markers):
        pipeline = pipeline_factory(make_config(markers=markers))
        _broken_reference(kind, pipeline.REFERENCE_PATH)
        images, alignment = pipeline.process_whole_image(encode(shifted(reference_img)))
        assert images is None and alignment.image is None
        assert (alignment.success, alignment.method, alignment.error_reason) == (False, "features", reason)

    @pytest.mark.parametrize("kind", BROKEN_REFERENCES)
    def test_two_markers_are_the_second_method(self, pipeline_factory, reference_img, kind):
        pipeline = pipeline_factory(make_config(markers=[MARKER] * 2))
        _broken_reference(kind, pipeline.REFERENCE_PATH)
        template_ok = ip.AlignmentResult(success=True, image=reference_img, marker_confidences=[0.9, 0.9])
        with patch.object(pipeline, "_align_with_markers", return_value=template_ok) as tmpl:
            images, alignment = pipeline.process_whole_image(encode(reference_img))
        tmpl.assert_called_once()
        assert images is not None and alignment.method == "template"

    def test_reference_lost_and_replaced_while_running(self, pipeline_factory, reference_img):
        """The cached aligner of the lost image is not used, and a new image needs no restart."""
        pipeline = pipeline_factory(make_config())
        frame = encode(reference_img)
        assert pipeline.process_whole_image(frame)[1].success is True
        good = pipeline.REFERENCE_PATH.read_bytes()
        pipeline.REFERENCE_PATH.unlink()
        assert pipeline.process_whole_image(frame)[1].error_reason == "reference_missing"
        pipeline.REFERENCE_PATH.write_bytes(good)
        assert pipeline.process_whole_image(frame)[1].success is True


class TestAlignmentNotConfigured:
    """Installs without alignment, or with markers only, never look at the reference image."""

    @pytest.mark.parametrize("kind", BROKEN_REFERENCES)
    @pytest.mark.parametrize("markers", [[], [MARKER]], ids=["no marker", "one marker"])
    @pytest.mark.parametrize(
        "alignment_cfg", [None, {}, {"method": "template"}], ids=["absent", "no method", "template"]
    )
    def test_reading_goes_on_without_alignment(self, pipeline_factory, reference_img, alignment_cfg, markers, kind):
        config = make_config(markers=markers)
        del config["alignment"]
        if alignment_cfg is not None:
            config["alignment"] = alignment_cfg
        pipeline = pipeline_factory(config)
        _broken_reference(kind, pipeline.REFERENCE_PATH)
        images, alignment = pipeline.process_whole_image(encode(reference_img))
        assert images is not None
        assert (alignment.success, alignment.method) == (True, "none")

    @pytest.mark.parametrize("kind", BROKEN_REFERENCES)
    def test_template_with_two_markers(self, pipeline_factory, reference_img, kind):
        markers = [
            {"x": 0.3, "y": 0.3, "width": 0.1, "height": 0.1},
            {"x": 0.6, "y": 0.6, "width": 0.1, "height": 0.1},
        ]
        pipeline = pipeline_factory(make_config(method="template", markers=markers))
        _broken_reference(kind, pipeline.REFERENCE_PATH)
        h, w = reference_img.shape[:2]
        grey = cv2.cvtColor(reference_img, cv2.COLOR_BGR2GRAY)
        pipeline._marker_templates = [
            grey[int(m["y"] * h) :, int(m["x"] * w) :][: int(m["height"] * h), : int(m["width"] * w)] for m in markers
        ]
        images, alignment = pipeline.process_whole_image(encode(reference_img))
        assert images is not None
        assert (alignment.success, alignment.method) == (True, "template")


class TestAlignerCache:
    def test_aligner_reused_between_frames(self, pipeline_factory, reference_img):
        pipeline = pipeline_factory(make_config())
        pipeline.process_whole_image(encode(reference_img))
        first = pipeline._feature_aligner
        pipeline.process_whole_image(encode(shifted(reference_img)))
        assert first is not None and pipeline._feature_aligner is first

    def test_roi_change_rebuilds_aligner(self, pipeline_factory, reference_img):
        pipeline = pipeline_factory(make_config())
        pipeline.process_whole_image(encode(reference_img))
        first = pipeline._feature_aligner
        new_config = make_config()
        new_config["detection"]["digits"]["rois"] = DIGIT_ROIS[:4]
        pipeline.config = new_config
        pipeline.process_whole_image(encode(reference_img))
        assert pipeline._feature_aligner is not first

    def test_invalidate_clears_aligner(self, pipeline_factory, reference_img):
        pipeline = pipeline_factory(make_config())
        pipeline.process_whole_image(encode(reference_img))
        pipeline.invalidate_marker_cache()
        assert pipeline._feature_aligner is None


class TestTemplateDefault:
    def test_template_is_default_method(self, pipeline_factory, reference_img):
        config = make_config()
        del config["alignment"]["method"]
        images, alignment = pipeline_factory(config).process_whole_image(encode(reference_img))
        # No markers configured -> trivially aligned, feature path not taken
        assert alignment.method == "none"
        assert images is not None
