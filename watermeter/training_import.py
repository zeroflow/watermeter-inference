"""Import of a ZIP file with labelled images into the ground truth folders.

The file is not trusted: the limits count what is really unpacked, not the sizes that the ZIP names, and only files
that decode as an image are stored. An import that fails leaves nothing behind.
"""

import logging
import re
import shutil
import tempfile
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from PIL import Image

from .body_limit import MAX_ZIP_BYTES

logger = logging.getLogger(__name__)

# Far above a real dataset: 6000 crops of a meter have about 20 MB
MAX_UNPACKED_BYTES = 1024**3
MAX_FILES = 100_000
MAX_PIXELS = 50_000_000  # of one image; decoded it needs 3 bytes per pixel

DIGIT_CLASSES = {str(i) for i in range(10)} | {"NAN", "NaN", "nan"}
ARROW_CLASSES = {f"{i}.{j}" for i in range(10) for j in range(10)}
DIGIT_PREFIX_RE = re.compile(r"^(NaN|[0-9])_")
ARROW_PREFIX_RE = re.compile(r"^([0-9]\.[0-9])_")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp"}
IMAGE_FORMATS = ("JPEG", "PNG", "BMP")

_CHUNK = 1024**2
_ENTRY_SIGNATURE = b"PK\x01\x02"  # in front of every entry of the ZIP directory


class ImportRefused(Exception):
    """Nothing was imported. The message is meant for the user."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class ImportResult:
    format: str  # "subdirectory" or "prefix"
    images: int
    classes: int
    skipped: int  # files that are not images

    @property
    def message(self) -> str:
        text = f"Imported {self.images} images into {self.classes} classes ({self.format} format)"
        return f"{text}. {_skipped_text(self.skipped)}" if self.skipped else text


def _skipped_text(count: int) -> str:
    files = "1 file that is" if count == 1 else f"{count} files that are"
    return f"Skipped {files} not a readable JPEG, PNG or BMP image"


def import_zip(source: BinaryIO, data_type: str, ground_truth_dir: Path) -> ImportResult:
    """Check, unpack and sort a ZIP file. Blocks for as long as that takes, so call it in a worker thread.

    Args:
        source: The seekable ZIP file.
        data_type: "digits" or "arrows".
        ground_truth_dir: Gets one folder per class.

    Raises:
        ImportRefused: the file cannot be imported.
    """
    _check_file(source)
    with tempfile.TemporaryDirectory() as tmp_dir:
        try:
            images, skipped = _unpack(source, Path(tmp_dir))
        except OSError as e:
            logger.error(f"ZIP import failed while unpacking: {e}")
            raise ImportRefused(f"The ZIP file could not be unpacked ({e.strerror}). Nothing was imported", 500) from None
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, ValueError):
            raise ImportRefused("Corrupt ZIP file") from None
        if not images:
            hint = f" ({_skipped_text(skipped)})" if skipped else ""
            raise ImportRefused(f"No image files found in ZIP{hint}")
        format_type, by_class = detect_classes(list(images), data_type)
        _store({name: [(path, images[path]) for path in paths] for name, paths in by_class.items()}, ground_truth_dir)
    count = sum(len(paths) for paths in by_class.values())
    return ImportResult(format_type, count, len(by_class), skipped)


def _check_file(source: BinaryIO) -> None:
    """Refuse by packed size and number of entries, before zipfile builds an object in memory for each of them."""
    size = source.seek(0, 2)
    if not size:
        raise ImportRefused("Uploaded file is empty")
    if size > MAX_ZIP_BYTES:
        raise ImportRefused(f"ZIP file too large (max {MAX_ZIP_BYTES // 1024**2} MB)", 413)
    source.seek(0)
    entries, tail = 0, b""
    while chunk := source.read(_CHUNK):
        chunk = tail + chunk
        entries += chunk.count(_ENTRY_SIGNATURE)
        tail = chunk[-(len(_ENTRY_SIGNATURE) - 1) :]
    if entries > MAX_FILES:
        raise ImportRefused(f"The ZIP file contains more than {MAX_FILES} files. Split it into several ZIP files", 413)
    if not zipfile.is_zipfile(source):
        raise ImportRefused("Invalid ZIP file")


def _unpack(source: BinaryIO, folder: Path) -> tuple[dict[PurePosixPath, Path], int]:
    """Unpack the images into ``folder`` under neutral names.

    Returns:
        The unpacked file for each path in the ZIP, and the number of files that are not images.
    """
    images: dict[PurePosixPath, Path] = {}
    skipped = unpacked = 0
    with zipfile.ZipFile(source) as archive:
        for number, entry in enumerate(archive.infolist()):
            if entry.is_dir():
                continue
            path = PurePosixPath(entry.filename)
            if path.suffix.lower() not in IMAGE_EXTENSIONS:
                skipped += 1
                continue
            if entry.flag_bits & 0x1:
                raise ImportRefused("The ZIP file is protected with a password. Create it without one")
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                # Python unpacks the others in steps of unlimited size
                raise ImportRefused("The ZIP file uses an unusual compression. Create it with the method Deflate")
            target = folder / str(number)
            with archive.open(entry) as packed, open(target, "wb") as file:
                while chunk := packed.read(_CHUNK):
                    unpacked += len(chunk)
                    if unpacked > MAX_UNPACKED_BYTES:
                        limit = MAX_UNPACKED_BYTES // 1024**2
                        raise ImportRefused(
                            f"The images in the ZIP file are too large unpacked (max {limit} MB). "
                            "Split it into several ZIP files",
                            413,
                        )
                    file.write(chunk)
            if _is_image(target):
                images[path] = target
            else:
                skipped += 1
                target.unlink()
    return images, skipped


def _is_image(path: Path) -> bool:
    """Whether the file decodes completely. A training would stop at one that does not."""
    try:
        with Image.open(path, formats=IMAGE_FORMATS) as image:
            if image.width * image.height > MAX_PIXELS:
                return False
            image.load()
    except Exception:  # the decoders raise many types for damaged data
        return False
    return True


def detect_classes(images: list[PurePosixPath], data_type: str) -> tuple[str, dict[str, list[PurePosixPath]]]:
    """Group images by class: by folder name (standard), otherwise by file name prefix (jomjol community format).

    Returns:
        The name of the format and the images per class.

    Raises:
        ImportRefused: neither format is detected.
    """
    valid_classes = DIGIT_CLASSES if data_type == "digits" else ARROW_CLASSES
    result: dict[str, list[PurePosixPath]] = {}
    if len({image.parent.name for image in images} & valid_classes) >= 3:
        for image in images:
            if image.parent.name in valid_classes:
                result.setdefault(_class_name(image.parent.name), []).append(image)
        return "subdirectory", result

    prefix_re = DIGIT_PREFIX_RE if data_type == "digits" else ARROW_PREFIX_RE
    for image in images:
        match = prefix_re.match(image.name)
        if match:
            result.setdefault(_class_name(match.group(1)), []).append(image)
    if result:
        return "prefix", result

    raise ImportRefused(
        "Could not detect data format in ZIP. Expected either: "
        "subdirectories per class (0/, 1/, ..., NAN/) or "
        "filename prefixes (3_img.jpg, NaN_img.jpg, 5.7_img.jpg)."
    )


def _class_name(name: str) -> str:
    return "NAN" if name.lower() == "nan" else name


def _store(by_class: dict[str, list[tuple[PurePosixPath, Path]]], ground_truth_dir: Path) -> None:
    """Copy the images into their class folders. Existing files are never overwritten; after an error none is added."""
    created: list[Path] = []
    new_folders: list[Path] = []
    try:
        for class_name, images in by_class.items():
            class_dir = ground_truth_dir / class_name
            if not class_dir.exists():
                class_dir.mkdir(parents=True, exist_ok=True)
                new_folders.append(class_dir)
            for path, unpacked in images:
                with _open_new(class_dir, path) as file:
                    created.append(Path(file.name))
                    with open(unpacked, "rb") as image:
                        shutil.copyfileobj(image, file)
    except OSError as e:
        for path in created:
            path.unlink(missing_ok=True)
        for folder in new_folders:
            try:
                folder.rmdir()
            except OSError:  # somebody else put a file there
                pass
        logger.error(f"ZIP import undone after {len(created)} files: {e}")
        raise ImportRefused(f"The images could not be stored ({e.strerror}). Nothing was imported", 500) from None


def _open_new(folder: Path, path: PurePosixPath) -> BinaryIO:
    """Create a file named like ``path``, or with the suffix _imported, _imported_2 and so on if the name is taken."""
    name, counter = path.name, 1
    while True:
        try:
            return open(folder / name, "xb")
        except FileExistsError:
            name = f"{path.stem}_imported{'' if counter == 1 else f'_{counter}'}{path.suffix}"
            counter += 1
