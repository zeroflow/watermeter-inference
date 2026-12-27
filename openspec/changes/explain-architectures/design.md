# Design

## Context

- `CURATED_MODELS` in `training.js` holds the suggestions. The route returns the first 50 names from `timm.list_models`, with and without pretrained weights.
- timm knows the licence, but not the number of parameters, and its size information is not reliable for our purpose (see the proposal).
- Finding out both takes 40 to 800 ms per architecture. For all of them it is 2 to 4 minutes on 4 cores.

## Goals / Non-Goals

**Goals:** a useful row for every architecture; as little text by hand as possible; no work at runtime.

**Non-Goals:** advice on which architecture reads best.

## Decisions

### D1: The facts are collected when the image is built

`architecture_facts.py` goes through all architectures with weights and writes one JSON file into the image: name, parameters, resolutions that work, licence. It loads no weights and needs no network. In the `Dockerfile` it is copied and run directly after the Python packages, so the layer is built again only if they or the script change. The file always fits the installed timm. The build fails if a suggestion is missing in it.

The script uses at most 4 processes (about 310 MB each).

Not chosen:

- *Counting the visible rows at runtime with a cache.* 50 rows take about 3 seconds on a fast machine, more on a small one, and compete with the reading for the CPU. Rows would fill in late. It also cannot leave out what does not work before trying it.
- *A JSON file in the repository.* It would have to be created again by hand for each version of timm, which is not pinned.

### D2: One source for the texts, the server

`architectures.py` holds the suggestions with group and sentence, the measured times and the family sentences, reads the facts once, and builds the finished texts. The page only shows them. The display names stay in `training.js`, because the model list needs them too. Its table of labels keeps the former suggestions and gets the new ones.

`GET /api/models/architectures`:

| Query | Answer |
|---|---|
| no `q` | the suggestions, in order |
| one character | empty list |
| `q` | all matches |

Each entry has `name`, `group` (or `null`), `facts` ("7.8M parameters. Takes about 85 % of the time of ResNet-18.") and `text`. If the facts file is missing, a search answers 503 with a message, and the log has a warning.

The page loads the suggestions once. If that fails, the list says so, the group buttons are disabled, and the default can still be trained.

### D3: What a row says

1. Name, and the timm name in muted text.
2. Size. Then the time, if measured. Then "Only at 224 px.", if not all resolutions work. Then the licence, if unusual.
3. Suggestion: its own sentence. Others: the family sentence, if there is one, and the place: "Number 3 of 11 repvgg models by size (7.8M to 131M)."

**Size:** parameters without the layer for the ImageNet classes. That is what is trained here, and it matches the number in the log of a training almost exactly. It is smaller than published numbers (`repvgg_a0`: 7.8M, not 9.1M). A note below the field says it.

**Time:** share of the time of ResNet-18 at 224 px, OpenVINO, 4 threads, rounded to 5 %. A percentage works for faster and slower ones alike. At 128 px the shares differ by up to 10 points. The same note says that other CPUs differ. The table has only values from runs in which all candidates and ResNet-18 were measured in turns:

| Suggestion | Time | Sentence |
|---|---|---|
| `hgnetv2_b0` | 25 % | Smallest of its series, made for fast reading on ordinary processors and graphics cards. |
| `efficientnet_lite0` | 25 % | EfficientNet without the parts that are slow on small devices. |
| `repvit_m1` | 60 % | A convolutional network built like a vision transformer, made for phones. |
| `repvgg_a0` | 85 % | Plain convolutions only. The smallest RepVGG. |
| `resnet18` | 100 % | The classic, and the measure for the others. A good first choice. |
| `efficientnetv2_rw_t` | 135 % | Similar in size to ResNet-18, but with many more layers. |
| `convnext_nano` | 165 % | A modern convolutional network with large filters. The slowest of the suggestions. |

`mobilenetv4_conv_small` and `mobilenetv4_conv_medium` were suggestions at first. In a comparison of dial models with our training settings Small read dials far worse than the others, and Medium learned nothing. The cause is not known (BL-151). They stay in the search.

Others that were measured in these runs get their time too, among them `emo2_2m` (about 1170 % with 2.2M parameters), which shows why the size says nothing about the time.

### D4: Family sentences

Matched by the start of the name (without `tf_`), up to a digit, an underscore or the end, longest first. So `resnet` does not match `resnetv2_50`.

| Start | Sentence |
|---|---|
| `resnet` | The classic residual network. The number counts the layers. Letters after it are variants. |
| `resnext` | ResNet with grouped convolutions. The first number counts the layers, 32x4d means 32 groups of width 4. |
| `repvgg` | Plain convolutions. A is the light series, B the larger one. Within a series a higher number is larger, so A2 is larger than B0. |
| `repvit` | Convolutions arranged like a vision transformer. Two series: M1 to M3, and M0.9 to M2.3. In each a higher number is larger. |
| `mobilenetv3`, `mobilenetv4` | Made for phones. Small, medium and large are the sizes. A number such as 050 is the width in percent. |
| `efficientnet` | The main series is B0 to B8: B0 is the smallest, a higher number is larger. |
| `efficientnet_lite` | EfficientNet for small devices. Lite0 is the smallest, a higher number is larger. |
| `efficientnetv2` | B0 to B3 are the small series, then T, S, M, L and XL. |
| `convnext`, `convnextv2` | From small to large: zepto, atto, femto, pico, nano, tiny, small, base, large, huge. |
| `regnetx`, `regnety` | The number is the computing effort: 002 is the smallest, a higher number is larger. Y adds an attention part to X. |
| `hgnetv2` | B0 is the smallest, a higher number is larger. |
| `densenet` | Each layer sees all layers before it. The number counts the layers. |
| `vit` | Vision transformer. Tiny, small, base, large, huge are the sizes, patch16 the edge of an image tile. |

A test compares every statement about an order with the counted sizes. While planning this, the rule "B is larger than A" for RepVGG turned out to be too simple (A2: 27M, B0: 14.5M).

The place in the family is derived: the family is the first part of the name without its numbers (`starnet_s1` → `starnet`). A version number stays part of it (`resnetv2`). A single member gets no place.

### D5: Licences are shown, not filtered

Nothing for Apache 2.0, MIT and BSD. Otherwise one of:

- "Weights for non-commercial use only (cc-by-nc-4.0)."
- "Weights under a licence of their own (nvidia-open-model-license)."
- "The licence of the weights is not stated."

Reading the own meter at home is rarely commercial use, so hiding them would take away more than it protects. The former suggestion `convnextv2_tiny` is such a case, and the page never said it.

### D6: All matches, no limit

The answer has all matches; "resnet" and even "net" are a few hundred short rows. Their number is in the heading and is announced. First come names that start with the search text, then the others, each from small to large. So the very large ones, which a home server cannot train, are at the end.

"134 matches, type more" was not chosen: it needs a limit, a message and a rule for what is cut, and saves nothing noticeable. The search itself only filters a list in memory. The request still waits 300 ms after the last key.

### D7: Rows on a phone and for a screen reader

The texts are part of the row, with full stops between them, so a screen reader pauses (the one after the name is only for the screen reader). No `aria-label` and no tooltip: both would hide something from somebody. A row is about 4 to 6 lines high at 360 px, and the list scrolls, at most 400 px or 60 % of the window high.

The number of matches, "Searching" and "No architecture found" go to a hidden status line. This also closes A11Y-10 of the review (part of BL-72).

## Risks

- [A new version of timm renames a suggestion] → the build fails and says which one.
- [An architecture is listed but fails in the training or the export] → as before; the log of the training says why.
- [The build runs out of memory on a small machine] → at most 4 processes, fewer with fewer cores.
- [A client uses the old answer with plain names] → none is known; the README names the new form.
