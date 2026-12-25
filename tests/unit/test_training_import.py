"""Import of a ZIP file with training images: limits, checks, sorting, and what stays behind."""

import asyncio
import errno
import io
import re
import threading
import time
import zipfile
from pathlib import Path

import pytest
from PIL import Image

import watermeter.routes.training as training
from watermeter import training_import
from watermeter.body_limit import UPLOAD_PATH
from watermeter.job_guard import ZIP_IMPORT, get_job_guard

MB = 1024 * 1024


def picture(file_format="JPEG", size=(20, 32)):
    data = io.BytesIO()
    Image.new("RGB", size, (90, 120, 150)).save(data, file_format)
    return data.getvalue()


JPEG = picture()


def packed(entries, method=zipfile.ZIP_DEFLATED):
    """A ZIP file from (name, content) pairs."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", method) as archive:
        for name, content in entries.items() if isinstance(entries, dict) else entries:
            archive.writestr(name, content)
    return data.getvalue()


@pytest.fixture
def root(monkeypatch, tmp_path):
    """Stands for /training. Unpacking happens in ``tmp_path/unpack``."""
    monkeypatch.setattr(training, "Path", lambda p: Path(str(p).replace("/training", str(tmp_path / "training"), 1)))
    (tmp_path / "unpack").mkdir()
    monkeypatch.setattr(training_import.tempfile, "tempdir", str(tmp_path / "unpack"))
    return tmp_path / "training"


@pytest.fixture
def upload(test_client, root):
    def send(content, data_type="digits"):
        return test_client.post(UPLOAD_PATH, data={"type": data_type}, files={"file": ("t.zip", content)})

    return send


def stored(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def assert_nothing_left(root):
    assert not root.exists() or not [p for p in root.rglob("*") if p.is_file()]
    assert list((root.parent / "unpack").iterdir()) == []


# --- what is imported ---


def test_folder_per_class(upload, root):
    entries = {"set/0/a.jpg": JPEG, "set/1/a.png": picture("PNG"), "set/NaN/b.bmp": picture("BMP"), "set/x/c.jpg": JPEG}
    answer = upload(packed(entries)).json()
    assert (answer["format"], answer["images"], answer["classes"], answer["skipped"]) == ("subdirectory", 3, 3, 0)
    assert stored(root) == [f"digits/ground_truth/{name}" for name in ("0/a.jpg", "1/a.png", "NAN/b.bmp")]
    assert (root / "digits/ground_truth/0/a.jpg").read_bytes() == JPEG
    assert list((root.parent / "unpack").iterdir()) == []


def test_class_in_the_file_name(upload, root):
    answer = upload(packed({"5.7_a.jpg": JPEG, "deep/er/0.0_b.JPG": JPEG}), "arrows").json()
    assert (answer["format"], answer["images"]) == ("prefix", 2)
    assert stored(root) == ["arrows/ground_truth/0.0/0.0_b.JPG", "arrows/ground_truth/5.7/5.7_a.jpg"]


def test_existing_images_are_kept(upload, root):
    for _ in range(3):
        assert upload(packed({"3_a.jpg": JPEG})).status_code == 200
    names = ("3_a.jpg", "3_a_imported.jpg", "3_a_imported_2.jpg")
    assert stored(root) == [f"digits/ground_truth/3/{name}" for name in names]


def test_large_dataset_fits(upload, root):
    """Three times the size of a large real one."""
    answer = upload(packed({f"{i % 10}/{i}.jpg": JPEG for i in range(18_000)}, zipfile.ZIP_STORED)).json()
    assert answer["images"] == 18_000


@pytest.mark.parametrize(
    "content",
    [
        b"no image",
        b"",
        JPEG[: len(JPEG) // 2],
        picture("GIF"),
        picture("TIFF"),
        b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X",  # what macOS adds as ._3_a.jpg
    ],
    ids=["text", "empty", "incomplete", "gif", "tiff", "mac metadata"],
)
def test_other_files_are_skipped_and_counted(upload, root, content):
    answer = upload(packed({"3_a.jpg": JPEG, "3_b.jpg": content, "README.md": "text", "folder/": ""})).json()
    assert (answer["images"], answer["skipped"]) == (1, 2)
    assert "Skipped 2 files that are not a readable JPEG, PNG or BMP image" in answer["message"]
    assert stored(root) == ["digits/ground_truth/3/3_a.jpg"]


def test_picture_with_very_many_pixels_is_skipped(upload, root, monkeypatch):
    monkeypatch.setattr(training_import, "MAX_PIXELS", 100 * 100)
    answer = upload(packed({"3_a.png": picture("PNG", (100, 100)), "3_b.png": picture("PNG", (101, 100))})).json()
    assert (answer["images"], answer["skipped"]) == (1, 1)


def test_names_cannot_leave_the_folder(upload, root):
    upload(packed({"../../3_a.jpg": JPEG, "/etc/3_b.jpg": JPEG}))
    assert stored(root) == ["digits/ground_truth/3/3_a.jpg", "digits/ground_truth/3/3_b.jpg"]


# --- what is refused ---


def refused(response, status, text):
    assert response.status_code == status, response.text
    assert text in response.json()["detail"]


def test_unpacked_size_is_limited(upload, root, monkeypatch):
    """Zeros pack to a thousandth, so the ZIP itself is small."""
    monkeypatch.setattr(training_import, "MAX_UNPACKED_BYTES", 20 * MB)
    content = packed({f"3_{i}.jpg": JPEG + bytes(8 * MB) for i in range(3)})
    assert len(content) < MB
    refused(upload(content), 413, "max 20 MB")
    assert_nothing_left(root)


def test_size_in_the_directory_is_not_trusted(upload, root, monkeypatch):
    """The entry claims to be 10 bytes long."""
    monkeypatch.setattr(training_import, "MAX_UNPACKED_BYTES", 20 * MB)
    real = zipfile.ZipFile.infolist
    size = 30 * MB
    content = packed({"3_a.jpg": bytes(size)}).replace(size.to_bytes(4, "little"), (10).to_bytes(4, "little"))
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert [entry.file_size for entry in real(archive)] == [10]
    assert upload(content).status_code in (400, 413)
    assert_nothing_left(root)


def test_number_of_files_is_limited(upload, root, monkeypatch):
    """Also of files that are not images: each one costs memory. Checked before the directory is read."""
    monkeypatch.setattr(training_import, "MAX_FILES", 50)
    assert upload(packed({f"3_{i}.jpg": JPEG for i in range(50)})).status_code == 200
    content = packed({"3_a.jpg": JPEG, **{f"{i}.txt": "" for i in range(50)}})
    monkeypatch.setattr(zipfile, "ZipFile", None)
    refused(upload(content), 413, "more than 50 files")


def test_files_are_counted_across_read_steps(monkeypatch):
    monkeypatch.setattr(training_import, "_CHUNK", 7)
    monkeypatch.setattr(training_import, "MAX_FILES", 9)
    with pytest.raises(training_import.ImportRefused, match="more than 9 files"):
        training_import._check_file(io.BytesIO(packed({f"{i}.txt": "" for i in range(10)})))
    monkeypatch.setattr(training_import, "MAX_FILES", 10)
    training_import._check_file(io.BytesIO(packed({f"{i}.txt": "" for i in range(10)})))


@pytest.mark.parametrize(
    "content, text",
    [
        (b"", "empty"),
        (b"no zip", "Invalid ZIP file"),
        (packed({"a.txt": "text"}), "No image files found in ZIP (Skipped 1 file that is"),
        (packed({}), "No image files found in ZIP"),
        (packed({"a.jpg": JPEG}), "Could not detect data format"),
        (packed({"3_a.jpg": JPEG}, zipfile.ZIP_BZIP2), "Deflate"),
        (packed({"3_a.jpg": JPEG}, zipfile.ZIP_LZMA), "Deflate"),
        (packed({"3_a.jpg": JPEG}, zipfile.ZIP_STORED).replace(JPEG[20:40], bytes(20)), "Corrupt ZIP file"),
    ],
    ids=["empty", "no zip", "no image", "no entry", "no class", "bzip2", "lzma", "wrong checksum"],
)
def test_unusable_file(upload, root, content, text):
    refused(upload(content), 400, text)
    assert_nothing_left(root)


def test_password(upload, root):
    """Bit 0 of the flags marks an encrypted entry, in the entry and in the directory."""
    content = bytearray(packed({"3_a.jpg": JPEG}))
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        content[content.index(signature) + offset] |= 1
    refused(upload(bytes(content)), 400, "password")
    assert_nothing_left(root)


def test_full_disk_undoes_the_import(upload, root, monkeypatch):
    """The images that were there before stay."""
    assert upload(packed({"3_a.jpg": JPEG})).status_code == 200
    real, calls = training_import.shutil.copyfileobj, []

    def copy(source, target):
        calls.append(target)
        if len(calls) == 3:
            raise OSError(errno.ENOSPC, "No space left on device")
        real(source, target)

    monkeypatch.setattr(training_import.shutil, "copyfileobj", copy)
    refused(upload(packed({"3_a.jpg": JPEG, "3_b.jpg": JPEG, "4_a.jpg": JPEG})), 500, "No space left on device")
    assert stored(root) == ["digits/ground_truth/3/3_a.jpg"]
    assert not (root / "digits/ground_truth/4").exists()


# --- while it runs ---


def test_other_requests_are_answered_during_an_import(root, monkeypatch):
    from starlette.datastructures import UploadFile

    real = training_import._is_image
    monkeypatch.setattr(training_import, "_is_image", lambda path: (time.sleep(0.6), real(path))[1])

    async def run():
        file = UploadFile(io.BytesIO(packed({"3_a.jpg": JPEG})), filename="t.zip")
        task = asyncio.create_task(training.upload_training_data(file, "digits"))
        longest, last = 0.0, time.monotonic()
        while not task.done():
            await asyncio.sleep(0.01)
            longest, last = max(longest, time.monotonic() - last), time.monotonic()
        return await task, longest

    answer, longest = asyncio.run(run())
    assert answer["images"] == 1
    assert longest < 0.4


def test_second_import_is_refused_until_the_first_ends(upload, root):
    with get_job_guard().run(ZIP_IMPORT, "running"):
        refused(upload(packed({"3_a.jpg": JPEG})), 409, "Another ZIP file is being imported")
    assert upload(packed({"3_a.jpg": JPEG})).status_code == 200
    assert upload(packed({"3_a.jpg": JPEG})).status_code == 200, "no pause between two imports"


def test_name_taken_in_the_same_moment(root, tmp_path):
    """Labelling can move images into the same folder during an import."""
    threads = [
        threading.Thread(
            target=training_import.import_zip,
            args=(io.BytesIO(packed({f"3_{i}.jpg": JPEG for i in range(30)})), "digits", tmp_path / "gt"),
        )
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(stored(tmp_path / "gt")) == 120


def test_documented_limits():
    """README and API description name the limits of the code."""
    files, size = training_import.MAX_FILES, f"{training_import.MAX_UNPACKED_BYTES // MB} MB"
    readme = (Path(__file__).parents[2] / "README.md").read_text(encoding="utf-8")
    row = next(line for line in readme.splitlines() if line.startswith("| Training data ZIP"))
    assert f"{files:,} files" in row and size in row
    route = next(r for r in training.router.routes if r.path == UPLOAD_PATH)
    assert re.search(rf"{size} unpacked, {files} files", route.description)
