"""What the Training page says about the architectures, and the facts behind it."""

import json
import logging
import re
from pathlib import Path

import pytest
import timm

from watermeter import architectures
from watermeter.architecture_facts import RESOLUTIONS, facts_of, main, usable_names

ALL = list(RESOLUTIONS)
TEMPLATE = Path(architectures.__file__).parent / "templates" / "training.html"


def entry(name, millions, resolutions=ALL, licence="apache-2.0"):
    return {"name": name, "parameters": int(millions * 1e6), "resolutions": resolutions, "licence": licence}


SOME = [
    entry("resnet50", 23.5),
    entry("resnet18", 11.2),
    entry("seresnet18", 11.3),
    entry("resnetv2_18", 11.17),
    entry("repvgg_a0", 7.8, licence="mit"),
    entry("repvgg_a2", 26.8, licence="mit"),
    entry("repvgg_b0", 14.6, licence="mit"),
    entry("tf_efficientnet_lite1", 4.1),
    entry("starnet_s1", 2.7),
    entry("starnet_s2", 3.4),
    entry("darknet53", 40.6),
    entry("emo2_2m", 2.2, licence="unknown"),
    entry("vit_tiny_patch16_224", 5.5, [224]),
    entry("odd_1", 9.96, [128, 160], None),
    entry("convnextv2_tiny", 27.9, licence="cc-by-nc-4.0"),
    entry("vit_tiny_dinov3", 5.4, licence="fair-noncommercial-research-license"),
    entry("naflexvit_base", 0.64, licence="nvidia-open-model-license"),
]


@pytest.fixture
def facts(tmp_path, monkeypatch):
    """Writes the file and forgets what was read before. Call it with the content."""
    path = tmp_path / "architectures.json"

    def forget():
        architectures._facts.cache_clear()
        architectures._all_entries.cache_clear()

    def write(content):
        path.write_text(content if isinstance(content, str) else json.dumps(content))
        forget()

    monkeypatch.setattr(architectures, "FACTS_FILE", path)
    write(SOME)
    yield write
    forget()


def found(query):
    return [match["name"] for match in architectures.search(query)]


def row(name):
    (match,) = [match for match in architectures.search(name) if match["name"] == name]
    return match


# ----- Rows -----


def test_suggestion(facts):
    assert row("repvgg_a0") == {
        "name": "repvgg_a0",
        "group": "Medium",
        "facts": "7.8M parameters. Takes about 85 % of the time of ResNet-18.",
        "text": "Plain convolutions only. The smallest RepVGG.",
    }


def test_known_family(facts):
    b0 = row("repvgg_b0")
    assert b0["group"] is None
    assert b0["facts"] == "15M parameters. Takes about 180 % of the time of ResNet-18."
    assert "A is the light series, B the larger one" in b0["text"]
    assert b0["text"].endswith("Number 2 of 3 repvgg models by size (7.8M to 27M).")


def test_unknown_family_and_no_measured_time(facts):
    assert row("starnet_s2")["facts"] == "3.4M parameters."
    assert row("starnet_s2")["text"] == "Number 2 of 2 starnet models by size (2.7M to 3.4M)."


def test_no_relatives_and_no_family_text(facts):
    assert row("darknet53")["text"] == ""


@pytest.mark.parametrize(
    "name, text",
    [
        ("vit_tiny_patch16_224", "Only at 224 px."),
        ("odd_1", "10M parameters. Only at 128 and 160 px. The licence of the weights is not stated."),
        ("emo2_2m", "Takes about 1170 % of the time of ResNet-18. The licence of the weights is not stated."),
        ("convnextv2_tiny", "Weights for non-commercial use only (cc-by-nc-4.0)."),
        ("vit_tiny_dinov3", "Weights for non-commercial use only (fair-noncommercial-research-license)."),
        ("naflexvit_base", "0.6M parameters. Weights under a licence of their own (nvidia-open-model-license)."),
    ],
)
def test_what_is_special(facts, name, text):
    assert row(name)["facts"].endswith(text)


def test_suggestions_are_complete():
    suggested = architectures.suggestions()
    assert [entry["group"] for entry in suggested] == ["Lightweight"] * 3 + ["Medium"] * 4 + ["Heavy"] * 2
    assert {entry["name"] for entry in suggested} - {"resnet18"} <= set(architectures.TIMES)
    assert all(entry["text"] for entry in suggested)


# ----- Search -----


def test_order_of_the_matches(facts):
    """Those that start with the query first, and each part from small to large."""
    assert found("resnet") == ["resnetv2_18", "resnet18", "resnet50", "seresnet18"]


@pytest.mark.parametrize("query", ["RepVGG A0", "repvgg-a0", "a0 REPVGG", "RepVGG_A0", "  repvgga0 "])
def test_spelling_does_not_matter(facts, query):
    assert found(query) == ["repvgg_a0"]


def test_display_names_are_found(facts):
    facts([entry("resnext50_32x4d", 23), entry("efficientnet_lite0", 3.4)])
    assert found("ResNeXt-50 32×4d") == ["resnext50_32x4d"]
    assert found("EfficientNet-Lite0") == ["efficientnet_lite0"]


def test_no_limit(facts):
    facts([entry(f"resnet{number}", number) for number in range(1, 301)])
    assert len(found("resnet")) == 300


@pytest.mark.parametrize("query", ["nothing", "--", "*", "re*50", "[a-z]"])
def test_no_match(facts, query):
    assert found(query) == []


# ----- Route -----


def test_route(facts, test_client):
    ask = lambda **params: test_client.get("/api/models/architectures", params=params)  # noqa: E731
    assert [entry["name"] for entry in ask().json()] == [name for _, name, _ in architectures.SUGGESTIONS]
    assert ask(q="").json() == ask(q="r").json() == ask(q=" r ").json() == []
    assert [entry["name"] for entry in ask(q="starnet").json()] == ["starnet_s1", "starnet_s2"]


@pytest.mark.parametrize("content", [None, "", "{", "[1]", '[{"name": "a"}]', "{}", "null", '{"a": 1}'])
def test_without_usable_facts(facts, test_client, caplog, content):
    if content is None:
        architectures.FACTS_FILE.unlink()
    else:
        facts(content)
    with caplog.at_level(logging.WARNING):
        suggested = test_client.get("/api/models/architectures")
        answer = test_client.get("/api/models/architectures", params={"q": "resnet"})
    assert len(suggested.json()) == 9 and all(entry["text"] for entry in suggested.json())
    assert suggested.json()[0]["facts"] == "Takes about 15 % of the time of ResNet-18."
    assert answer.status_code == 503 and "not available" in answer.json()["message"]
    assert len([r for r in caplog.records if "suggested architectures" in r.getMessage()]) == 1
    assert len(architectures.missing_suggestions()) == 9


# ----- Facts from timm -----


def test_resolutions_are_those_of_the_page():
    html = TEMPLATE.read_text()
    select = html[html.index('<select id="resolution"') :]
    assert [int(size) for size in re.findall(r'value="(\d+)"', select[: select.index("</select>")])] == ALL


def test_facts_of_an_architecture():
    assert facts_of("resnet18") == entry("resnet18", 11.177025)
    assert facts_of("vit_tiny_patch16_224")["resolutions"] == [224]
    assert facts_of("vit_base_patch16_384")["resolutions"] == []


def test_file_leaves_out_what_does_not_work(tmp_path, monkeypatch):
    names = ["resnet18", "vit_base_patch16_384", "repvgg_a0"]
    monkeypatch.setattr("watermeter.architecture_facts.usable_names", lambda: names)
    main(tmp_path / "new" / "facts.json")
    written = json.loads((tmp_path / "new" / "facts.json").read_text())
    assert [entry["name"] for entry in written] == ["resnet18", "repvgg_a0"]
    assert logging.root.manager.disable == logging.NOTSET  # only the script itself silences the log


def test_suggestions_can_be_used():
    usable = usable_names()
    assert {name for _, name, _ in architectures.SUGGESTIONS} <= set(usable)
    assert not any(name.startswith("test_") for name in usable)


@pytest.mark.skipif(
    tuple(map(int, re.findall(r"\d+", timm.__version__)[:3])) < (1, 0, 32), reason="this timm lacks some of them"
)
def test_measured_architectures_exist():
    assert set(architectures.TIMES) <= set(timm.list_models())


# From small to large, as the family sentences say
ORDERS = [
    ["resnet18", "resnet34", "resnet50", "resnet101", "resnet152"],
    ["resnext50_32x4d", "resnext101_32x4d"],
    ["repvgg_a0", "repvgg_a1", "repvgg_a2"],
    ["repvgg_b0", "repvgg_b1", "repvgg_b2", "repvgg_b3"],
    ["repvgg_b0", "repvgg_a2"],
    ["repvit_m1", "repvit_m2", "repvit_m3"],
    ["repvit_m0_9", "repvit_m1_0", "repvit_m1_1", "repvit_m1_5", "repvit_m2_3"],
    ["mobilenetv3_small_050", "mobilenetv3_small_075", "mobilenetv3_small_100", "mobilenetv3_large_100"],
    ["mobilenetv4_conv_small_050", "mobilenetv4_conv_small", "mobilenetv4_conv_medium", "mobilenetv4_conv_large"],
    [f"tf_efficientnet_b{number}" for number in range(9)],
    [f"tf_efficientnet_lite{number}" for number in range(5)],
    [f"tf_efficientnetv2_{size}" for size in ("b0", "b1", "b2", "b3", "s", "m", "l", "xl")],
    ["tf_efficientnetv2_b2", "efficientnetv2_rw_t", "efficientnetv2_rw_s", "efficientnetv2_rw_m"],
    [f"convnext_{size}" for size in ("zepto_rms", "atto", "femto", "pico", "nano", "tiny", "small", "base", "large")],
    [f"convnextv2_{size}" for size in ("atto", "femto", "pico", "nano", "tiny", "base", "large", "huge")],
    ["regnetx_002", "regnetx_004", "regnetx_006", "regnetx_008", "regnetx_016", "regnetx_032", "regnetx_064"],
    ["regnety_002", "regnety_004", "regnety_006", "regnety_008", "regnety_016", "regnety_032", "regnety_064"],
    [f"hgnetv2_b{number}" for number in range(7)],
    [f"vit_{size}" for size in ("tiny_patch16_224", "small_patch16_224", "base_patch16_224", "large_patch16_224")],
]


@pytest.mark.parametrize("names", ORDERS, ids=lambda names: names[0])
def test_order_that_the_family_sentences_state(names):
    import torch

    device = "cpu" if names[0].startswith("regnet") else "meta"  # RegNet needs a newer PyTorch for "meta"
    with torch.device(device):
        sizes = [sum(p.numel() for p in timm.create_model(name, num_classes=1).parameters()) for name in names]
    assert sizes == sorted(sizes) and len(set(sizes)) == len(sizes), dict(zip(names, sizes))


def test_every_family_sentence_is_used():
    sentences = {name: architectures.family_sentence(name) for name in usable_names()}
    for start, sentence in architectures.FAMILIES.items():
        assert sum(sentences[name] == sentence and start in name for name in sentences) >= 2, start
    assert sentences["resnetv2_50"] is None and sentences["resnetrs50"] is None
    assert "Lite0" in sentences["tf_efficientnet_lite1"] and "B8" in sentences["tf_efficientnet_b1"]
