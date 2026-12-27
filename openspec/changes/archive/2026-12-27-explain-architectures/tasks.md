# Tasks

Containers use names starting with `pa-`, ports 8005 to 8007 and their own image tag. The trial on 8002 is not touched.

## 1. Facts and texts on the server (D1 to D6)

- [x] 1.1 `architecture_facts.py` and its step in the `Dockerfile`. Verify: the image builds without network in this step; the file has about 940 entries and all suggestions; the next build takes the layer from the cache; a missing suggestion stops the build
- [x] 1.2 `architectures.py`: suggestions, times, family sentences, place in the family, licences, search. Unit tests with a small facts file: each kind of row, order, spelling with spaces, hyphens and capitals, no limit, missing and damaged file
- [x] 1.3 A test for the family sentences: every order they state agrees with the sizes counted by timm, and every start matches at least two names
- [x] 1.4 Route: suggestions, matches, 503. Update `tests/integration/test_models.py`, and `test_job_guard.py`, which reads the suggestions from the script
- [x] 1.5 README: number of suggestions, answer of the API

## 2. Training page (D2, D7)

- [x] 2.1 `training.js`: suggestions from the server, rows, number of matches, status line, group buttons, failure of the request. Keep the labels of the former suggestions. Verify in a check with node: rows, names of all former and new suggestions, late answers, no answer
- [x] 2.2 `training.html`, `pages.css`: note about size and time below both fields, status line, height of the list
- [x] 2.3 `backlog.md`: A11Y-10 is done

## 3. Check of the whole

- [x] 3.1 Throwaway container in the browser at 1280 and 360 px, light and dark: suggestions, "repvgg", "resnet", `vit_tiny`, `convnextv2`, no match; keyboard only; add groups to a matrix; look at the screenshots
- [x] 3.2 In this container: a short training with a new suggestion and generated images, if the weights can be downloaded; otherwise the export of all suggestions without weights
- [x] 3.3 Unit and regression tests, ruff, `openspec validate --all --strict`
