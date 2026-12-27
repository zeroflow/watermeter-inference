"""Duplicates among training images: names, the comparison, the images on disk, and deleting on request."""

import threading
import time

import cv2
import numpy as np
import pytest

from tests.unit.synthetic_dial import render_dial
from watermeter import image_filter
from watermeter.image_filter import (
    SeenImages,
    StoredImages,
    compute_prune_preview,
    delete_waiting_duplicates,
    labelled_dial_value,
    parse_name,
    picture,
)


def jpeg(image) -> bytes:
    return cv2.imencode(".jpg", image)[1].tobytes()


def dial(value, seed=0) -> bytes:
    return jpeg(render_dial(cv2, value, seed=seed))


def digit(text="5", moved=0.0, seed=0) -> bytes:
    """A digit on its wheel, moved up by a part of the image height. ``seed`` changes the camera noise."""
    image = np.full((164, 128), 170, np.uint8)
    for number, y in ((text, 125), (str((int(text) + 1) % 10), 125 + 164)):
        cv2.putText(image, number, (22, int(y - moved * 164)), cv2.FONT_HERSHEY_SIMPLEX, 4, 40, 12)
    noise = np.random.default_rng(seed).normal(0, 3, image.shape)
    return jpeg(np.clip(image + noise, 0, 255).astype(np.uint8))


def seen_with(model_type, position, reading, image) -> SeenImages:
    seen = SeenImages()
    seen.add(model_type, position, reading, picture(image))
    return seen


# ----- Names -----


@pytest.mark.parametrize(
    "name, expected",
    [
        ("analog_1_20260105120000123456_label=3.47.jpg", ("analog_1", "3.47")),
        ("digit_2_20260105120000123456_label=NAN.jpg", ("digit_2", "NAN")),
        ("digit_2_20260105120000123456_label=5_1.jpg", ("digit_2", "5")),  # moved beside one of the same name
        ("digit_3_20260105120000.jpg", ("digit_3", None)),  # uncertain image
        ("analog_4_20260105_120000.jpg", ("analog_4", None)),  # sent from Home
        ("main_dig1_20260105120000123456_label=5.jpg", ("main_dig1", "5")),  # separate images
        ("analog_1_20260105120000123456_label=3.47_label=5.2.jpg", ("analog_1", "3.47")),  # sent back to labelling
        ("5.7_image.jpg", (None, None)),
        ("img001_label=5.jpg", (None, "5")),
        ("label=.jpg", (None, None)),
        ("20260105120000.jpg", (None, None)),
        ("ä ö\n_.jpg", (None, None)),
    ],
)
def test_names(name, expected):
    assert parse_name(name) == expected


@pytest.mark.parametrize(
    "folder, name, value",
    [
        ("3.4", "analog_1_20260105120000123456_label=3.47.jpg", 3.47),
        ("2.9", "analog_1_20260105120000123456_label=2.97.jpg", 2.97),
        ("9.9", "analog_1_20260105120000123456_label=9.99.jpg", 9.99),
        ("5.2", "analog_1_20260105120000123456_label=3.47.jpg", 5.2),  # corrected
        ("3.5", "analog_1_20260105120000123456_label=3.47.jpg", 3.5),
        ("3.4", "analog_1_20260105120000123456_label=3.4.jpg", 3.4),  # older version
        ("3", "x_label=3.07.jpg", 3.07),
        ("3.4", "upload.jpg", 3.4),
    ],
)
def test_value_of_a_labelled_dial(tmp_path, folder, name, value):
    assert labelled_dial_value(tmp_path / folder / name) == value


# ----- Comparison -----


def test_same_view_is_a_duplicate():
    assert seen_with("digits", "digit_1", "5", digit()).contains("digits", "digit_1", "5", picture(digit(seed=1)))
    assert seen_with("arrows", "analog_1", "3.47", dial(3.47)).contains(
        "arrows", "analog_1", "3.49", picture(dial(3.49, seed=1))
    )


@pytest.mark.parametrize(
    "stored, new, duplicate",
    [
        ("9.99", "0.01", True),
        ("3.47", "3.51", True),
        ("3.47", "3.52", False),  # 0.05 apart
        ("3.4", "3.47", True),  # no exact reading: the class decides
        ("3.4", "3.51", False),
        ("3.0", "3.0", True),
        ("NaN", "NaN", True),
        ("NaN", "3.47", False),
        (None, "3.47", False),
        ("3.47", None, False),
    ],
)
def test_dials_need_the_same_reading(stored, new, duplicate):
    """The same picture every time, so that only the reading decides."""
    view = picture(dial(3.5))
    assert seen_with("arrows", "analog_1", stored, dial(3.5)).contains("arrows", "analog_1", new, view) is duplicate


@pytest.mark.parametrize("stored, new, duplicate", [("5", "5", True), ("5", "NAN", False), (None, "5", True)])
def test_digits_without_a_reading_are_compared_by_the_picture(stored, new, duplicate):
    view = picture(digit())
    assert seen_with("digits", "digit_1", stored, digit()).contains("digits", "digit_1", new, view) is duplicate


def test_another_position_is_no_duplicate():
    seen = seen_with("digits", "digit_1", "5", digit())
    assert not seen.contains("digits", "digit_2", "5", picture(digit()))
    assert not seen.contains("arrows", "digit_1", "5", picture(digit()))


@pytest.mark.parametrize("moved", [0.05, 0.1, 0.3, 0.5, 0.9])
def test_rolling_digit_is_kept(moved):
    seen = seen_with("digits", "digit_1", "5", digit())
    assert not seen.contains("digits", "digit_1", "5", picture(digit(moved=moved, seed=1)))


@pytest.mark.parametrize("data", [b"", b"no image", digit()[:40]])
def test_broken_image(data):
    assert picture(data) is None
    seen = seen_with("digits", "digit_1", "5", data)
    assert not seen.contains("digits", "digit_1", "5", None)
    assert not seen.contains("digits", "digit_1", "5", picture(digit()))


# ----- Images on disk -----

TIME = "20260105120000123456"


def put(folder, name, data):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def stored(folder, **kwargs) -> StoredImages:
    images = StoredImages(folder, **kwargs)
    assert images.complete(10)
    return images


def test_stored_images_are_known(tmp_path):
    put(tmp_path, f"arrows/input/analog_1_{TIME}_label=3.47.jpg", dial(3.47))
    put(tmp_path, f"arrows/ground_truth/5.2/analog_2_{TIME}.jpg", dial(5.2))
    put(tmp_path, f"digits/ground_truth/7/digit_1_{TIME}.jpg", digit("7"))
    images = stored(tmp_path)
    assert images.contains("arrows", "analog_1", "3.48", picture(dial(3.48)))
    assert images.contains("arrows", "analog_2", "5.22", picture(dial(5.2))), "the folder says what it shows"
    assert images.contains("digits", "digit_1", "7", picture(digit("7")))
    waiting = stored(tmp_path, labelled=False)
    assert waiting.contains("arrows", "analog_1", "3.48", picture(dial(3.48)))
    assert not waiting.contains("digits", "digit_1", "7", picture(digit("7")))


def test_strange_files_do_not_hide_the_others(tmp_path):
    for folder in ("digits/input", "digits/ground_truth/5"):
        for name in ("a.jpg", f"digit_1_{TIME}_label=.jpg", f"digit_1_{TIME}_label=x y.jpg", ".hidden.jpg"):
            put(tmp_path, f"{folder}/{name}", b"")
        put(tmp_path, f"{folder}/.hashes.json", b"{")
        put(tmp_path, f"{folder}/digit_1_{TIME}_1.jpg", b"no image")
        (tmp_path / folder / f"digit_1_{TIME}_2.jpg").mkdir()
        (tmp_path / folder / f"digit_1_{TIME}_3.jpg").symlink_to(tmp_path / "gone")
    put(tmp_path, "digits/ground_truth/a file", b"")
    put(tmp_path, "arrows/ground_truth/NAN/analog_1_20260105120000.jpg", dial(1))
    put(tmp_path, f"digits/ground_truth/8/digit_1_{TIME}.jpg", digit("8"))
    images = stored(tmp_path)
    assert images.contains("digits", "digit_1", "8", picture(digit("8")))
    assert delete_waiting_duplicates(tmp_path, "digits")["removed"] == 0


@pytest.mark.parametrize("content", [None, "file"])
def test_no_training_folder(tmp_path, content):
    folder = tmp_path / "training"
    if content:
        folder.write_text(content)
    assert not stored(folder).contains("digits", "digit_1", "5", picture(digit()))


def test_unexpected_error_does_not_block(tmp_path, monkeypatch, caplog):
    put(tmp_path, f"digits/input/digit_1_{TIME}.jpg", digit())
    monkeypatch.setattr(image_filter, "parse_name", lambda name: 1 / 0)
    stored(tmp_path)
    assert "Not all training images" in caplog.text


def test_access_from_several_threads():
    seen, view, errors = SeenImages(), picture(digit()), []

    def work(n):
        try:
            for i in range(100):
                seen.add("digits", f"digit_{i % 3}", str(n), view)
                assert seen.contains("digits", f"digit_{i % 3}", str(n), view)
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors


def test_many_images_are_quick():
    seen, view = SeenImages(), picture(digit())
    other = [picture(digit(moved=m / 20)) for m in range(4, 16)]
    for i in range(20_000):
        seen.add("digits", f"digit_{i % 7}", "5", other[i % len(other)])
    start = time.perf_counter()
    for position in range(7):
        assert not seen.contains("digits", f"digit_{position}", "5", view)
    assert time.perf_counter() - start < 0.2


# ----- Deleting -----


def test_waiting_duplicates_are_deleted(tmp_path):
    folder = tmp_path / "arrows/input"
    first = put(folder, "analog_1_20260105120000000000_label=3.47.jpg", dial(3.47))
    copy = put(folder, "analog_1_20260105120100000000_label=3.48.jpg", dial(3.48, seed=1))
    put(folder, f"{copy.stem}_next.jpg", dial(5))
    kept = [
        put(folder, "analog_1_20260105120200000000_label=3.60.jpg", dial(3.6)),
        put(folder, "analog_2_20260105120000000000_label=3.47.jpg", dial(3.47)),
        put(folder, "upload.jpg", dial(3.47)),
        put(folder, "analog_1_20260105120300.jpg", dial(3.47)),
    ]
    broken = put(folder, "analog_1_20260105120400.jpg", b"")
    labelled = put(tmp_path, "arrows/ground_truth/7.0/analog_1_20260105110000.jpg", dial(7.03))
    again = put(folder, "analog_1_20260105120500000000_label=7.03.jpg", dial(7.03, seed=2))

    assert delete_waiting_duplicates(tmp_path, "arrows", labelled=False) == {"kept": 6, "removed": 1, "errors": 1}
    assert delete_waiting_duplicates(tmp_path, "arrows") == {"kept": 5, "removed": 1, "errors": 1}
    assert {p.name for p in folder.iterdir()} == {p.name for p in (first, *kept, broken)}
    assert labelled.exists() and not again.exists()


def test_pruning_keeps_different_images_and_the_median(tmp_path):
    big, small = tmp_path / "3.4", tmp_path / "7.0"
    for i in range(6):
        put(big, f"copy_{i}.jpg", dial(3.45, seed=i))
    different = [put(big, f"z_{i}.jpg", data) for i, data in enumerate((dial(8), dial(6), digit()))]
    put(big, "broken.jpg", b"")
    put(big, ".hashes.json", b"{")
    for i in range(3):
        put(small, f"copy_{i}.jpg", dial(7, seed=i))
    preview = compute_prune_preview(tmp_path)
    assert preview["median_class_size"] == 6 and preview["total_before"] == 13
    assert preview["classes"]["7.0"]["candidates"] == []
    assert preview["classes"]["3.4"]["candidates"] == ["copy_1.jpg", "copy_2.jpg", "copy_3.jpg", "copy_4.jpg"]
    assert not {p.name for p in different} & set(preview["classes"]["3.4"]["candidates"])
