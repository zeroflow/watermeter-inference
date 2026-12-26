"""The architectures that the Training page offers, and what it says about them.

By hand are only the suggestions, the measured times and a sentence for common families. Everything else comes from
the file that architecture_facts.py writes when the image is built.
"""

import json
import logging
import re
import sys
from functools import lru_cache
from pathlib import Path

from .architecture_facts import RESOLUTIONS

logger = logging.getLogger(__name__)

FACTS_FILE = Path("/opt/watermeter/architectures.json")
UNAVAILABLE = "The search is not available: the list of architectures is missing. It is created with the Docker image."

# (group, name, sentence), in the order of the page
SUGGESTIONS = (
    ("Lightweight", "mobilenetv4_conv_small", "Made for phones. The fastest of the suggestions."),
    (
        "Lightweight",
        "hgnetv2_b0",
        "The smallest of its series, made for fast reading on ordinary processors and graphics cards.",
    ),
    ("Lightweight", "efficientnet_lite0", "EfficientNet without the parts that are slow on small devices."),
    ("Medium", "mobilenetv4_conv_medium", "The larger sister of MobileNetV4 Conv Small."),
    ("Medium", "repvit_m1", "A convolutional network built like a vision transformer, made for phones."),
    ("Medium", "repvgg_a0", "Plain convolutions only. The smallest RepVGG."),
    ("Medium", "resnet18", "The classic, and the measure for the others. A good first choice."),
    ("Heavy", "efficientnetv2_rw_t", "Similar in size to ResNet-18, but with many more layers."),
    ("Heavy", "convnext_nano", "A modern convolutional network with large filters. The slowest of the suggestions."),
)

# Time per image in percent of resnet18, rounded to 5. OpenVINO, 4 threads, 224 px, all measured in turns with
# resnet18 in the same run. Never estimate one from the size: emo2_2m has 2.2M parameters.
TIMES = {
    "mobilenetv3_small_100": 5,
    "mobilenetv4_conv_small": 15,
    "cpubone_t0": 20,
    "lcnetv2_small": 20,
    "efficientnet_lite0": 25,
    "fasternet_t0": 25,
    "hgnetv2_b0": 25,
    "tinynext_s": 25,
    "cpubone_s0": 30,
    "cspnext_tiny": 30,
    "starnet_s1": 30,
    "hgnetv2_b1": 35,
    "cpubone_b0_bfrobust": 40,
    "lcnetv2_base": 45,
    "cspnext_s": 55,
    "fasternet_t1": 55,
    "mobilenetv4_conv_medium": 55,
    "mobileone_s1": 55,
    "repvit_m1": 60,
    "lowformer_b0": 65,
    "mobileone_s0": 70,
    "repvgg_a0": 85,
    "efficientnetv2_rw_t": 135,
    "repvgg_a1": 140,
    "convnext_nano": 165,
    "repvgg_b0": 180,
    "emo2_2m": 1170,
}

_PHONES = "Made for phones. Small, medium and large are the sizes. A number such as 050 is the width in percent."
_CONVNEXT = "From small to large: zepto, atto, femto, pico, nano, tiny, small, base, large, huge."
_REGNET = "The number is the computing effort: 002 is the smallest, a higher number is larger. "

# Start of the name: what the letters and numbers after it mean
FAMILIES = {
    "resnet": "The classic residual network. The number counts the layers. Letters after it are variants.",
    "resnext": (
        "ResNet with grouped convolutions. The first number counts the layers, 32x4d means 32 groups of width 4."
    ),
    "repvgg": (
        "Plain convolutions. A is the light series, B the larger one. Within a series a higher number is larger, "
        "so A2 is larger than B0."
    ),
    "repvit": (
        "Convolutions arranged like a vision transformer. Two series: M1 to M3, and M0.9 to M2.3. In each a higher "
        "number is larger."
    ),
    "mobilenetv3": _PHONES,
    "mobilenetv4": _PHONES,
    "efficientnet": "The main series is B0 to B8: B0 is the smallest, a higher number is larger.",
    "efficientnet_lite": "EfficientNet for small devices. Lite0 is the smallest, a higher number is larger.",
    "efficientnetv2": "B0 to B3 are the small series, then T, S, M, L and XL.",
    "convnext": _CONVNEXT,
    "convnextv2": _CONVNEXT,
    "regnetx": _REGNET + "RegNetY adds an attention part to it.",
    "regnety": _REGNET + "It is RegNetX with an attention part.",
    "hgnetv2": "B0 is the smallest, a higher number is larger.",
    "densenet": "Each layer sees all layers before it. The number counts the layers.",
    "vit": "Vision transformer. Tiny, small, base, large, huge are the sizes, patch16 the edge of an image tile.",
}

COMMON_LICENCES = ("apache-2.0", "mit", "bsd-3-clause")
_FIRST_WORD_IS_NO_FAMILY = ("tiny", "wide", "nf", "eca", "ese", "gc")


def _plain(text: str) -> str:
    """For comparing: lower case, without hyphens and underscores."""
    return text.lower().replace("×", "x").replace("-", "").replace("_", "")


def family_sentence(name: str) -> str | None:
    name = name.removeprefix("tf_")
    for start in sorted(FAMILIES, key=len, reverse=True):
        if re.match(rf"{start}(?=[_\d]|$)", name):
            return FAMILIES[start]
    return None


def _family(name: str) -> str:
    """The first part of the name without its numbers: starnet_s1 is a starnet. A version stays: resnetv2."""
    first, *rest = re.sub(r"^(tf|dm|legacy)_", "", name).split("_")
    start = ""
    if first in _FIRST_WORD_IS_NO_FAMILY and rest:
        start, first = first + "_", rest[0]
    if re.fullmatch(r"[a-z]+v\d+", first):
        return start + first
    return start + re.match(r"[a-z]*(\d[a-z]{2,})*", first)[0]


def _size(parameters: int) -> str:
    millions = parameters / 1e6
    return f"{millions:.1f}M" if millions < 9.95 else f"{millions:.0f}M"


def _licence(licence: str | None) -> str | None:
    if licence in COMMON_LICENCES:
        return None
    if licence in (None, "", "unknown"):
        return "The licence of the weights is not stated."
    if re.search(r"-nc\b|non-?commercial", licence):
        return f"Weights for non-commercial use only ({licence})."
    return f"Weights under a licence of their own ({licence})."


def _facts_line(name: str, facts: dict | None) -> str:
    parts = [f"{_size(facts['parameters'])} parameters."] if facts else []
    if name == "resnet18":
        parts.append("Its time counts as 100 %.")
    elif name in TIMES:
        parts.append(f"Takes about {TIMES[name]} % of the time of ResNet-18.")
    if facts and len(facts["resolutions"]) < len(RESOLUTIONS):
        parts.append(f"Only at {' and '.join(str(size) for size in facts['resolutions'])} px.")
    if facts and (licence := _licence(facts["licence"])):
        parts.append(licence)
    return " ".join(parts)


def _place(name: str, relatives: list[dict]) -> str | None:
    """relatives: the facts of the whole family, from small to large."""
    if len(relatives) < 2:
        return None
    place = [facts["name"] for facts in relatives].index(name) + 1
    smallest, largest = (_size(relatives[i]["parameters"]) for i in (0, -1))
    return f"Number {place} of {len(relatives)} {_family(name)} models by size ({smallest} to {largest})."


@lru_cache(maxsize=1)
def _facts() -> dict[str, dict] | None:
    """What is known about each architecture by name, from small to large. None if the file cannot be used."""
    try:
        entries = json.loads(FACTS_FILE.read_text())
        entries.sort(key=lambda entry: (entry["parameters"], entry["name"]))
        return {
            entry["name"]: {**entry, "resolutions": list(entry["resolutions"]), "licence": entry["licence"]}
            for entry in entries
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        logger.warning("The Training page can only offer the suggested architectures: %s", error)
        return None


def suggestions() -> list[dict]:
    known = _facts() or {}
    return [
        {"name": name, "group": group, "facts": _facts_line(name, known.get(name)), "text": sentence}
        for group, name, sentence in SUGGESTIONS
    ]


@lru_cache(maxsize=1)
def _all_entries() -> list[dict] | None:
    known = _facts()
    if known is None:
        return None
    families: dict[str, list[dict]] = {}
    for name, facts in known.items():
        families.setdefault(_family(name), []).append(facts)
    suggested = {entry["name"]: entry for entry in suggestions()}
    entries = []
    for name, facts in known.items():
        texts = (family_sentence(name), _place(name, families[_family(name)]))
        entries.append(
            suggested.get(name)
            or {
                "name": name,
                "group": None,
                "facts": _facts_line(name, facts),
                "text": " ".join(text for text in texts if text),
            }
        )
    return entries


def search(query: str) -> list[dict] | None:
    """All matches: names that start with the query first, each part from small to large. None without the facts."""
    entries = _all_entries()
    if entries is None:
        return None
    words = [word for word in map(_plain, query.split()) if word]
    if not words:
        return []
    matches = [entry for entry in entries if all(word in _plain(entry["name"]) for word in words)]
    return sorted(matches, key=lambda entry: not _plain(entry["name"]).startswith("".join(words)))


def missing_suggestions() -> list[str]:
    known = _facts() or {}
    return [name for _, name, _ in SUGGESTIONS if name not in known]


if __name__ == "__main__":  # the build of the image stops here if timm no longer has a suggestion
    if missing := missing_suggestions():
        sys.exit(f"Suggested architectures that cannot be used with this version of timm: {', '.join(missing)}")
