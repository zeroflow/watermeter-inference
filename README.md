# AI Water Meter

[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL%203.0-blue.svg)](LICENSE)

AI-powered water meter reader with live dashboard, built-in model training, and Home Assistant integration. Uses OpenVINO for fast inference on CPU/GPU.

> [!IMPORTANT]
> **Upgrading: the image now needs a CPU with AVX2.** It runs OpenVINO 2026, which no longer supports older CPUs. On a CPU without AVX2 the container stops at every start, and its log says why; configuration, data and models are not changed. These CPUs are not supported any more, and there is no separate image for them. In a virtual machine the CPU type may hide AVX2, see [Requirements](#requirements). On all other machines there is nothing to do: configuration, data and your own models keep working.

![Home page: the reading as meter rollers, below each roller its camera image, and one status line](docs/screenshot.png)

> [!WARNING]
> **AI-assisted hobby project — not production software.**
>
> This application was written ("vibe-coded") almost entirely by AI (Claude). The author reviewed outputs and tested against their own hardware setup — that is the full extent of any quality assurance. There have been no security audits, no penetration tests, no human code reviews, no dependency audits, and no benchmarks. It is provided "AS IS", without warranty of any kind, as stated in the [LICENSE](LICENSE) file.
>
> **What's at stake:** AI Water Meter stores and transmits MQTT broker credentials, camera URLs with authentication parameters, and Home Assistant integration tokens. The web UI is protected by a single admin password (see [Authentication](#authentication)), but that login has had no security audit either. Dependencies have not been vetted for supply-chain vulnerabilities.
>
> **Do NOT expose this application to the public internet.** Do NOT run it in a shared or untrusted network environment without a thorough independent security review. Anyone deploying this software assumes full responsibility for its operation.
>
> If it breaks, misreads your meter, or leaks your credentials, that is on you. Use entirely at your own risk.

## Features

- **AI-Powered Reading**: Digit classification and analog arrow regression using OpenVINO inference; supports CPU and Intel GPU
- **Calibrated Arrow Reading** (`inference.arrows_mode: calibrated`, the setting of new installs, switchable on the ROI page): geometric needle reading around the calibrated pivot (parallax-corrected), interpolated between the detected scale ticks. The **Calib** tab collects frames (duration or frame target), calibrates automatically, shows a per-dial overlay preview and lets you correct the centre of a needle
- **Live Dashboard**: The accepted reading as meter rollers with the camera image and raw value below each digit and dial. One status line says whether the value counts, what is unusual and what to do. Light and dark theme, usable on a phone
- **Model Training**: Built-in web UI backed by PyTorch and timm; seven suggested architectures in three groups and a search over about 900 more, each with its size and an explanation; training queue with auto-benchmark after each job
- **Smart Validation**: Digits and dials are checked against each other, and every reading against the last value and the possible flow
- **MQTT Integration**: Publishes readings and status to Home Assistant via paho-mqtt v2; supports MQTT Discovery (20 entities auto-configured)
- **Benchmarking**: Evaluate models against labeled ground truth datasets; persistent benchmark results per model
- **Interactive Labeling**: One press labels a digit, two label a dial, with undo and skip (see [Labeling images](#labeling-images)); mislabel detection and deduplication
- **ROI Configuration**: visual setup in steps for the camera, lens and rotation (calculated from the dials on request), alignment markers, digits, dials and MQTT. Regions are drawn by mouse or touch, or entered as coordinates, and moved by single pixels with buttons or the arrow keys. Each step can be changed later on its own
- **Leak Detection**: Continuous consumption monitoring using a rate history ring buffer; configurable threshold and window
- **User Confirmation**: Route uncertain readings to Home Assistant for manual verification; configurable timeout and fallback
- **One-Shot CLI Mode**: Single-image inference without running the full service (`python -m watermeter --one-shot`)
- **Synthetic Data Generation**: Augment training datasets with rendered digit and arrow images composited onto photo backgrounds
- **Config Wizard**: Guided first-run setup via `/roi-config?setup=1`
- **Model Management**: Simple start models are included, to be replaced by your own (see [Quick Start](#quick-start)). Compare, activate, archive and delete models on the Training page

## Requirements

- **Camera:** any camera that serves a JPEG of the meter over HTTP. Tested with an ESP32-CAM that runs [AI-on-the-edge-device](https://github.com/jomjol/AI-on-the-edge-device); its image address is `http://<camera>/img_tmp/alg.jpg`. Digits and dials must be sharp and evenly lit, and the camera must not move.
- **CPU:** x86-64 with AVX2. Check it on the machine that runs Docker; `0` means not supported:

  ```bash
  grep -c -w avx2 /proc/cpuinfo
  ```

- **Virtual machine:** the VM must pass AVX2 on. If the command prints `0` in the VM but not on its host, set the CPU type of the VM to `host` (Proxmox: *Hardware > Processors > Type*), then shut the VM down and start it again.
- **Memory:** about 0.4 GB for readings with the shipped models. Training needs 1 to 7 GB, the largest model more than 10 GB; see [Memory](DOCKER.md#memory) for tested limits.
- **Disk:** about 1.1 GB to download and 3 to 4 GB for the unpacked image, plus your models and training images.
- **Docker** with the compose plugin. The image brings everything else: Ubuntu 24.04, Python 3.12 and OpenVINO 2026.5.

## Quick Start

```bash
git clone https://github.com/zeroflow/watermeter-inference.git
cd watermeter-inference
cp .env.example .env
docker compose pull        # prebuilt image from ghcr.io (or: docker compose up -d --build)
docker compose up -d
# Visit http://localhost:8001 and set the admin password on the setup page
```

On first run the container will:
- Create a default `config.yaml` in `./config/`
- Install the [start models](#start-models) into `./models/`
- Create data directories for state, readings, and training images

> [!IMPORTANT]
> **Do not trust the readings of the start models.** They were trained on synthetic images and are only meant for collecting the first images. On one real meter they got about 4 of 10 digits right, and some wrong ones with high confidence, so a wrong value can be sent to Home Assistant. Before you use the value: label images of the digits on the Label page, train your own digit model on the Training page and activate it. The dials need no model, but [a calibration](#calibrating-the-dials).

The last step of the setup, MQTT, can be skipped if you do not use Home Assistant or want to [set it up later](#mqtt-connection).

After the setup, open Home and select *Enter the value*. The field contains what the camera read: compare every digit with your meter and correct what is wrong. As long as the digits are read by a start model, there is no [first value](#the-first-value) without it. With your own model it can take a while without it. Then start the [calibration of the dials](#calibrating-the-dials) on the Calib page: it collects images for about a day and runs by itself.

The compose file uses the image tag `dev`, the latest state of `main`, because there is no release yet. `docker compose pull && docker compose up -d` updates it.

### Start Models

Home, the last page of the setup and the model list on the Training page say when a start model is in use. This is a note: it does not turn on the problem sensor and changes nothing in Home Assistant.

- **The way out.** Enter the value of the meter, label images of it, train a model and activate it. A start model is often sure of a wrong digit, and only uncertain images are saved by themselves. So select images on Home to send them to labelling, or [collect images](#collecting-images) of all readings. The note then disappears.
- **How a start model is recognised.** By the content of its `.bin` file. So copies from older versions and renamed ones are found, and a model you trained is never taken for one.
- **The dial model** is only used, and named, while `inference.arrows_mode` is `model`. New installs start with `calibrated`, which needs no model.
- **After the value was entered,** readings count as usual, but they cannot move the value by 0.5 m³ or more, however often they agree: that looks like a misread digit. The value stays, and the problem sensor turns on after the usual limits. If the water was really used, for example while the app was off, enter the value once.
- **What stays uncertain.** If at least 1 m³ flowed while the app was off, a digit that is one too low can fit the last value exactly. So compare the value with the meter until your own model is active.
- **A meter without dials** counts in whole units. There, one unit up counts as use, although it can be a misread digit.

### Finding the Regions

In the setup, the step *Find regions* comes after the camera. *Find regions* corrects the image and looks for the digits, the dials and two markers. The page then shows every box with its name. Nothing is saved, and no reading changes, before you select *Save all*.

- **Compare with your meter.** The page says how many digits and dials it found. It cannot know whether one is missing.
- **Digits.** *Start here* and *End here* choose the first and the last digit that is read. Take all whole cubic metres; leading zeros do no harm.
- **Dials.** A1 is the dial marked x0.1, A2 the one marked x0.01, and so on. The app suggests an order but cannot read the print. If the names are wrong, select *This is A1* at the right dial, or *Number them myself*. A wrong order gives a wrong value that looks right.
- **Something missing or wrong?** Every box can be removed, added or drawn. If only a part was found, *Save these* saves it, and the other steps stay open.
- **By hand.** *Set up by hand* goes through the steps without the search. After saving, every box can still be moved by single pixels in its own step.
- **Later, for example after moving the camera:** open *Find regions* on the ROI page, select *Reload image* there, then *Find regions*. For each kind, the page says whether your saved boxes fit this image. If they fit, they are kept unless you choose otherwise. New dial boxes, and a changed correction, need a [new calibration](#calibrating-the-dials). A running collection goes on.
- **What it needs.** For the dials the same as [*Suggest*](#lens-rotation-and-tilt). For the digits: each one in a window of its own that is darker than the face around it, at least three in a row. A meter whose digits share one long window is not recognised; draw the boxes then. Without dials the correction is not calculated, so the digits have to be level in the image already.
- **What it was tested with.** One type of meter with five digits and four dials, in five camera views, and drawn meters. With other meters, look closely.

### Lens, Rotation and Tilt

The digits have to stand upright and level in the image before the regions are drawn. [*Find regions*](#finding-the-regions) does this by itself. To change only the correction: in the step *Lens and rotation* of the ROI page, *Suggest* calculates the correction from the scale marks of the dials. It works before any region is drawn. The result is only shown on the sliders and in the image. Nothing is saved before you select *Save correction*, and every value can still be changed by hand.

- **What it needs.** At least two dials with ten marks from 0 to 9, visible, lit and sharp, with needles in the colour that is set for them (red unless you changed `inference.opencv_arrows`). If the marks do not give a clear result, nothing is suggested and the page says what is missing. Set the values by hand then. A meter without dials gets no suggestion.
- **What it was tested with.** One type of meter in five camera views, and drawn dials. With other meters, look closely at the preview.
- **Upside down?** Of two results that differ by half a turn, the one nearer to the present rotation is taken. *Turn by 180°* turns the image. If the page says that the direction is unsure, *Turn by 36°* goes through the other possible directions.
- **Tilt** is for a camera that looks at the meter from the side. It is suggested from about 2° on; below, it improves nothing. By hand, it is under *Tilt, for a camera that looks from the side*.
- **Saved regions.** When you save another correction, the app looks for the dials in the reference image. If each dial box lies on its own dial, all regions move along with the image; check that they still fit. Otherwise, for example after the camera was mounted again or without dials, they keep their numbers. The ROI page then shows *Check* at each of these steps, and Home reminds you, until each was saved again. Readings go on meanwhile and can be wrong.
- **The calibration of the dials** belongs to the correction. [Calibrate again](#calibrating-the-dials) after changing it. Collected images stay usable, and a running collection goes on.
- **Separate images** (`images.process_separate: true`) are not corrected.

**Upgrading.** Nothing changes: without the new settings every image is corrected as before. **Going back** to a version without tilt: first set the tilt to zero, save, and check the regions. Older versions ignore `detection.tilt_x` and `detection.tilt_y` without a message, so the regions would not fit.

### Calibrating the Dials

New installs read the dials by the colour of their needles (`inference.arrows_mode: calibrated`). The camera looks at the needles from the side, so a needle seems to turn around another point than the centre of its scale. The calibration measures this point.

- **How.** Open the Calib page and select *Start collecting*. Every reading adds one image, so readings have to run. The needles have to turn: 24 hours of normal water use are a good choice. The calibration then starts by itself and takes one to two minutes.
- **Until then** Home says that the dials are not calibrated. The dials are read around the centre of their boxes, so the cross of each box should lie on the centre of the needle. The value can be 0.1 m³ or more off, also in Home Assistant, and Home may say that dials contradict each other. The problem sensor stays off, because readings count.
- **How good it is.** Measured on one real meter, with about 900 images each for calibration and test. The shipped dial model gave a wrong value (more than 0.015 m³ off) in 73 % of the images. Without a calibration it was none with the boxes of this meter, but dials contradicted each other in 43 %. With 48 other, slightly shifted boxes, up to 88 % were wrong in the worst one, and 6 % on average. After the calibration it was at most 1 % with each of these boxes.
- **If it fails,** for example because hardly any water was used, the Calib page says why and the dials are read as before. Collect again for longer. If a single dial fails, check that its box shows the whole scale.
- **The slowest dial** turns by a part of a turn only in a day, so its centre is calculated from the other dials. The Calib page says near which numbers its needle was seen. Elsewhere it can be read about 0.1 off, up to 0.22 in the worst case of a test on one meter. The value becomes wrong at 0.5.
- **Set centre** is a way out if the automatic centre is wrong, for example because print has the colour of the needle. Look at the cross in the image first. If a needle turned enough to be measured and your centre does not match, the page says so: *Use automatic centre* returns to the measured one.
- **New or old?** A new calibration is compared with the present one in the same images. If a dial then contradicts the next one clearly more, the present one stays, and the page says why. After *Set centre* or *Use automatic centre* the new one is used in any case. The comparison knows nothing about parts of the scale that the images do not show. `scripts/calibrate_arrows.py --compare FILE` compares without changing anything.
- **When it does not fit any more.** Home says so when a dial has contradicted the next one by 0.2 or more in 10 readings in a row. The value is not affected yet. Calibrate again: if a centre was set by hand, select *Use automatic centre* first, which uses the images you already have. From 0.35 on it is a [problem](#reading-health-and-home-assistant-alerts) with the reason `dials_contradict`.
- **After moving a box** on the ROI page, that dial is read without calibration again, and Home says so. Collected images stay usable: select *Calibrate now*.
- **After moving the camera**, take a new reference image on the ROI page (*Reload image*). The app compares it with the earlier one. If the camera was moved, the calibration and the collected images are not used any more, because the needles are seen from another angle, and both pages say so: check the boxes, then select *Start collecting*. Only that deletes the old images. If the app is not sure, it asks. If you answer that the camera was not moved, select *Calibrate now*: the collected images are still good. If the camera is unmoved, nothing changes, and if you turn it back, everything counts again. Images labelled for the training stay.
- **After changing rotation, lens or tilt** the calibration does not fit the picture any more. Select *Calibrate now*.
- **Needles that are not red.** The ROI page and Home say when hardly any needle colour is found; the values are then meaningless. Set the colour under `inference.opencv_arrows` (`hue_ranges`, from 0 to 179). Black, white or grey needles have no hue: choose *Trained model* in the Dials step of the ROI page, and [train a dial model](#start-models) on your own images.
- **Dark pictures.** Pixels darker than a limit do not count as needle. The limit follows the brightness of the needle in each image: 50 of 255, or less in a dark picture, but at least 25. `inference.opencv_arrows.value_min` sets a fixed limit instead. After setting, changing or removing it, calibrate again: a calibration fits only the limit it was made with. Calibrations of earlier versions are read with 50, as before; if that cuts off a part of a needle, the Calib page says so and a new calibration helps.
- **Separate images** (`images.process_separate: true`) cannot be calibrated. Choose *Trained model* there.

**Upgrading.** Nothing changes: an existing `config.yaml` is not rewritten, and without the line `arrows_mode` the dials are read by the dial model as before. If you had already chosen `calibrated`, readings stay the same; Home now says when a dial is not calibrated. To switch, choose *Calibrated needle* in the Dials step of the ROI page, then calibrate. *Trained model* switches back.

**Going back to an earlier version.** It reads every dial with a brightness limit of 50. If the dials were calibrated with a newer version and `value_min` is not set, calibrate them again after going back.

A stored calibration gives the same readings after an update. If it does not fit where the needles are now, Home says so after 10 readings, and the problem sensor can turn on. The most likely cause is a centre that was set by hand: earlier versions also used it to calculate the slowest dial.

At the first start after the update that notices a moved camera, the app compares some collected and archived images with the reference image, which takes some seconds. A calibration in use and a running collection go on. If the collected images clearly show another camera position, the Calib page says so. From then on a calibration is also set aside if the camera, rotation, lens or tilt was changed after it. The app keeps what it needs for that in `/data/camera_position.json` and `/data/camera_views/`.

## Configuration

Configuration is managed through the web UI at `/config-editor` (Monaco YAML editor, or a plain text field if the browser has no internet access; everything else in the web UI is served by the app). On first run, the ROI wizard at `/roi-config?setup=1` guides through initial setup.

Changes saved through the UI apply immediately without a container restart (hot config reload).

Key configuration sections:

- **Images** (`images`): image source URL (`src`), fetch delay, `timeout` (seconds without any data, default 30) and `max_fetch_seconds` (a reading whose images are not complete after this time fails, default 120)
- **Trigger** (`trigger`): `mode` `mqtt`, `cyclic` or `both`, and `cyclic_interval`. A change starts a new wait at once and never cancels a running reading. MQTT triggers that arrive during a reading are merged into one further reading
- **ROI** (`detection`): digit and arrow regions, alignment markers, and [lens, rotation and tilt](#lens-rotation-and-tilt) of the image — configure via `/roi-config`
- **MQTT** (`mqtt`, `homeassistant`): broker host, port, credentials, HA discovery prefix. See [MQTT connection](#mqtt-connection)
- **Plausibility** (`plausibility`): reverse-reading guard, rate limits and [doubtful steps](#doubtful-steps), consistency checks, leak detection thresholds
- **Home** (`dashboard.auto_refresh_interval`): seconds between two refreshes of Home, 2 to 60, default 5. Also a setting on the Config page
- **Health** (`health`): when the reading is reported as a problem, see [Reading Health](#reading-health-and-home-assistant-alerts)
- **Security** (`security`): sites that may embed the web UI in a frame, see [Embedding in Home Assistant](#embedding-in-home-assistant)
- **Training** (`inference`): confidence threshold, inference device, model paths, arrow backend (`arrows_mode`: `model`, `opencv` or `calibrated`)

The full schema is available at `/api/config/schema.json`.

**Missing, empty and unusable settings:**

- A missing or empty setting or section has its default. Exceptions: an empty switch is off, and an empty `trigger_topic`, `reset_topic` or `response_topic` means no topic.
- The config editor refuses a value that the service cannot use, such as text instead of a number, and names the setting and what is expected. A number in quotes and a log level in small letters are fine. Unknown settings and values outside the limits of the schema are accepted as long as they work.
- If the file already has an unusable value, the service starts with the default. The Config page and the log name the setting, never its value. An unusable region or alignment has no default: no reading starts and Home shows a problem until it is corrected.
- If `config.yaml` is empty or not valid YAML, the container stops. See [Troubleshooting](DOCKER.md#troubleshooting).

### MQTT Connection

**Without MQTT.** *Skip MQTT* in the MQTT step of the setup sets `trigger.mode: cyclic` and `homeassistant.enabled: false`: the app reads at the fixed interval (`trigger.cyclic_interval`, default 300 seconds), shows the value on Home and sends nothing to Home Assistant. To set it up later, select *Change* in the step *MQTT and Home Assistant* on the ROI page, enter the broker and switch on sending to Home Assistant. An install that already has a broker does not see the button.

*Test connection* in the MQTT step of the ROI page logs in at the broker once. It reports success only if the broker accepts the login, and otherwise says what is wrong: login refused, login missing, no MQTT broker at this address and port, or no answer within 5 seconds. The connection of the app is not affected. Encrypted connections (TLS) are not supported.

If the app itself is not connected, Home and the MQTT step show the reason of the last attempt. It never contains the user name or the password. The app keeps trying.

### Confidence of a dial

Home marks a position as uncertain, and its image is saved for labeling, if its confidence is below `inference.confidence_threshold` (default 0.8). For a dial, the meaning depends on how it is read:

- **Dial model trained as "A number (regression)".** The model reads the image and four copies that are moved a little to the left, right, up and down. The confidence is 1 minus the largest difference: if a copy gives a value 0.3 away from the reading, it is 70 %. It does not depend on where the needle points. A low value means that a small movement of the camera would change the reading. A high value means a stable reading, not proof that it is right: a dial that the model always reads wrong in the same way is not marked.
- **Dial model with classes**, such as the start model: the probability of the class, as for digits.
- **`opencv` and `calibrated`:** how clearly the needle was found in the image.

The four extra runs per dial make a reading slower, by 0.1 to 0.8 seconds for four dials with the three models tested on 4 CPU cores. Larger models take longer. The benchmark on the Training page measures the error of a regression model and reports no confidence.

With `confirmation.enabled: true`, a question is sent from `confirmation.min_low_confidence_positions` (default 2) uncertain positions on, digits and dials together. One alone asks nothing by default. Uncertain positions no longer count for `confirmation.min_warnings`; every other warning still does.

**Upgrading.** Regression models need no new training. Earlier versions showed the position of the needle instead of a confidence: 0 % at 5.0 and 100 % at 0. Fewer dials are marked now, and fewer but more useful images are saved for labeling. If you lowered the threshold because of the old values, set it back. To be asked about every single uncertain position as before, set `confirmation.min_low_confidence_positions` to 1.

### Correction of a Dial

`correction.enabled` (off by default) is of little use, and you can leave it off. It replaces a dial that was read unsurely and contradicts the dial before it, for example the 0.01 dial read from the wrong end of its needle. This needs a dial model with 50 or 100 classes that you trained yourself. It changes nothing for digits, for the first dial, for dials read in whole or half steps, for regression models and in the modes `calibrated` and `opencv`. The last value plays no part.

**Upgrading.** Earlier versions also corrected towards the last value. If that was wrong, right readings were turned into the wrong value, and nothing reported it. If you had switched the correction on, compare the value with the meter once. `min_signal_agreement` and `rate_tolerance_factor` have no effect any more and can stay in the configuration.

### Model Files

What a model is follows from the model itself: a dial model with one output reads positions, every other model reads classes. Its `metadata.json` only adds the names of the classes and the image size, which are copied to `config.yaml` when you activate it.

- **Active** is the model that reads at this moment. The Training page, the API and Home Assistant take it from what is loaded, not from the path in `config.yaml`. While the dials are read by the needle, no dial model is active.
- **Selected, not in use.** The Training page says this about the model in `config.yaml` if it does not read. While the dials are read by the needle, *Select* on a dial model only saves it for later; choose *Trained model* in the Dials step of the ROI page to use it. The selected model cannot be deleted on the page, because *Trained model* needs it: select another one first.
- **Damaged or missing `metadata.json`.** The active model goes on reading, because its classes are in `config.yaml`. A model with a damaged file stays in the list of the Training page, but can only be activated after the file was restored.
- **A model that does not fit is refused.** That is the case if it has another number of outputs than `inference.digits_classes` or `inference.arrows_classes` has entries, or if its `metadata.json` lists other classes or another order. The last value stays, and the problem sensor turns on at once with the reason `model_refused`. Activate another model. Or correct the file and activate the model again; after correcting the list in `config.yaml`, save it on the Config page.
- **Upgrading.** The Home Assistant sensor *Active Arrows Model* named a dial model even while the dials were read by the needle. With the first accepted reading after the update it shows "Calibrated needle" or "Needle colour" instead. Its id stays; only an automation that compares this text needs a change. In `GET /api/models`, `active_models.arrows` is then `null`, and the earlier value is in `configured_models`.
- **Upgrading.** Earlier versions used such a model all the same and could read wrong values with full confidence. If the problem `model_refused` appears after the update, that was the case before.

## Reading Health and Home Assistant Alerts

The app decides once a minute, and after every reading, whether the displayed value can be trusted. While it cannot, the status line on Home shows the reason, and Home Assistant gets the same result.

| Entity | Meaning |
|--------|---------|
| Problem | On while the reading cannot be trusted. Attributes: `reason`, `message`, `last_good_reading` |
| Last Good Reading | When a reading was last accepted (not when the last message was sent) |
| Pipeline Status | `OK`, `DEGRADED`, `REJECTED`, `FAILED` or `STALE`, with `last_error` as an attribute |
| Status, Consecutive Alignment Failures | Result of the last reading, for example `ok`, `rejected` or `alignment_failed`, and how many images in a row could not be aligned |
| MQTT Connected | Disconnected while the service is stopped, crashed or cut off from the broker. All other entities are *unavailable* during that time |

| `reason` | When | Setting |
|----------|------|---------|
| `setup_incomplete` | Camera address, digit regions or models are missing | |
| `model_refused` | The digit or dial model in the config exists but [cannot be used](#model-files), so no reading can run | |
| `camera_address_refused` | The camera address is [not allowed](#addresses-the-server-contacts), so no reading can run until it is changed | `images.src` |
| `pipeline_failed`, `pipeline_stale` | The camera, the alignment or the recognition failed; `stale` after many alignment failures in a row. A [missing or damaged reference image](#reference-image-and-alignment) counts as an alignment failure, and a recognition that does not answer for 2 minutes [restarts the app](DOCKER.md#restarts) | `alignment.max_consecutive_failures` |
| `value_lost` | The stored meter value could not be read at the start, see [Lost value](#the-first-value). Reported at once | |
| `image_repeated` | The camera has sent exactly the same image for longer than the limit of `reading_too_old`, so it probably takes no pictures any more. Ends with the first new image, see [Repeated images](#repeated-images) | `health.max_reading_age_minutes` |
| `rejected_repeatedly` | 10 readings in a row were rejected. A repeated image counts once | `health.max_consecutive_rejections` |
| `reading_too_old` | No reading was accepted for 3 reading intervals (at least 30 minutes), or for 12 hours if `trigger.mode` is `mqtt`. While a [doubtful step](#doubtful-steps) waits, the time counts from its first reading | `health.max_reading_age_minutes` |
| `dials_contradict` | With calibrated dials: a dial has contradicted the next faster one by 0.35 or more in 10 readings in a row, so the value can be wrong. Readings are still accepted. [Calibrate again](#calibrating-the-dials) | |
| `value_not_stored` | The value, or a reset, could not be stored, for example because the disk is full. Reported at once, see [Value not stored](#value-not-stored) | |

A single failed reading already turns the problem sensor on, so let automations wait. Two examples (adjust the entity ids to your device name):

```yaml
- alias: "Water meter: reading has a problem"
  triggers:
    - trigger: state
      entity_id: binary_sensor.diy_ai_water_meter_problem
      to: "on"
      for: "00:10:00"
  actions:
    - action: persistent_notification.create
      data:
        title: "Water meter"
        message: "{{ state_attr('binary_sensor.diy_ai_water_meter_problem', 'message') }}"

- alias: "Water meter: service is gone"
  triggers:
    - trigger: state
      entity_id: binary_sensor.diy_ai_water_meter_problem
      to: "unavailable"
      for: "00:10:00"
  actions:
    - action: persistent_notification.create
      data:
        title: "Water meter"
        message: "The water meter service has not reported for 10 minutes."
```

**A message on your phone.** The app only turns the sensor on, and the meter value simply stays the same, so without an automation a failure is easy to miss. The examples above only show a notification inside Home Assistant. With the Home Assistant app on your phone, one automation covers both cases (replace `your_phone`):

```yaml
- alias: "Water meter: message on the phone"
  triggers:
    - trigger: state
      entity_id: binary_sensor.diy_ai_water_meter_problem
      to: ["on", "unavailable"]
      for: "00:15:00"
  actions:
    - action: notify.mobile_app_your_phone
      data:
        title: "Water meter"
        message: >-
          {{ state_attr('binary_sensor.diy_ai_water_meter_problem', 'message')
             or 'The water meter service does not report any more.' }}
```

**Upgrading.** Earlier versions updated *Status* and *Consecutive Alignment Failures* only when a value was sent, so they still showed `ok` and 0 while no image could be aligned. Ids and history stay. *Status* can now also be `alignment_failed` or `inference_failed`.

For automations on raw MQTT, `<publish_topic>/event` carries one `pipeline_stale` event when the alignment keeps failing and one `pipeline_recovered` event when readings work again.

### Repeated Images

Two pictures of a live camera are never exactly the same, even if the meter stands still. So the app can tell an old image from a new one.

- **Normal.** AI-on-the-edge takes a picture every 5 minutes by default. With one reading per minute, five readings get the same one. They are accepted, and no problem is reported.
- **Too long.** If the image stays the same for longer than the limit (3 reading intervals but at least 30 minutes, or 12 hours if `trigger.mode` is `mqtt`), the problem `image_repeated` is on. Check the camera and restart it if needed. If it takes pictures less often on purpose, set `health.max_reading_age_minutes` to more than the time between two pictures. After a restart of the app the time starts again.
- **No confirmation.** Where several readings have to agree (first value, doubtful step, a lower or much higher value), every image counts only once. With a picture every 5 minutes, three readings that agree take 10 to 15 minutes, however often the app reads.

### Value Not Stored

The app stores the accepted value in the data directory (`/data`), so that it can go on after a restart. If that fails, readings go on and Home Assistant gets the right value, but the problem `value_not_stored` is on: a restart would bring back an older value, or none.

- **What to do.** The message names the cause. `No space left on device`: free some space on the disk of the data directory. `Read-only file system` or `Permission denied`: make the directory writable for the user of the container, see `PUID` and `PGID` in [DOCKER.md](DOCKER.md). Then do nothing: the app tries again after every reading, accepted or not, and the problem ends by itself. Avoid a restart before that.
- **Setting or resetting the value** in the meantime works, but the page shows an error, because a restart would undo it. `/api/set-value` and `/api/reset` answer with status 500 and `"applied": true`. You do not have to enter it again once there is space.
- **After a restart with a full disk** the older value counts, and the problem stays on. The next accepted reading corrects it; if you had set or reset the value, do it again.
- **Upgrading.** Earlier versions only wrote this to the log, and setting the value was answered as successful. If the problem appears after the update, the fault was there before.

Statistics are less important: if `metrics.json` or `failure_history.json` is damaged, it is renamed to `<name>.damaged`, the log says so, and its numbers start again at zero. You can delete the renamed file. If the log file set in `logging.file` cannot be opened, the app uses the container log only and says so there.

### The First Value

After an install or a reset there is no earlier value that would show a mistake.

**With a start model** you have to enter the value: select *Enter the value* on Home. Readings do not count before, because a [start model](#start-models) repeats its mistakes, and three wrong readings would agree.

**With your own model** a reading counts as the first value only if

- all digits are clear,
- the last digit cannot be turning, which means the first dial is between 1 and 9, and
- three such readings in a row agree.

Until then nothing is sent to Home Assistant, and Home names what is missing. **Entering the value of the meter on Home ends the wait at once.** With one reading every 5 minutes the first value takes 10 to 15 minutes. If the last digit is just turning, which is the case in about one of five installs, it takes until enough water was used, so enter the value then. The same applies if readings are rare.

- **Problem sensor.** It turns on after the usual limits: 10 rejected readings, or no accepted reading for `health.max_reading_age_minutes`. Without a value, this time counts from the moment when readings became possible, so the setup itself does not count.
- **Other meters.** Without dials, only clear digits and three readings that agree are needed. With dials only, just the three readings.
- **Settings.** `plausibility.enable_rate_limit` and `reanchor_after` do not switch this off. Questions of the [confirmation](#confidence-of-a-dial) come after it. The one-shot mode takes a single reading and does not check it.

**Lost value.** If the stored value cannot be read, for example because the file was cut off in a power failure, the problem sensor is on at once with the reason `value_lost`. Home Assistant still shows the value from before. Enter the value of the meter on Home, or wait until readings count as described above. Both end the problem, and so does a reset; a restart does not. The damaged file is kept as `state.json.damaged` in the data directory until then. The next value continues the statistics and does not count as a new meter.

**Upgrading with a start model.** A stored value stays, and readings go on as before. Only if there is no stored value do you have to enter it now, until your own digit model is active: after a reset or a lost value, and after every start if `persistence.enabled` is `false`. Until then the problem sensor turns on after the usual limits. The same applies if 0.5 m³ or more was used since the last accepted reading, for example during a longer downtime: enter the value once, and the readings go on.

### Doubtful Steps

A misread first dial looks like 0.1 m³ of water. So a step up does not count at once if

- it means more than `plausibility.max_rate_per_hour` (1.5 m³ per hour), or
- it is a multiple of 0.1 m³ while all finer dials stand still, on meters with at least two dials.

It counts when three readings in a row agree: none falls, and none rises by more than `plausibility.max_rate_per_reading` (0.15 m³). Until then the last value stays, Home names the value that waits, and the sensor `Status` is `waiting`. Every other reading ends the wait. Normal use counts at once. Real fast flow counts with the third reading, so two readings later than before. For a single step of 0.1 m³ that takes 10 minutes with one reading every 5 minutes.

- **No alarm.** A waiting reading is no rejection and does not turn on the problem sensor. If the readings never agree, the problem `reading_too_old` reports it, counted from the first waiting reading.
- **A digit that is misread every time.** If a digit is clear on Home but the value beneath its image is wrong, entering the meter value does not help for long: the next reading is misread in the same way. Select the image to send it to labelling, then train a model and activate it.
- **Larger steps** than `max_rate_per_reading` are rejected as before. After a longer downtime, `plausibility.reanchor_after` readings that agree (default 6) move the value; the lowest of them counts. With a [start model](#start-models) only by less than 0.5 m³.
- **While water flows** an error of 0.1 m³ can look like normal use, mostly with 5 minutes or more between readings. It is accepted and corrected after `reanchor_after` readings; see the next section for what Home Assistant shows until then.
- **Switching it off.** `plausibility.enable_rate_limit: false` switches off the wait together with both limits. `reanchor_after: 0` does not affect it.
- **Automations** that compare the sensor `Status` with fixed values may need the new value `waiting`.

### Correcting a Wrong Value

If the stored value is wrong, right readings are rejected. Home then says "The camera reads X, but Y is stored" and offers *Correct the value*. The field contains the last complete reading, or the stored value if there is none. Compare every digit with the images, correct what is wrong, and save. Point and comma both work. *Details of the last reading* lists what was unusual about single digits and dials. If the camera is wrong and the stored value is right, do not change it: see "A digit that is misread every time" above.

### The Value in Home Assistant

`Water Usage` is the last accepted reading. It falls only in these cases:

| What happened | Value in Home Assistant | Long-term statistics |
|---|---|---|
| The accepted reading was too high by at most `plausibility.max_rate_per_reading` (0.15 m³) | Stays until the meter has reached it. Home says so and names both values; `Water Usage Raw` shows the lower reading | Right as soon as the meter has caught up |
| It was too high by more | Falls to the right value | Fall by the difference |
| You entered a value on Home or the Config page, or corrected one in Home Assistant | Your value, at once | Change by the difference |
| The meter rolled over, for example from 999 to 0 | The new value | A new cycle begins (`last_reset`); the use before stays |
| You selected *Reset reading*, and the first new value is below 90 % of the last one | The new value | A new cycle begins; the use before stays |

- **After a longer downtime.** The dials do not show how often they went round. If the last digit is just turning, two values can be possible, for example 12.95 and 13.95. The reading is then refused, and Home names both values. It ends by itself when the digit is clear, or at once when you enter the meter value on Home.
- **Negative bar.** A correction appears in the energy dashboard as negative use in that hour. That is intended: it takes back what was counted too much, and the sum is right.
- **Utility meters.** A `utility_meter` helper ignores negative steps, so it keeps a corrected error until its next cycle. With its option *Net consumption* it follows corrections.
- **When to use Reset.** Only after the meter was replaced, before the first reading of the new one. The next value then counts like a [first value](#the-first-value). Without a reset, the value of the old meter can be subtracted from the statistics. If only the reading is wrong, enter the right one with *Correct the value* on Home or under *Correct the reading* on the Config page instead: after a reset, a clearly lower value would count as the use of a new meter.

**Upgrading (breaking for some automations).** Earlier versions never sent a lower value, and a reading that was once too high stayed until the meter had caught up. Now `Water Usage` can fall, and its state class changes from `total_increasing` to `total`. The entity keeps its id and history, and no setting changes. If the old version held a value that was more than 0.15 m³ too high, the first accepted reading corrects it. Check automations that rely on a value that never falls, and your `utility_meter` helpers.

### Reference Image and Alignment

With `alignment.method: features`, the setting of new installs, every camera image is aligned with the reference image, the picture on which the regions were drawn. It is stored as `reference_raw.jpg` in the data directory. If it is missing, damaged or shows too little detail, no value is accepted, because the digits could be cut out at the wrong place. The last accepted value stays. If two markers with their images exist, they are used instead.

- **Repair.** Open the ROI page, click *Reload image*, and check that every region still fits. If the camera has moved since they were set, [find them again](#finding-the-regions). The next reading then works without a restart. While the reference image is missing, Home opens the ROI page.
- **Reading without alignment.** Set `alignment.method: template` and remove the markers under `detection.markers`. The regions then only fit as long as the camera does not move at all.
- **A new reference image** replaces the old one only if the camera sent a complete image and it could be stored.

**Second instance on the same broker** (for example a debug container): give it its own `mqtt.client_id`, `homeassistant.publish_topic` and `homeassistant.device_id`, and a different `homeassistant.device.name`. With a shared client id the two disconnect each other all the time; with a shared publish topic, stopping one marks the entities of the other unavailable. Use different `mqtt.trigger_topic` and `mqtt.reset_topic` values too, unless both should react to the same messages. An instance with `homeassistant.enabled: false` only needs its own client id.

**Upgrading.** Existing entities keep their ids and history. The JSON on `<publish_topic>` no longer contains `mqtt_connected`, because a retained message cannot know whether the service is alive; if you read it yourself, use `<publish_topic>/availability` (`online` or `offline`) instead. After a downgrade, the entities Problem and Last Good Reading stay behind until you delete them in Home Assistant.

If `alignment.method` is `features`, there are no two markers and the reference image is missing or unusable, earlier versions went on without alignment. Readings now stop and the problem sensor turns on until you [take a new reference image or switch the alignment off](#reference-image-and-alignment). Installs set up on the ROI page have a reference image and need no change.

Earlier versions did not notice a camera that keeps sending an old image. The problem sensor now turns on after `health.max_reading_age_minutes`. If your camera takes pictures less often than every 30 minutes and is read more often, [set a longer time](#repeated-images).

If the recognition hangs, for example because of a driver, earlier versions stood still, web UI included, until somebody restarted them. The app now ends after 2 minutes so that Docker starts it again. For that the container needs a [restart policy](DOCKER.md#restarts); the compose file has one.

## Authentication

The whole web UI and API sit behind one admin password. There is no switch to turn the login off.

- **First visit.** On a fresh install every page sends you to a setup page where you choose the admin password (at least 8 characters). Until you do, only the setup page and `/health` answer.
- **Upgrading from a version without a login.** The same setup page appears once after you update the container. Your configuration and readings are unchanged, and the reading loop and MQTT publishing to Home Assistant keep running while no password is set. Open the web UI and set the password to close the gap.
- **Sessions.** A login lasts 30 days and renews while you use it, so a browser restart does not log you out. The navigation of every page leads to Account. There you log out, change the password (this logs out every other session) and choose the theme (Auto, Light or Dark, for that browser only). Logging out ends the session in that browser only: to end sessions on other devices, or if a session cookie may have been copied, change the password. Each instance uses its own session cookie name, so several instances on one host, for example production and a debug container on other ports, do not log each other out.
- **Pre-seeding the password.** Set `WATERMETER_ADMIN_PASSWORD`, or `WATERMETER_ADMIN_PASSWORD_FILE` pointing at a Docker secret file, to create the password on startup. It is used only while no password exists yet and is ignored afterwards, so changing it later has no effect.
- **When the seed cannot be used.** If the seed is too short, the secret file cannot be read or `/data` is not writable, the setup page stays closed and every page answers HTTP 503, so nobody else can claim the instance. Readings and MQTT publishing continue. The container log names the reason. Fix the seed and restart, or set a password with the [recovery command](#forgot-the-admin-password). Before this version, such an instance showed the open setup page instead.
- **Setup token.** Set `WATERMETER_SETUP_TOKEN_REQUIRED=1` to add a token field to the setup page. The token is printed in the container log (`docker logs <container>`) and changes on every start, so only someone who can read the log can set the first password.
- **Persistent data.** The password hash and the session secret live in `./data/auth.json` (mode 600). Keep `/data` on a volume: without one, the setup page returns after every container recreate.
- **Reverse proxies.** Keep the original `Host` header when forwarding. If the proxy rewrites it, list the public origin in `WATERMETER_ALLOWED_ORIGINS` (comma separated, for example `https://meter.example.lan`). To make the session cookie Secure over HTTPS, set `FORWARDED_ALLOW_IPS` to the proxy address (for example `192.168.x.x`) so the app trusts its `X-Forwarded-Proto` header. Name only the proxy there, never `*`: the variable also decides which address the login throttle and the log see. Without it, all visitors behind the proxy share one throttle, so someone else's failed logins can block you for up to an hour; with `*`, anyone can fake their address and avoid the throttle. Plain HTTP on a LAN works without any proxy.
- **API clients and automations.** Every endpoint except `/health` needs a logged-in session. A script has to `POST /login` with the password and keep the cookie, and requests to `/api/` must send the header `X-Requested-With: watermeter`. For Home Assistant automations, prefer the MQTT trigger and reset topics over calling the HTTP API.

### Stored secrets

The MQTT password and credentials in the camera URL are write-only. The web UI and the API show the placeholder `__stored_secret__` instead of the value, and the log shows `***`.

- **Keep, replace, clear.** Leave the placeholder (or the empty password field that says "A password is set") to keep the stored value, enter a new value to replace it, or use "Clear password" below the field. In the config editor, delete the line to clear it.
- **Another server.** A stored secret is used only with the broker or camera it was saved for. After changing the address or port, enter it again.
- **Environment references** such as `${MQTT_PASSWORD}` are not secret themselves and stay visible. In the MQTT username and password, only names that start with `MQTT_` can be saved or tested. Once a broker is saved, the web UI keeps a stored reference but does not add or change one: do that in `config.yaml` on the host and restart the container. The connection test uses references only as they are saved and only with the saved broker, so on the first setup save first and test then.
- **What a reference does.** The service and the connection test use the value of the variable, and `config.yaml` keeps the reference. This works only in `mqtt.username` and `mqtt.password`. In every other field `${...}` is ordinary text, because the web UI, the log and MQTT show those fields. See the example [below](#mqtt-login-from-the-environment).
- **References that do not work.** The log and the MQTT step of the ROI page name a variable that is not set or empty, and a variable whose name does not start with `MQTT_`. The latter is not resolved.
- **Login from the environment.** If the variable `MQTT_PASSWORD` is set, or the MQTT username or password contains a `${...}` reference, the web UI does not change a saved broker or port. Change them in `config.yaml` on the host and restart the container. The first setup, with the shipped `192.168.x.x` or no broker, works in the web UI. A saved broker can only be removed in `config.yaml`.
- **Camera URL.** Only parameters known to be harmless, such as `size` or `quality`, are shown. All other values appear as the placeholder.
- **YAML aliases and merge keys** (`*name`, `<<`) must not supply or reuse one of these secrets. The service runs with such a file, but the web UI refuses to show or save it and names the section to write out.
- **Not covered.** Secrets in YAML comments or in plain path segments of the camera URL are shown as they are, so do not keep any there. `config.yaml` itself is not encrypted.
- **Upgrading.** Scripts that read secrets from `/api/config` or `/api/mqtt/config` now get the placeholder. Sending it back unchanged keeps the stored value. With an MQTT login from the environment, broker changes now happen in `config.yaml` on the host, and so do new `${...}` references and removing the broker. Variables with other names in the MQTT username or password, such as `${BROKER_PW}`, have to be renamed to `MQTT_...` in `config.yaml` and in the container environment before the web UI saves or tests again. The service itself runs as before and does not resolve those. References with `MQTT_...` names, which earlier versions sent to the broker as they were written, are now resolved.

#### MQTT login from the environment

Pass the variables to the container, for example from a `.env` file next to `docker-compose.yml`:

```yaml
services:
  watermeter:
    environment:
      - MQTT_USER=${MQTT_USER:-}
      - MQTT_BROKER_PW=${MQTT_BROKER_PW:-}
```

Then reference them in `config/config.yaml`:

```yaml
mqtt:
  username: ${MQTT_USER}
  password: ${MQTT_BROKER_PW}
```

`docker compose up -d` applies changed variables, and `docker compose restart` a changed `config.yaml`. If the variables `MQTT_USERNAME` and `MQTT_PASSWORD` are set, the service uses them instead of the values in `config.yaml`, so they need no reference.

### Saving the configuration

A save replaces `config.yaml` in one step, so a crash or a full disk leaves the previous file. If the config editor was opened before another page or tab changed the configuration, it refuses to save and keeps your text: copy what you need and press Reload. An editor that was open during a restart of the service has to reload too.

Mount the directory (`./config:/config`), as the compose file does. If only the file `config.yaml` is mounted, it is written in place, with a backup next to it inside the container for the time of the write.

**Who can read the file.** `config.yaml` can contain passwords, so the first start creates it for its owner only (mode `0600`). The owner is the user from `PUID` and `PGID`.

- **Upgrading.** Older versions created it with mode `0644`, so every user of the host could read it. The next time the app writes the file, usually with the next save in the web UI, it changes exactly this mode to `0600` and says so in the log. If another user of the host, a backup or another container reads or edits the file, it has no access after that.
- **Any other mode stays,** also a file with an access list (`setfacl`). To give a group access, run `chmod 640 config/config.yaml` (`660` to edit it as well). The group is the one from `PGID`, because the container sets it at every start.
- **To close it without waiting for a save,** run `chmod 600 config/config.yaml`.
- **On a share without modes** (SMB, some NFS) the options of the mount decide, and saving works as before.

### Addresses the server contacts

The camera URL has to start with `http://` or `https://`. The server refuses it if the host is, or resolves to, an address in one of these ranges, in any notation. One refused address is enough if a name has several.

| Range | Networks |
|-------|----------|
| Loopback | `127.0.0.0/8`, `::1/128` |
| Unspecified | `0.0.0.0/8`, `::/128` |
| Link-local | `169.254.0.0/16`, `fe80::/10` |
| Multicast | `224.0.0.0/4`, `ff00::/8` |
| Reserved | `240.0.0.0/4`, `::/3`, `4000::/2`, `8000::/2`, `c000::/3`, `e000::/4`, `f000::/5`, `f800::/6`, `fe00::/9` |

Private addresses (`10.x`, `172.16.x` to `172.31.x`, `192.168.x`, `fd..`) and carrier-grade NAT (`100.64.0.0/10`) are allowed, so a camera on your network needs no extra settings.

- **One lookup.** The app connects only to an address that it has checked. If a name has several, it tries them in turn. A proxy from the environment of the container (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`) is not used for the camera, because it would look up the name again.
- **Redirects are not followed.** If the camera answers with a redirect, enter the final address.
- **MQTT connection test.** The same ranges are refused, except for the broker that is already saved. For a broker on the same host, save the address first and test it afterwards.
- **Upgrading.** If your camera URL uses a refused address or a redirect, readings stop and the dashboard shows "The camera address is not allowed" with the reason and a link to the setting. Previous values are kept. For a camera or image server on the same host, enter the LAN address of the host instead of `localhost`. A camera that can only be reached through a proxy cannot be used any more.

### Size and time limits

| What | Limit |
|------|-------|
| Request to the web UI or API, for example a submitted image or the configuration | 10 MB |
| Training data ZIP | 200 MB; at most 100,000 files and 1024 MB of unpacked images |
| Login and setup form | 16 KB |
| Answer of the camera | 32 MB |
| Prune preview and mislabel scan waiting for confirmation | 30 minutes |

A larger request is refused with HTTP 413 and nothing is stored. A larger answer of the camera counts as a failed reading, and Home names the reason; real cameras send far less, a JPEG with 12 megapixels has up to about 10 MB. ZIP files with a password or with another compression than Deflate are refused. After 30 minutes, run the preview or scan again. The limits cannot be configured.

### Embedding in Home Assistant

By default no other site may show the web UI in a frame, not even another port of the same host. To embed it, for example as a *Webpage* dashboard or card, list the address of Home Assistant exactly as it appears in the address bar of your browser, without a path:

```yaml
security:
  frame_ancestors:
    - "http://homeassistant.local:8123"
```

Saving this in the config editor applies at once; reload the Home Assistant page. If you open Home Assistant under several addresses, list each one. Wildcards are not supported. An entry that is not an address like the one above is ignored, and the log names it.

**The login must also work inside the frame.** Browsers keep the session cookie from a frame that belongs to a different site, and then the frame shows the login page again and again, even with the correct password. It works if both addresses use the same scheme (`http` or `https`) and one of these applies:

- They have the same host name or IP address and differ only in the port, for example `http://192.168.x.x:8123` and `http://192.168.x.x:8001`.
- They are names under the same domain, for example `ha.example.org` and `meter.example.org` behind a reverse proxy. Names ending in `.local` do not count: `homeassistant.local` and `meter.local` are different sites.

A Home Assistant opened over `https` cannot embed a page served over plain `http`. If none of this fits your setup, link to the web UI instead, or use the MQTT entities in Home Assistant, which need no login.

**Upgrading.** Earlier versions could be embedded without a setting. After the update, an embedded dashboard stays empty or shows that the connection was refused until you add the address of Home Assistant to `security.frame_ancestors` as described above. Readings and the MQTT entities are not affected.

### Forgot the admin password

Run the recovery command inside the container. It asks for a new password, logs out every session and needs no restart:

```bash
docker exec -it -u watermeter <container> python3 -m watermeter set-password
```

Running the command without `-u watermeter` also works, because the file is handed back to the app user afterwards. As an alternative, delete `./data/auth.json` on the host; the setup page then returns, and anyone who can open the page can set a new password, so do this only on a network you trust. If you use a password seed, restart the container after deleting the file.

If `auth.json` is damaged or unreadable, the web UI answers HTTP 503 until the file is fixed or deleted; `/health` keeps working.

## Labeling images

The Label page shows one unlabeled image after the other, digits before dials. A complete value is saved at once and the next image appears. The keypad works with mouse and touch, the keyboard does the same:

| Key | Effect |
|-----|--------|
| `0` to `9` | Digit: saves it. Dial: first the whole number, then the tenth, so `3` `7` saves 3.7 |
| `N` | Digit that cannot be read: saves NAN |
| `Backspace` | Dial: clears the first digit |
| `Enter` | Uses the suggested value, if the image has one |
| `U` | Undo |
| `S` | Skip: the image stays unlabeled and comes back after the others |
| `D` | Deletes an unusable image |

Undo takes back the last label or deletion and shows that image again. Only one step can be undone. It still works after a reload in the same browser tab, but not once another image was labeled or deleted.

If new images cannot be saved, for example because the disk is full, the page says so in one line. Readings go on, and images are saved again as soon as that works.

For a quarter of a second after a new image appears, entries are ignored, so a double tap does not label an image you have not seen.

### Collecting images

Images of uncertain readings are saved by themselves, at most one per hour and position. To collect images of all readings, set `inference.data_collection.enabled: true` in the configuration and restart the container. The images appear on the Label page with the value that was read as a suggestion.

- **What is kept.** An image is left out only if there is already one of the same digit or dial, with the same reading, that looks the same. So a standing meter adds nothing. In a test with one reading per minute, 15 hours gave 132 dial images and 6 digit images, about 4 MB per day. A camera with more noise gives more.
- **No limit per class.** `quota_per_class` and `dedup_threshold` have no effect any more and can stay in the configuration. `dedup_enabled: false` keeps every image: over 100 MB and thousands of images a day at one reading per minute.
- **Disk space.** The collection pauses while less than 2 GB is free where the training images are, and the Label page says so. Readings go on, and uncertain images are still saved.
- **Starting again.** A view that you labelled or deleted is not collected a second time. If you empty the folder to start over, restart the container.
- **Dials.** The file name keeps the exact reading, such as 3.47, and the page suggests the class 3.4. Regression models are trained with the exact value if you accept the suggestion, classification models with the class.

**Upgrading.** Nothing is moved or deleted, and starting the container no longer deletes images that look similar. Dial images that an earlier version collected have labels that are 0.05 too low on average. If you go back to an earlier version, switch the collection off and set `low_confidence.dedup_enabled: false` first: its clean-up at the start deletes most of the collected images otherwise. Classification models for dials with steps of 0.1 or 0.2 were trained with some images in the class below; train them again to correct that.

### Labelling dials by the calibration

With [calibrated dials](#calibrating-the-dials) the app can label dial images for the training itself. It needs archived camera images: set `alignment.archive_raw_images: true` in the configuration and let the app read for some days. The archive takes about 160 MB a day at one reading per minute and keeps `alignment.archive_max_age_days` days (7). Then open *Add data* on the Training page and select *Label archived images*. A run uses at most 2000 images, spread over the whole archive, and takes half an hour or more. Readings go on.

- **Nobody checks these labels.** A dial is left out if it has no calibration that fits, if its needle is hard to see, or if it contradicts the next faster dial by more than 0.1. The fastest dial cannot be checked that way; only an error of more than about 1 is noticed. If the page says that the calibration of a dial does not fit, calibrate again before you train.
- **What is kept.** Every different view once, as in the collection. In a test, 875 images of 15 hours gave 117 dial images. A second run adds only what is new. Slow dials need an archive of many days.
- **Correcting one.** Send it to labelling on the Explore page and label it. It then counts as labelled by you. An image that you only delete can come back with the next run.
- **After a new calibration** the images stay until the next run, which replaces them. Views whose archived images are gone by then are lost.
- **After moving the camera** a run only uses archived images taken since then, that is since the first reference image of the new position. The page says how many are left out.
- **Taking it back.** *Delete these images* deletes all images that the calibration labelled, and no others. They have `_by=calibration-` and the time of the calibration in their name.
- **One at a time.** During a run no training, benchmark or calibration can be started, and the other way round.

## Key API Endpoints

All endpoints below except `/health` need a logged-in session (see [Authentication](#authentication)).

```
GET  /api/status                          Current reading and system state (full JSON)
GET  /api/accepted-reading                Value the next reading is checked against, one decimal per dial, and the suggestion for a correction
POST /api/trigger                         Trigger an immediate reading cycle
POST /api/roi/suggest-view                Calculate lens, rotation and tilt from the reference image; saves nothing
POST /api/roi/find-regions                Calculate the correction and find digits, dials and markers; saves nothing
POST /api/roi/setup                       Save the correction, markers, digits and dials in one step; what is null stays
POST /api/roi/view                        Save lens, rotation and tilt in one step, and move the regions along
POST /api/arrows/calibrate                Calibrate the arrow dials from the raw-image archive
GET  /api/arrows/calibration              Current arrow calibration and its report
GET  /api/calibration/status              Calibration tab: collection, job and per-dial summary
POST /api/calibration/collect/start       Start collecting calibration frames {type: hours|frames, value}
POST /api/calibration/run                 Calibrate from the collected frames
GET  /api/camera-position                Was the camera moved? What the pages say about it
POST /api/camera-position/answer         Answer to that question {moved: true|false, view}
GET  /api/training-data/calibrated/status Labels of the calibration: progress, last result, number of images
POST /api/training-data/calibrated/start  Label archived dial images by the calibration
POST /api/training-data/calibrated/stop   Stop that and keep what was saved
DELETE /api/training-data/calibrated      Delete all images labelled by the calibration
POST /api/config/arrows-mode              Switch the arrow reading mode {mode}
POST /api/config/refresh-interval         Set how often Home refreshes {seconds}, 2 to 60
POST /api/set-value                       Manually override the meter value (applied after a running reading; 500 with applied: true if it could not be stored)
POST /api/reset                           Forget the previous value after a meter replacement (applied after a running reading)
POST /api/training/start                  Enqueue a training job
GET  /api/models/architectures            Suggested architectures; with ?q= all matches. Objects with name, group, facts and text (before: only names)
GET  /api/models                          Models; active_models (what reads, null if no model does), configured_models (paths in the config), readers (method and problem)
POST /api/models/{type}/{id}/activate     Save a model in the config; in_use says whether it reads now, message why not
GET  /api/training/status                 Current training and benchmark status
GET  /health                              Health check
```

There are 45+ endpoints in total. The interactive API pages are disabled; the route modules under `watermeter/routes/` are the reference.

## Development

### Local Environment

The dev environment is a [uv](https://docs.astral.sh/uv/)-managed `.venv` (Python 3.11 or newer, which OpenVINO 2026.5 needs; the image and CI use 3.12):

```bash
./setup.sh
# or manually:
uv venv .venv && uv pip install -r requirements.txt -r requirements-dev.txt
```

### Debug Container

`debug.sh` builds the image from the working tree and runs it on port 8002. Run it again after a code change:

```bash
bash debug.sh --detach           # run in the background
bash debug.sh --purge-models     # wipe the debug models directory first
# Access at http://localhost:8002
```

With `--detach` the container also starts again after a crash or a reboot of the host. Stop it with `docker stop watermeter-dashboard-debug`.

The debug container keeps its state in `data_debug/`. To pick the admin password yourself, start it with `WATERMETER_ADMIN_PASSWORD=<your password> bash debug.sh --detach` (also read from `.env`). The value is passed through to the container and applies only while `data_debug/auth.json` does not exist; otherwise open the page and use the setup form, or reset it with `docker exec -it -u watermeter watermeter-dashboard-debug python3 -m watermeter set-password`. `WATERMETER_SETUP_TOKEN_REQUIRED` is passed through as well.

### Clean-Install Test Container

`debug_clean.sh` tests the first-boot experience in an ephemeral container on port 8003. It has no persistent volumes, serves `tests/fixtures/meter_snapshot.jpg` through an nginx sidecar as the image source, and removes its containers and network on exit:

```bash
bash debug_clean.sh              # foreground; cleans up on exit
bash debug_clean.sh --detach     # background; stop manually (see script output)
bash debug_clean.sh --setup      # no seeded password: shows the real first-boot setup page at /setup
bash debug_clean.sh --image=watermeter-test   # build and run another tag; watermeter-dashboard stays as it is
```

By default the script seeds a fresh random admin password and prints it ("Admin password for this throwaway instance"); the container has no volumes, so the password disappears with it. With `--setup` nothing is seeded and you set the password on the setup page, exactly as a new user would.

### Tests

```bash
# Unit tests (no running container required)
.venv/bin/python -m pytest tests/unit/

# Integration tests (need Docker; plain pytest deselects them, so pass -m integration)
.venv/bin/python -m pytest tests/integration -m integration
```

Without `--base-url` the integration tests build the image, start their own container and seed it with a random per-run admin password. To test an already running instance, pass its URL and password:

```bash
WATERMETER_TEST_PASSWORD=<admin password> \
  .venv/bin/python -m pytest tests/integration -m integration --base-url=http://localhost:8002
# or: --admin-password <admin password> (falls back to WATERMETER_ADMIN_PASSWORD)
```

When the password is missing or rejected, the tests that need a login are skipped with a message naming these options; two tests that check the unauthenticated behavior still run.

A self-started container gets a slice of the local ground truth (20 images per class) so that training finishes quickly without a GPU. `WATERMETER_TEST_IMAGES_PER_CLASS` changes the slice (`0` = everything) and `WATERMETER_TEST_TRAINING_TIMEOUT` the limit per training job in seconds (default 300).

Besides the unit and integration tests there are regression tests (`tests/regression/`) and a check of the model export (`tests/export/`).

### Linting

```bash
uvx ruff check watermeter/
uvx black watermeter/
```

### One-Shot Mode

Run a single inference pass without starting the full service. The image is fetched from `images.src` in the given config file:

```bash
python -m watermeter --one-shot --config config.yaml
```

Exit code 0 on success, 1 on any failure. Prints the computed meter reading to stdout.

## Architecture

- **Backend**: FastAPI with async support and lifespan-managed subsystems
- **Inference**: OpenVINO Runtime (CPU/Intel GPU), hot-reloadable without service restart
- **Training**: PyTorch + timm pretrained models; exported to OpenVINO IR format
- **Frontend**: HTMX + vanilla JavaScript, Jinja2 templates
- **Storage**: File-based — JSON state, YAML config (comment-preserving via ruamel.yaml), trained model directories
- **Messaging**: MQTT via paho-mqtt v2 for Home Assistant integration and external triggers
- **Deployment**: Docker Compose

### Directory Structure

```
watermeter/
├── app.py                    # FastAPI application factory
├── watermeter_service.py     # Core service: reading pipeline, inference
├── inference.py              # OpenVINO inference engine (classification + regression)
├── recognition.py            # Recognition beside the web UI, with a time limit
├── training_manager.py       # Training job orchestration + benchmark
├── training_core.py          # Low-level training primitives
├── model_manager.py          # Model metadata and lifecycle
├── model_outputs.py          # Kind and classes of a model, from its outputs
├── config_utils.py           # YAML config read/write (ruamel.yaml)
├── persistence.py            # State persistence (JSON)
├── json_files.py             # Safe writing of JSON files, damaged ones are put aside
├── correction.py             # Correction of an unsure dial by the dial before it
├── plausibility.py           # Temporal plausibility checks
├── whole_number.py           # Whole m³ from digit wheels, dials and the last value
├── confirmation.py           # HA user confirmation flow
├── mqtt_publisher.py         # MQTT publishing + HA auto-discovery
├── image_pipeline.py         # Image preprocessing pipeline
├── picture_geometry.py       # Correction of the image (lens, tilt, rotation), and where a point goes
├── view_suggestion.py        # Calculates the correction from the scale marks of the dials
├── view_change.py            # Saves a correction, new regions or both, and moves kept regions along
├── region_search.py          # Finds digits, dials and markers in the corrected reference image
├── region_result.py          # Compares them with the saved regions, and the texts about it
├── rate_tracker.py           # Flow rate tracking
├── leak_detector.py          # Leak detection logic
├── meter_state.py            # Meter state dataclass
├── scheduling.py             # Cyclic trigger scheduling
├── position_utils.py         # ROI position geometry
├── training_images.py        # Images of a reading for the training, errors stay in there
├── low_confidence_capture.py # Auto-save uncertain readings
├── dial_confidence.py        # Confidence of regression dial models
├── synthetic_generator.py    # Synthetic training data generation
├── oneshot.py                # One-shot CLI inference mode
├── photo_master.py           # Camera image acquisition
├── archive_labels.py         # Labels archived dial images by the calibration
├── camera_position.py        # Notices a moved camera, and what belongs to which position
├── data_collector.py         # Collects images of all readings for the training
├── image_filter.py           # Which training images are duplicates
├── routes/                   # FastAPI route modules
│   ├── config.py             # Config CRUD
│   ├── label.py              # Labeling endpoints
│   ├── models.py             # Model management
│   ├── mqtt.py               # MQTT config
│   ├── pages.py              # HTML page routes
│   ├── roi.py                # ROI configuration
│   ├── service.py            # Service control
│   ├── synthetic.py          # Synthetic data endpoints
│   └── training.py           # Training control
├── templates/                # Jinja2 HTML templates
│   ├── dashboard.html
│   ├── training.html
│   ├── label.html
│   ├── roi_config.html
│   ├── config_editor.html
│   └── ...
└── static/                   # CSS, JavaScript
    ├── zaehlwerk.css        # Design tokens, shared components
    ├── pages.css            # Styles of single pages
    ├── training.js
    ├── roi-config.js
    └── ...
scripts/
├── fetch_upstream_data.sh    # Download upstream training data
├── tune_synthetic.py         # Synthetic generation tuning
└── backfill_training_samples.py
tests/
├── unit/                     # no running container needed
├── integration/              # needs Docker or a running container
├── regression/               # bugs that must not come back
└── export/                   # model export
```

## Docker Volumes

| Host path | Container path | Purpose |
|-----------|---------------|---------|
| `./config` | `/config` | Configuration files (`config.yaml` — auto-created on first run) |
| `./data` | `/data` | Persistent state (`state.json`, readings history, `auth.json` with the admin password hash and session secret) |
| `./models` | `/app/models` | Trained model binaries and metadata |
| `./training/digits` | `/training/digits` | Digit training data (`input/`, `ground_truth/`, `undo/` for the last labelling step) |
| `./training/arrows` | `/training/arrows` | Arrow training data (`input/`, `ground_truth/`, `undo/`) |
| `hf_cache` (named) | `/app/.cache/huggingface` | Hugging Face pretrained weight cache |

## Optional: Intel GPU Acceleration

To enable GPU inference:

1. Check the GPU device exists: `ls -l /dev/dri/renderD128`
2. Get the render group ID: `stat -c "%g" /dev/dri/renderD128`
3. Uncomment `devices` and `group_add` sections in `docker-compose.yml`
4. Update the group ID to match your system
5. Restart the container: `docker compose up -d`

Alternatively, use `docker-compose.gpu.yml` which pre-configures the GPU device.

## Optional: Local MQTT Broker

If you do not have an existing MQTT broker, uncomment the `mosquitto` service block in `docker-compose.yml` to run Eclipse Mosquitto alongside the watermeter service.

## Utility Scripts

| Script | Purpose |
|--------|---------|
| `debug.sh` | Build the image and launch the debug container on port 8002 (`--detach`, `--purge-models`); passes `WATERMETER_ADMIN_PASSWORD` through |
| `debug_clean.sh` | Ephemeral first-boot test container on port 8003 with an nginx stub image source; no volumes, cleaned up on exit; prints a throwaway admin password (`--setup` shows the real setup page instead) |
| `scripts/auth_browser_check.py` | Drives Chrome through login, logout, session loss and password change on throwaway containers (usage in the file header) |
| `scripts/dashboard_health_check.py` | Drives Chrome through connection loss, updates and the fault state of Home on throwaway containers (usage in the file header). The Docker workflow runs it before it pushes the image |
| `scripts/health_check.py` | Replays camera, broker and service outages against a throwaway broker and Home Assistant |
| `setup.sh` | Create `.venv` and install `requirements.txt` + `requirements-dev.txt` via `uv` |
| `scripts/fetch_upstream_data.sh` | Download upstream training data from jomjol/AI-on-the-edge-device (see `DATA_PROVENANCE.md`) |

## Data Provenance

Shipped model weights and bundled training samples are licensed under AGPL-3.0. Upstream training data from the [jomjol/AI-on-the-edge-device](https://github.com/jomjol/AI-on-the-edge-device) project must be fetched separately using `scripts/fetch_upstream_data.sh`.

See `DATA_PROVENANCE.md` for full details on dataset origins, licenses, and attribution.

## TODO

Known documentation gaps:

- [ ] Detailed leak detection configuration guide
- [ ] User confirmation flow walkthrough
- [ ] Complete API endpoint documentation (the interactive API pages are disabled; see `watermeter/routes/` for now)

## License

This project is licensed under the [GNU Affero General Public License v3.0](LICENSE).

## Acknowledgments

Inspired by [jomjol/AI-on-the-edge-device](https://github.com/jomjol/AI-on-the-edge-device) — analog water/gas meter reading with ESP32-CAM. This project reimplements the core concept with modern ML tools and a web-based training workflow.
