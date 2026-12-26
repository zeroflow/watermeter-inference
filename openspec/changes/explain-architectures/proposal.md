# Proposal

## Why

The list of architectures on the Training page does not help to choose. A suggested one shows only its number of parameters, and one found by search shows only its name, so nobody can tell `repvgg_a0` from `repvgg_b0`. The search stops at 50 matches ("resnet" has more), and it offers architectures that cannot be trained here.

## What Changes

- New suggestions, chosen by the maintainer:
  - Lightweight: `mobilenetv4_conv_small`, `hgnetv2_b0`, `efficientnet_lite0`
  - Medium: `mobilenetv4_conv_medium`, `repvit_m1`, `repvgg_a0`, `resnet18` (stays the default)
  - Heavy: `efficientnetv2_rw_t`, `convnext_nano`
- Each suggestion shows its size, its measured time compared with ResNet-18, and one sentence.
- Every other architecture shows its size, its place in its family, and what is special: a fixed image size or an unusual licence. Common families get one more sentence that explains their names.
- The search shows all matches with their number, those that start with the search text first, small ones before large ones.
- The search offers only what can be trained here: with pretrained weights, and for at least one of the four resolutions of the form.

## Capabilities

### New Capabilities

- `architecture-choice`: which architectures the Training page offers and what it says about them.

### Modified Capabilities

None.

## Impact

- New `watermeter/architectures.py` (texts, search) and `watermeter/architecture_facts.py` (runs once when the image is built), `Dockerfile`, `routes/models.py`, `training.js`, `training.html`, `pages.css`, README, tests.
- `GET /api/models/architectures` returns objects instead of names. Only the Training page is known to use it.
- Building the image takes 2 to 4 minutes longer when the Python packages change, otherwise the layer comes from the cache.
- No new setting or dependency, no network access at runtime. Nothing changes in `config.yaml`, `/data`, existing models or readings.

## Assumptions

Measured in our image with timm 1.0.32, unless noted:

- 1162 of 1383 architectures have pretrained weights. 207 of them work at none of 128, 160, 192 and 224 px, 6 of these because they are only encoders without classes. 13 more are tiny models for the tests of timm (`test_*`). 942 remain.
- `fixed_input_size` in timm does not tell this: 94 marked ones accept all four sizes, and 14 unmarked ones accept none or only one. So the sizes are tried out.
- Trying out without weights (`meta` device) gives the same answer as a real run: 88 architectures from 88 source files of timm, at 128 and 224 px, no difference.
- All nine suggestions can be exported and loaded in OpenVINO, and their weights are under Apache 2.0 or MIT (`export_to_openvino`, 128 px, without weights).
- Training always loads the default weights of an architecture (`create_model(architecture, pretrained=True)` in `training_manager.py`), so their licence is the one to show.
- That the other 933 can be trained and exported is unverified, as before.

## Out of Scope

- The training itself, and simplifying RepVGG and similar models at the export.
- Statements about the accuracy on meter images. There is no measurement.
- Blocking a training whose resolution does not fit the architecture. The row says which one fits; a wrong one fails as before.
- Checking the name of an architecture when a training starts (BL-140).
