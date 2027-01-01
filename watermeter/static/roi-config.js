        // ROI page: the camera image with its regions, and the setup steps beside it.
        // One step is open at a time. Each is saved on its own, so changing one keeps the others.

        const page = document.getElementById('roi-page');
        window.setupMode = page.dataset.setup === 'true';

        /** Text below the controls of a step; a fault is inverted. */
        function showStepMessage(id, text, fault) {
            const el = document.getElementById(id);
            el.textContent = text;
            el.className = text ? (fault ? 'wm-status fault' : 'wm-status') : '';
        }

        // ============================================================
        // Camera
        // ============================================================
        async function testImageSource() {
            const input = document.getElementById('image-source-url');
            const url = input.value.trim();
            const btn = document.getElementById('test-image-btn');

            if (!url) {
                showStepMessage('image-source-status', 'Enter the address of the camera image.', true);
                input.focus();
                return;
            }

            btn.disabled = true;
            btn.textContent = 'Testing';
            showStepMessage('image-source-status', 'Connecting to the camera');

            try {
                const resp = await fetch('/api/roi/image-source', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({url})
                });
                const data = await resp.json();

                if (data.success) {
                    showStepMessage('image-source-status', '');
                    input.value = input.defaultValue = data.url;
                    document.getElementById('image-source-secret-hint').hidden = !data.secret_stored;
                    showReference(data.reference_image);
                    cameraReady = true;
                    loadImage();
                    readAllRegions();
                    stepSaved('camera');
                } else {
                    showStepMessage('image-source-status', data.message, true);
                }
            } catch (e) {
                showStepMessage('image-source-status', 'Connection failed: ' + e.message, true);
            } finally {
                btn.disabled = false;
                btn.textContent = 'Test and save';
            }
        }

        // ============================================================
        // Canvas & Image State
        // ============================================================
        const canvas = document.getElementById('roi-canvas');
        const ctx = canvas.getContext('2d');
        const loadingIndicator = document.getElementById('loading-indicator');
        const reloadBtn = document.getElementById('reload-btn');

        let image = null;
        let imageLoaded = false;
        let pendingImage = null;  // the load requested last

        // ============================================================
        // Overlay System
        // ============================================================
        function emptyRegion() {
            return { x: 0, y: 0, width: 0.1, height: 0.1, defined: false, prediction: null, confidence: null, image: null };
        }

        const overlays = {
            mode: null,  // 'marker_select', 'digit_select', 'analog_select', 'find_select' (find-regions.js), null
            correctionStep: false,
            correctionClick: null,  // {x, y} in canvas pixels when user clicks during correctionStep
            mouse: { x: null, y: null, active: false },

            // Marker selection state
            selectingMarkerIndex: null,
            dragStart: null,
            dragEnd: null,

            // Marker boxes (normalized 0-1)
            markers: [emptyRegion(), emptyRegion()],

            // Digit selection state
            selectingDigitIndex: null,
            digits: [],  // Array of { x, y, width, height, defined, prediction, confidence, image, state }

            // Analog selection state
            selectingAnalogIndex: null,
            analogs: []  // Array of { x, y, width, height, defined, prediction, confidence, image, state }
        };

        function setOverlayMode(mode) {
            overlays.mode = mode;
            overlays.dragStart = null;
            overlays.dragEnd = null;
            canvas.style.cursor = (mode || overlays.correctionStep) ? 'crosshair' : 'default';
            canvas.classList.toggle('drawing', !!mode);  // a finger draws then instead of scrolling
            const index = { marker_select: overlays.selectingMarkerIndex, digit_select: overlays.selectingDigitIndex,
                analog_select: overlays.selectingAnalogIndex }[mode];
            document.querySelectorAll('[data-draw]').forEach((button) => {
                const drawing = `${button.dataset.draw}_select` === mode && Number(button.dataset.index) === index;
                button.setAttribute('aria-pressed', String(drawing));
            });
            if (!mode) showHint('');
            window.wmFind?.modeChanged(mode);
            render();
        }

        function showHint(text) {
            document.getElementById('roi-hint').textContent = text;
        }

        /** Start drawing a region: says what to do and brings the image into view on a phone. */
        function startDrawing(mode, name) {
            setOverlayMode(mode);
            showHint(`Drag a box around ${name} in the image. Select Draw ${name} again to stop.`);
            canvas.scrollIntoView({ block: 'nearest' });
        }

        /** The server stores four decimals: finer than one pixel of the image. */
        function roundShare(value) {
            return Number(value.toFixed(4));
        }

        /** The pixel where the server cuts for this share of the image: it cuts off, and so does this. */
        function shareToPixel(share, size) {
            return Math.floor(share * size);
        }

        /** The smallest share with four decimals that the server cuts at this pixel. */
        function pixelToShare(pixel, size) {
            const share = Math.ceil(pixel / size * 1e4 - 1e-6) / 1e4;
            return Math.floor(share * size) < pixel ? roundShare(share + 1e-4) : share;
        }

        function getCanvasCoordinates(event) {
            const rect = canvas.getBoundingClientRect();
            const scaleX = canvas.width / rect.width;
            const scaleY = canvas.height / rect.height;
            // The pointer can leave the image during a drag
            return {
                x: Math.min(Math.max((event.clientX - rect.left) * scaleX, 0), canvas.width),
                y: Math.min(Math.max((event.clientY - rect.top) * scaleY, 0), canvas.height)
            };
        }

        // Mouse, pen and touch
        canvas.addEventListener('pointermove', function(event) {
            if (!overlays.mode && !overlays.correctionStep) return;
            const coords = getCanvasCoordinates(event);
            overlays.mouse.x = coords.x;
            overlays.mouse.y = coords.y;
            overlays.mouse.active = true;

            // Update drag end if dragging
            if (overlays.mode && overlays.dragStart) {
                overlays.dragEnd = { x: coords.x, y: coords.y };
            }

            render();
        });

        canvas.addEventListener('pointerleave', function() {
            overlays.mouse.active = false;
            render();
        });

        canvas.addEventListener('pointerdown', function(event) {
            if (!overlays.mode) return;
            if (!imageLoaded || !event.isPrimary || event.button !== 0) return;
            canvas.setPointerCapture(event.pointerId);  // the drag may end outside the image
            const coords = getCanvasCoordinates(event);
            overlays.dragStart = { x: coords.x, y: coords.y };
            overlays.dragEnd = { x: coords.x, y: coords.y };
        });

        // The system took the pointer away, for example for a gesture
        canvas.addEventListener('pointercancel', function() {
            overlays.dragStart = null;
            overlays.dragEnd = null;
            render();
        });

        document.addEventListener('keydown', function(event) {
            if (event.key === 'Escape' && overlays.mode) setOverlayMode(null);
        });

        canvas.addEventListener('pointerup', function(event) {
            if (!overlays.dragStart || !overlays.mode) return;

            overlays.dragEnd = getCanvasCoordinates(event);

            // Calculate normalized box
            const x1 = Math.min(overlays.dragStart.x, overlays.dragEnd.x);
            const y1 = Math.min(overlays.dragStart.y, overlays.dragEnd.y);
            const x2 = Math.max(overlays.dragStart.x, overlays.dragEnd.x);
            const y2 = Math.max(overlays.dragStart.y, overlays.dragEnd.y);

            const width = x2 - x1;
            const height = y2 - y1;

            let currentMode = overlays.mode;
            let currentIdx = null;

            if (event.pointerType === 'touch') overlays.mouse.active = false;  // a finger does not hover

            // Only accept if box is larger than 10px
            if (width <= 10 || height <= 10) {
                overlays.dragStart = null;
                overlays.dragEnd = null;
                showHint('That box was too small. Drag from one corner to the opposite one.');
                render();
                return;
            }

            // Calculate and round normalized coordinates
            const normX = pixelToShare(Math.round(x1), canvas.width);
            const normY = pixelToShare(Math.round(y1), canvas.height);
            const normW = pixelToShare(Math.round(width), canvas.width);
            const normH = pixelToShare(Math.round(height), canvas.height);

            if (overlays.mode === 'find_select') {
                window.wmFind.drawn({ x: normX, y: normY, width: normW, height: normH });
                return;
            }
            if (overlays.mode === 'marker_select') {
                currentIdx = overlays.selectingMarkerIndex;
                overlays.markers[currentIdx] = {
                    x: normX,
                    y: normY,
                    width: normW,
                    height: normH,
                    defined: true
                };
                updateMarkerInputs(currentIdx);
                updateMarkerPreview(currentIdx);
                overlays.selectingMarkerIndex = null;
            } else if (overlays.mode === 'digit_select') {
                currentIdx = overlays.selectingDigitIndex;
                overlays.digits[currentIdx] = {
                    ...emptyRegion(),
                    x: normX,
                    y: normY,
                    width: normW,
                    height: normH,
                    defined: true
                };
                updateDigitInputs(currentIdx);
                runDigitInference(currentIdx);
                overlays.selectingDigitIndex = null;
            } else if (overlays.mode === 'analog_select') {
                currentIdx = overlays.selectingAnalogIndex;
                overlays.analogs[currentIdx] = {
                    ...emptyRegion(),
                    x: normX,
                    y: normY,
                    width: normW,
                    height: normH,
                    defined: true
                };
                updateAnalogInputs(currentIdx);
                runAnalogInference(currentIdx);
                overlays.selectingAnalogIndex = null;
            }

            overlays.dragStart = null;
            overlays.dragEnd = null;

            // Auto-advance to next undefined ROI
            if (currentIdx !== null) {
                if (currentMode === 'marker_select') {
                    // Find next undefined marker
                    const nextIdx = overlays.markers.findIndex((m, i) => i > currentIdx && !m.defined);
                    if (nextIdx !== -1) {
                        selectMarkerInPicture(nextIdx);
                        return;
                    }
                } else if (currentMode === 'digit_select') {
                    // Find next undefined digit
                    const nextIdx = overlays.digits.findIndex((d, i) => i > currentIdx && !d.defined);
                    if (nextIdx !== -1) {
                        selectDigitInPicture(nextIdx);
                        return;
                    }
                } else if (currentMode === 'analog_select') {
                    // Find next undefined analog
                    const nextIdx = overlays.analogs.findIndex((a, i) => i > currentIdx && !a.defined);
                    if (nextIdx !== -1) {
                        selectAnalogInPicture(nextIdx);
                        return;
                    }
                }
            }

            setOverlayMode(null);
            const regions = { marker_select: overlays.markers, digit_select: overlays.digits, analog_select: overlays.analogs };
            if (regions[currentMode].every((region) => region.defined)) showHint('Every region is drawn. Check them, then save.');
        });

        canvas.addEventListener('click', function(event) {
            if (!overlays.correctionStep) return;
            const coords = getCanvasCoordinates(event);
            overlays.correctionClick = { x: coords.x, y: coords.y };
            render();
        });

        // ============================================================
        // Drawing Functions
        // ============================================================

        // The same in both themes: the image is the ground, not the page. Each line lies on a dark one (D13)
        const OVERLAY_COLOR = '#86c8d1';
        const OVERLAY_OUTLINE = '#0c2024';
        const OVERLAY_FILL = 'rgba(134, 200, 209, 0.22)';

        /** Image pixels per pixel on screen: lines and names keep their size at every width. */
        function screenScale() {
            return canvas.clientWidth ? canvas.width / canvas.clientWidth : 1;
        }

        /** Stroke the current path with a dark outline; width in pixels on screen. */
        function strokeOutlined(width, dashed) {
            const scale = screenScale();
            ctx.setLineDash([]);
            ctx.strokeStyle = OVERLAY_OUTLINE;
            ctx.lineWidth = (width + 2) * scale;
            ctx.stroke();
            if (dashed) ctx.setLineDash([5 * scale, 5 * scale]);
            ctx.strokeStyle = OVERLAY_COLOR;
            ctx.lineWidth = width * scale;
            ctx.stroke();
        }

        function drawCrosshair(x, y, dashed, showCircle) {
            ctx.save();
            ctx.beginPath();
            ctx.moveTo(0, y);
            ctx.lineTo(canvas.width, y);
            ctx.moveTo(x, 0);
            ctx.lineTo(x, canvas.height);
            if (showCircle) {
                const radius = 10 * screenScale();
                ctx.moveTo(x + radius, y);
                ctx.arc(x, y, radius, 0, 2 * Math.PI);
            }
            strokeOutlined(1, dashed);
            ctx.restore();
        }

        /** Outline and name of a region; the regions of the open step are filled too. Dashed: it is not used. */
        function drawBox(region, label, active, drawAlignmentHelpers = false, dashed = false) {
            const x = region.x * canvas.width;
            const y = region.y * canvas.height;
            const w = region.width * canvas.width;
            const h = region.height * canvas.height;
            const scale = screenScale();

            ctx.save();
            ctx.beginPath();
            ctx.rect(x, y, w, h);
            if (active) {
                ctx.fillStyle = OVERLAY_FILL;
                ctx.fill();
            }
            strokeOutlined(dashed ? 1 : 2, dashed);

            // Circle and cross for the alignment of a dial
            if (drawAlignmentHelpers) {
                const cx = x + w / 2;
                const cy = y + h / 2;
                ctx.beginPath();
                ctx.ellipse(cx, cy, Math.max(w / 2 - 2, 0), Math.max(h / 2 - 2, 0), 0, 0, 2 * Math.PI);
                ctx.moveTo(x + 2, cy);
                ctx.lineTo(x + w - 2, cy);
                ctx.moveTo(cx, y + 2);
                ctx.lineTo(cx, y + h - 2);
                strokeOutlined(1, true);
            }

            if (!label) {
                ctx.restore();
                return;
            }

            // The name stands above the region, or below it at the upper edge, so that it covers nothing inside
            ctx.font = `700 ${13 * scale}px B612, sans-serif`;
            const height = 18 * scale;
            const width = ctx.measureText(label).width + 6 * scale;
            const left = Math.min(Math.max(x, 0), Math.max(canvas.width - width, 0));
            const top = y >= height ? y - height : Math.min(y + h, canvas.height - height);
            ctx.fillStyle = OVERLAY_OUTLINE;
            ctx.fillRect(left, top, width, height);
            ctx.fillStyle = OVERLAY_COLOR;
            ctx.textBaseline = 'middle';
            ctx.fillText(label, left + 3 * scale, top + height / 2 + scale);
            ctx.restore();
        }

        function render() {
            if (!imageLoaded) return;

            // Image is always the corrected version — display directly
            canvas.width = image.width;
            canvas.height = image.height;

            ctx.clearRect(0, 0, canvas.width, canvas.height);
            ctx.drawImage(image, 0, 0);

            // The open step last, so that its regions lie on top
            const layers = [
                ['markers', overlays.markers, 'M', false],
                ['digits', overlays.digits, 'D', false],
                ['analogs', overlays.analogs, 'A', true]
            ].sort((a, b) => (a[0] === activeStep) - (b[0] === activeStep));
            if (window.wmFind?.reviewing) window.wmFind.paint();
            else layers.forEach(([step, regions, letter, dial]) => {
                const active = step === activeStep;
                regions.forEach((region, i) => {
                    if (region.defined) drawBox(region, `${letter}${i + 1}`, active, dial && active);
                });
            });

            // Guides for the image correction
            if (overlays.correctionStep) {
                if (overlays.mouse.active) drawCrosshair(overlays.mouse.x, overlays.mouse.y, true, false);
                if (overlays.correctionClick) {
                    drawCrosshair(overlays.correctionClick.x, overlays.correctionClick.y, false, true);
                }
            }

            // Crosshair of the mouse, and the box while it is dragged
            if (overlays.mode && overlays.mouse.active && !overlays.dragStart) {
                drawCrosshair(overlays.mouse.x, overlays.mouse.y, true, false);
            }
            if (overlays.mode && overlays.dragStart && overlays.dragEnd) {
                ctx.save();
                ctx.beginPath();
                ctx.rect(
                    Math.min(overlays.dragStart.x, overlays.dragEnd.x),
                    Math.min(overlays.dragStart.y, overlays.dragEnd.y),
                    Math.abs(overlays.dragEnd.x - overlays.dragStart.x),
                    Math.abs(overlays.dragEnd.y - overlays.dragStart.y)
                );
                strokeOutlined(2, true);
                ctx.restore();
            }
        }

        window.addEventListener('resize', render);  // lines and names have a fixed size on screen

        // ============================================================
        // Regions: coordinate fields and what was read
        // ============================================================
        const COORDINATES = [['x', 'x', 'Left'], ['y', 'y', 'Top'], ['w', 'width', 'Width'], ['h', 'height', 'Height']];
        const MOVE_SIGNS = { x: ['\u2190', '\u2192'], y: ['\u2191', '\u2193'], w: ['\u2212', '+'], h: ['\u2212', '+'] };

        function updateRegionInputs(kind, index, region) {
            COORDINATES.forEach(([suffix, key]) => {
                const input = document.getElementById(`${kind}-${index + 1}-${suffix}`);
                input.value = region[key].toFixed(4);
                window.wmNumber.read(input);  // removes an earlier error
            });
        }

        /** The four fields as a region, or null after marking what is wrong. */
        function readRegionInputs(kind, index) {
            const values = {};
            let valid = true;
            COORDINATES.forEach(([suffix, key]) => {
                const input = document.getElementById(`${kind}-${index + 1}-${suffix}`);
                const value = window.wmNumber.read(input, { min: suffix === 'x' || suffix === 'y' ? 0 : 0.01, max: 1 });
                if (value === null) valid = false;
                values[key] = value === null ? null : roundShare(value);
            });
            if (!valid) return null;
            // Typed instead of drawn: the next drag must not replace it
            const drawn = { marker: overlays.selectingMarkerIndex, digit: overlays.selectingDigitIndex, analog: overlays.selectingAnalogIndex };
            if (overlays.mode === `${kind}_select` && drawn[kind] === index) setOverlayMode(null);
            return values;
        }

        /** Move an edge or the size of a region by whole pixels of the image, within the image. */
        function moveRegion(kind, index, suffix, pixels) {
            if (!imageLoaded) return;
            const field = (name) => document.getElementById(`${kind}-${index + 1}-${name}`);
            const values = readRegionInputs(kind, index);
            if (!values) return;
            const size = suffix === 'x' || suffix === 'w' ? canvas.width : canvas.height;
            const [, key] = COORDINATES.find(([name]) => name === suffix);
            const isSize = suffix === 'w' || suffix === 'h';
            const other = shareToPixel(values[{ x: 'width', w: 'x', y: 'height', h: 'y' }[suffix]], size);
            const lowest = isSize ? Math.ceil(0.01 * size) : 0;
            const pixel = Math.max(lowest, Math.min(shareToPixel(values[key], size) + pixels, size - other));
            field(suffix).value = pixelToShare(pixel, size).toFixed(4);
            FROM_INPUT[kind](index, READ_DELAY_MS);
        }

        // Holding a button or a key moves many times: the region is read once it rests
        const READ_DELAY_MS = 300;
        const readTimers = {};

        function readWhenResting(kind, index, read, delay) {
            const key = `${kind}-${index}`;
            clearTimeout(readTimers[key]);
            if (delay) readTimers[key] = setTimeout(read, delay);
            else read();
        }

        /** Nothing may be saved while a field shows something else than the drawing. */
        function refuseInvalidFields(step) {
            const input = document.querySelector(`#${step}-edit [aria-invalid="true"]`);
            if (!input) return false;
            input.closest('details').open = true;
            input.focus();
            showStepMessage(`${step}-message`, 'Correct the marked field first.', true);
            return true;
        }

        function regionText(region) {
            if (!region.defined) return 'Not drawn yet';
            if (region.state === 'reading') return 'Reading';
            if (region.state === 'no_model') return 'No model';
            if (region.state === 'failed') return 'Could not be read';
            if (region.prediction === null || region.prediction === undefined) return 'Not read yet';
            const text = /^nan$/i.test(region.prediction) ? 'Not readable' : String(region.prediction);
            return region.confidence < 0.5 ? `${text}, unsure (${(region.confidence * 100).toFixed(0)} %)` : text;
        }

        function cropImage(source, alt) {
            const img = document.createElement('img');
            img.src = source;
            img.alt = alt;
            return img;
        }

        /** The region as cut from the shown image, until the server has sent its own cut. */
        function cropFromCanvas(region) {
            const cropCanvas = document.createElement('canvas');
            cropCanvas.width = region.width * canvas.width;
            cropCanvas.height = region.height * canvas.height;
            // Image is always corrected (fisheye + rotation applied by backend)
            cropCanvas.getContext('2d').drawImage(
                image, region.x * canvas.width, region.y * canvas.height, cropCanvas.width, cropCanvas.height,
                0, 0, cropCanvas.width, cropCanvas.height
            );
            return cropCanvas.toDataURL();
        }

        function showPreview(kind, index, region, name) {
            const preview = document.getElementById(`${kind}-${index + 1}-preview`);
            if (!preview) return;  // the step is not open
            const source = region.image || (region.defined && imageLoaded ? cropFromCanvas(region) : null);
            if (source) preview.replaceChildren(cropImage(source, name));
            else preview.replaceChildren();
        }

        /** Result of a finished step: every region with its image and what was read. */
        function showRegionResults(kind, regions, letter) {
            document.getElementById(`${kind}s-result`).replaceChildren(...regions.map((region, i) => {
                const item = document.createElement('div');
                const name = document.createElement('b');
                const value = document.createElement('span');
                name.textContent = `${letter}${i + 1}`;
                value.textContent = regionText(region);
                value.className = region.confidence !== null && region.confidence < 0.5 ? 'unsure' : '';
                if (region.image) item.append(cropImage(region.image, ''));
                item.append(name, value);
                return item;
            }));
        }

        /** Markup of one digit or dial in its open step. All parts are numbers and fixed texts. */
        function regionBox(kind, i, name, place) {
            const id = `${kind}-${i + 1}`;
            const fields = COORDINATES.map(([suffix, , label]) => `
                        <div class="wm-field">
                            <label for="${id}-${suffix}"><span class="visually-hidden">${name}, </span>${label}</label>
                            <div class="wm-stepper">
                                <button type="button" class="wm-btn" data-move="${suffix}" data-pixels="-1" aria-label="${name}, ${label}: one pixel less">${MOVE_SIGNS[suffix][0]}</button>
                                <input type="text" inputmode="decimal" autocomplete="off" id="${id}-${suffix}" class="wm-input" data-move="${suffix}">
                                <button type="button" class="wm-btn" data-move="${suffix}" data-pixels="1" aria-label="${name}, ${label}: one pixel more">${MOVE_SIGNS[suffix][1]}</button>
                            </div>
                        </div>`).join('');
            return `
                <div class="region" id="${id}-box">
                    <div class="region-head">
                        <div class="region-preview" id="${id}-preview"></div>
                        <p><b>${name}</b> <span class="wm-muted">&times;${place}</span><br><span id="${id}-result"></span></p>
                        <button type="button" class="wm-btn small" data-draw="${kind}" data-index="${i}">Draw ${name}</button>
                    </div>
                    <details>
                        <summary>Coordinates of ${name}</summary>
                        <div class="region-fields" data-region="${kind}" data-index="${i}">${fields}
                        </div>
                        <p class="wm-muted region-help">One click is one pixel, with Shift ten. Hold to go on. The arrow keys work in a field too.</p>
                    </details>
                </div>`;
        }

        // ============================================================
        // Marker Functions
        // ============================================================
        function selectMarkerInPicture(index) {
            overlays.selectingMarkerIndex = index;
            startDrawing('marker_select', `M${index + 1}`);
        }

        function updateMarkerInputs(index) {
            updateRegionInputs('marker', index, overlays.markers[index]);
        }

        function updateMarkerFromInput(index) {
            const values = readRegionInputs('marker', index);
            if (!values) return;
            overlays.markers[index] = { ...emptyRegion(), ...values, defined: true };
            updateMarkerInputs(index);  // Update display with rounded values
            updateMarkerPreview(index);
            render();
        }

        function updateMarkerPreview(index) {
            showPreview('marker', index, overlays.markers[index], `Marker M${index + 1}`);
        }

        function showMarkerResults() {
            const t = Date.now();
            document.getElementById('markers-result').replaceChildren(...[1, 2].map((n) => {
                const item = document.createElement('div');
                const name = document.createElement('b');
                name.textContent = `M${n}`;
                const img = cropImage(`/api/roi/marker-image/${n}?t=${t}`, '');
                img.addEventListener('error', () => img.remove());
                item.append(img, name);
                return item;
            }));
        }

        async function saveMarkers() {
            const missing = overlays.markers.findIndex((m) => !m.defined);
            if (missing !== -1) {
                showStepMessage('markers-message', `Draw M${missing + 1} first.`, true);
                return;
            }
            if (refuseInvalidFields('markers')) return;
            const markers = overlays.markers.map(bounds);
            await saveStep('markers', '/api/roi/markers', { markers }, () => { saved.markers = markers; });
        }

        /** Post a step and go on if the server took it. */
        async function saveStep(step, url, body, onSaved) {
            const btn = document.getElementById(`save-${step}-btn`);
            const label = btn.textContent;
            btn.disabled = true;
            btn.textContent = 'Saving';
            showStepMessage(`${step}-message`, '');

            try {
                const response = await fetch(url, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body)
                });
                const data = await response.json();

                if (data.success) {
                    onSaved();
                    stepSaved(step);
                } else {
                    showStepMessage(`${step}-message`, 'Not saved. ' + data.message, true);
                }
            } catch (error) {
                showStepMessage(`${step}-message`, 'Not saved. ' + error.message, true);
            } finally {
                btn.disabled = false;
                btn.textContent = label;
            }
        }

        /** Ask the server what it reads in a region. An answer to an older drawing is dropped. */
        async function readRegion(regions, index, url, show, extra = {}) {
            const region = regions[index];
            if (!region || !region.defined) return;
            const request = region.request = {};
            const current = () => region.request === request;
            region.state = 'reading';
            show();

            try {
                const response = await fetch(url, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ ...bounds(region), ...extra })
                });
                const data = await response.json();
                if (!current()) return;

                region.prediction = null;
                region.confidence = null;
                if (!data.success) {
                    region.state = 'failed';
                } else {
                    region.image = `data:image/jpeg;base64,${data.image_base64}`;
                    region.state = data.no_model ? 'no_model' : 'read';
                    region.noNeedle = data.no_needle === true;
                    if (!data.no_model) {
                        region.prediction = data.prediction;
                        region.confidence = data.confidence;
                    }
                }
            } catch (error) {
                console.error('Inference error:', error);
                if (!current()) return;
                region.state = 'failed';
            }
            show();
        }

        /** After a new image or correction: what was read before belongs to the old one. */
        function readAllRegions() {
            overlays.digits.forEach((_, i) => runDigitInference(i));
            overlays.analogs.forEach((_, i) => runAnalogInference(i));
        }

        // ============================================================
        // Digit Functions
        // ============================================================
        function getDigitCount() {
            return parseInt(document.getElementById('digits-count').value) || 3;
        }

        function updateDigitBoxes() {
            const count = getDigitCount();

            // Resize digits array
            while (overlays.digits.length < count) overlays.digits.push(emptyRegion());
            overlays.digits.length = count;

            document.getElementById('digits-container').innerHTML = overlays.digits
                .map((_, i) => regionBox('digit', i, `D${i + 1}`, Math.pow(10, count - 1 - i))).join('');

            // Update inputs from existing data
            for (let i = 0; i < count; i++) {
                if (overlays.digits[i].defined) updateDigitInputs(i);
                showDigit(i);
            }

            render();

            // Auto-activate selection for first undefined digit
            const firstUndefined = overlays.digits.findIndex((region) => !region.defined);
            if (firstUndefined !== -1) selectDigitInPicture(firstUndefined);
            else setOverlayMode(null);
        }

        function selectDigitInPicture(index) {
            overlays.selectingDigitIndex = index;
            startDrawing('digit_select', `D${index + 1}`);
        }

        function updateDigitInputs(index) {
            updateRegionInputs('digit', index, overlays.digits[index]);
        }

        function updateDigitFromInput(index, delay = 0) {
            const values = readRegionInputs('digit', index);
            if (!values) return;
            overlays.digits[index] = { ...emptyRegion(), ...values, defined: true };
            updateDigitInputs(index);  // Update display with rounded values
            if (delay) showDigit(index);  // the new cut at once, the value when it rests
            readWhenResting('digit', index, () => runDigitInference(index), delay);
            render();
        }

        /** Show image and value of a digit wherever it is on the page. */
        function showDigit(index) {
            const region = overlays.digits[index];
            const result = document.getElementById(`digit-${index + 1}-result`);
            if (result) result.textContent = regionText(region);
            showPreview('digit', index, region, `Image of D${index + 1}`);
            showRegionResults('digit', overlays.digits, 'D');
        }

        async function runDigitInference(index) {
            await readRegion(overlays.digits, index, '/api/roi/digit-preview', () => showDigit(index));
        }

        async function saveDigits() {
            const missing = overlays.digits.findIndex((region) => !region.defined);
            if (missing !== -1) {
                showStepMessage('digits-message', `Draw D${missing + 1} first.`, true);
                return;
            }
            if (refuseInvalidFields('digits')) return;
            const rois = overlays.digits.map(bounds);
            await saveStep('digits', '/api/roi/digits', { count: rois.length, rois }, () => { saved.digits = rois; });
        }

        // ============================================================
        // Dial Functions
        // ============================================================
        function getAnalogCount() {
            return parseInt(document.getElementById('analogs-count').value) || 4;
        }

        function updateAnalogBoxes() {
            const count = getAnalogCount();

            // Resize analogs array
            while (overlays.analogs.length < count) overlays.analogs.push(emptyRegion());
            overlays.analogs.length = count;

            document.getElementById('analogs-container').innerHTML = overlays.analogs
                .map((_, i) => regionBox('analog', i, `A${i + 1}`, '0.' + '0'.repeat(i) + '1')).join('');

            // Update inputs from existing data
            for (let i = 0; i < count; i++) {
                if (overlays.analogs[i].defined) updateAnalogInputs(i);
                showAnalog(i);
            }

            render();

            // Auto-activate selection for first undefined analog
            const firstUndefined = overlays.analogs.findIndex((region) => !region.defined);
            if (firstUndefined !== -1) selectAnalogInPicture(firstUndefined);
            else setOverlayMode(null);
        }

        function selectAnalogInPicture(index) {
            overlays.selectingAnalogIndex = index;
            startDrawing('analog_select', `A${index + 1}`);
        }

        function updateAnalogInputs(index) {
            updateRegionInputs('analog', index, overlays.analogs[index]);
        }

        function updateAnalogFromInput(index, delay = 0) {
            const values = readRegionInputs('analog', index);
            if (!values) return;
            overlays.analogs[index] = { ...emptyRegion(), ...values, defined: true };
            updateAnalogInputs(index);  // Update display with rounded values
            if (delay) showAnalog(index);  // the new cut at once, the value when it rests
            readWhenResting('analog', index, () => runAnalogInference(index), delay);
            render();
        }

        /** Show image and value of a dial wherever it is on the page. */
        function showAnalog(index) {
            const region = overlays.analogs[index];
            const result = document.getElementById(`analog-${index + 1}-result`);
            if (result) result.textContent = regionText(region);
            showPreview('analog', index, region, `Image of A${index + 1}`);
            showRegionResults('analog', overlays.analogs, 'A');
            const without = overlays.analogs.flatMap((r, i) => (r.defined && r.noNeedle ? [`A${i + 1}`] : []));
            const warning = document.getElementById('arrows-no-needle');
            const text = without.length ? `Hardly any needle colour was found in ${without.join(', ')}, so the value means nothing. ` +
                'Check the box. If your needles are not red, set their colour under inference.opencv_arrows on the Config ' +
                'page, or choose \u201cTrained model\u201d and train one for the dials.' : '';
            if (warning.textContent !== text) warning.textContent = text;
            warning.hidden = !text;
        }

        async function runAnalogInference(index) {
            await readRegion(overlays.analogs, index, '/api/roi/analog-preview', () => showAnalog(index));
        }

        async function saveAnalogs() {
            const missing = overlays.analogs.findIndex((region) => !region.defined);
            if (missing !== -1) {
                showStepMessage('analogs-message', `Draw A${missing + 1} first.`, true);
                return;
            }
            if (refuseInvalidFields('analogs')) return;
            const rois = overlays.analogs.map(bounds);
            await saveStep('analogs', '/api/roi/analogs', { count: rois.length, rois }, () => { saved.analogs = rois; });
        }

        async function setArrowsMode(mode) {
            const select = document.getElementById('arrows-mode-select');
            const hint = document.getElementById('arrows-mode-hint');
            select.disabled = true;
            try {
                const response = await fetch('/api/config/arrows-mode', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ mode: mode })
                });
                const data = await response.json();
                if (!data.success) throw new Error(data.message);
                arrowsMode = mode;
                hint.textContent = 'Saved.';
                overlays.analogs.forEach((_, i) => runAnalogInference(i));
            } catch (e) {
                hint.textContent = 'Not changed. ' + e.message;
                select.value = arrowsMode;
            } finally {
                select.disabled = false;
                ['arrows-mode-calibrate', 'setup-calibrate'].forEach((id) => {
                    const text = document.getElementById(id);
                    if (text) text.hidden = arrowsMode !== 'calibrated';
                });
            }
        }

        // ============================================================
        // Steps
        // ============================================================
        const STEPS = [
            ['camera', 'step-image-source', 'Camera'],
            ['find', 'step-find', 'Find regions'],  // find-regions.js
            ['rotation', 'step-rotation', 'Lens and rotation'],
            ['markers', 'step-markers', 'Markers'],
            ['digits', 'step-digits', 'Digits'],
            ['analogs', 'step-analogs', 'Dials'],
            ['mqtt', 'step-mqtt', 'MQTT and Home Assistant']
        ];
        const ORDER = STEPS.map(([step]) => step);
        const stepTitle = (step) => STEPS[ORDER.indexOf(step)][2];

        let activeStep = null;
        let cameraReady = false;      // there is a reference image
        let regionsKnown = false;     // the saved regions have arrived
        let mqttState = null;         // from mqtt-config.js
        let byHand = false;           // the owner goes through the steps without the search
        let userActed = false;        // the page no longer opens a step by itself
        let arrowsMode = document.getElementById('arrows-mode-select').value;
        const saved = { markers: null, digits: null, analogs: null };  // as in the configuration
        const outdated = new Set();   // may not fit since the correction was changed; the server remembers it

        const bounds = (r) => ({ x: r.x, y: r.y, width: r.width, height: r.height });
        const fromSaved = (r) => ({ ...emptyRegion(), ...bounds(r), defined: true });

        function isSaved(step) {
            if (step === 'camera') return cameraReady;
            if (step === 'find') return byHand || !!(saved.markers || saved.digits || saved.analogs);
            if (step === 'rotation') return savedRotation !== null;
            if (step === 'mqtt') return !mqttState || mqttState.done;
            return saved[step] !== null;
        }

        const isDone = (step) => isSaved(step) && !outdated.has(step);

        /** The unfinished step that has to come first, or null. MQTT and the camera never wait, and none for the search. */
        function waitsFor(step) {
            if (step === 'find') return cameraReady ? null : 'camera';
            if (step === 'camera' || step === 'mqtt' || isDone(step)) return null;
            return ORDER.slice(0, ORDER.indexOf(step)).find((earlier) => earlier !== 'find' && !isDone(earlier)) || null;
        }

        function updateSteps() {
            const hasRegions = !!(saved.markers || saved.digits || saved.analogs);
            document.getElementById('rotation-warning').hidden = !hasRegions;
            document.getElementById('camera-result').textContent = document.getElementById('image-source-url').defaultValue;
            document.getElementById('rotation-result').textContent = savedRotation === null ? '' :
                `Rotation ${savedRotation.toFixed(1)}\u00b0, lens ${(savedFisheye || 0).toFixed(2)}` +
                (savedTilt.some(Boolean) ? `, tilt ${savedTilt.map((v) => `${v.toFixed(1)}\u00b0`).join(' and ')}` : '');
            document.getElementById('mqtt-result').textContent = mqttState ? mqttState.text : '';
            document.getElementById('reload-btn').hidden = !cameraReady;

            STEPS.forEach(([step, section]) => {
                const active = step === activeStep;
                const blocked = !regionsKnown && step !== 'camera' && step !== 'mqtt';
                const waiting = waitsFor(step);
                const locked = !active && (blocked || waiting !== null);
                const item = document.getElementById(section);
                item.dataset.state = active ? 'active' : locked ? 'locked' : isDone(step) && step !== 'find' ? 'done' : 'open';
                if (active) item.setAttribute('aria-current', 'step');
                else item.removeAttribute('aria-current');

                document.getElementById(`${step}-edit`).hidden = !active;
                document.getElementById(`${step}-result`).hidden = active || locked || !isSaved(step) || step === 'find';
                const change = document.getElementById(`${step}-change`);
                change.hidden = active || locked;
                change.textContent = outdated.has(step) ? 'Check' : isSaved(step) && step !== 'find' ? 'Change' : 'Start';
                document.querySelector(`[data-cancel="${step}"]`).hidden = !isDone(step);

                const note = document.getElementById(`${step}-note`);
                note.textContent = outdated.has(step) && !locked
                    ? 'The image was corrected differently. Check that the regions still fit, then save.'
                    : locked && waiting ? `Finish \u201c${stepTitle(waiting)}\u201d first.` : '';
                note.hidden = !note.textContent;
            });
            document.getElementById('arrows-mode').hidden = document.getElementById('step-analogs').dataset.state === 'locked';
        }

        /** Whether the open step holds something that is not saved. */
        function hasDraft(step) {
            if (step === 'camera') {
                const input = document.getElementById('image-source-url');
                return input.value !== input.defaultValue;
            }
            if (step === 'rotation') return correctionChanged();
            if (step === 'mqtt') return MqttConfig.hasDraft();
            if (step === 'find') return !!window.wmFind?.reviewing;
            const drawn = overlays[step].filter((r) => r.defined).map(bounds);
            return JSON.stringify(drawn) !== JSON.stringify((saved[step] || []).map(bounds));
        }

        function dropDraft(step) {
            if (step === 'camera') {
                const input = document.getElementById('image-source-url');
                input.value = input.defaultValue;
                showStepMessage('image-source-status', '');
            } else if (step === 'mqtt') {
                MqttConfig.discard();
            } else if (step !== 'rotation' && step !== 'find') {  // they are set when the step opens
                showStepMessage(`${step}-message`, '');
                overlays[step] = (saved[step] || []).map(fromSaved);
                while (step === 'markers' && overlays.markers.length < 2) overlays.markers.push(emptyRegion());
                if (step === 'digits') overlays.digits.forEach((_, i) => runDigitInference(i));
                if (step === 'analogs') overlays.analogs.forEach((_, i) => runAnalogInference(i));
            }
        }

        /** Close the open step; what is not saved must be gone or saved by then. */
        function leaveStep() {
            const step = activeStep;
            activeStep = null;
            if (step === 'find') window.wmFind?.close();
            if (step === 'rotation') {
                clearTimeout(correctionDebounceTimer);
                dropSuggestion();
                previewRequest += 1;  // an answer that is still on its way must not replace the saved view
                overlays.correctionStep = false;
                overlays.correctionClick = null;
                loadImage();
            }
            setOverlayMode(null);
        }

        function enterStep(step, moveFocus) {
            activeStep = step;
            if (step === 'rotation') showCorrection();
            if (step === 'find') window.wmFind?.open();
            updateSteps();
            if (moveFocus) document.getElementById(`${step}-title`).focus({ preventScroll: false });
            if (step === 'markers') {
                overlays.markers.forEach((marker, i) => {
                    if (marker.defined) updateMarkerInputs(i);
                    updateMarkerPreview(i);
                });
                const firstUndefined = overlays.markers.findIndex((m) => !m.defined);
                if (firstUndefined !== -1) selectMarkerInPicture(firstUndefined);
            }
            if (step === 'digits' || step === 'analogs') {
                // Set the count selector to match the current regions
                if (overlays[step].length) document.getElementById(`${step}-count`).value = overlays[step].length;
                if (step === 'digits') updateDigitBoxes();
                else updateAnalogBoxes();
            }
            render();
        }

        /** Leave the search for the first unfinished step. */
        function setUpByHand() {
            byHand = true;
            leaveStep();
            enterStep(ORDER.find((step) => !isDone(step) && !waitsFor(step)) || 'rotation', true);
        }

        /** The buttons Change, Start and Check. */
        function openStep(step) {
            userActed = true;
            if (activeStep) {
                const draft = hasDraft(activeStep);
                if (draft && !confirm(`Discard the unsaved changes of \u201c${stepTitle(activeStep)}\u201d?`)) return;
                if (draft || activeStep !== 'mqtt') dropDraft(activeStep);  // also regions that were never drawn
                leaveStep();
            }
            enterStep(step, true);
        }

        function cancelStep(step) {
            dropDraft(step);
            leaveStep();
            updateSteps();
            document.getElementById(`${step}-change`).focus();
        }

        /** After a save: open the next unfinished step, or none if there is nothing left. */
        function stepSaved(step) {
            userActed = true;
            outdated.delete(step);
            window.wmCamera?.refresh();
            if (step === 'markers') showMarkerResults();
            if (activeStep !== step) {  // another one was opened meanwhile
                if (saved[step]) dropDraft(step);
                updateSteps();
                return;
            }
            leaveStep();
            const next = ORDER.slice(ORDER.indexOf(step) + 1).find((later) => !isDone(later) && !waitsFor(later));
            if (next) {
                enterStep(next, true);
                return;
            }
            updateSteps();
            showHint(`\u201c${stepTitle(step)}\u201d is saved.`);
            const complete = document.getElementById('setup-complete');
            if (window.setupMode && complete && ORDER.every(isDone)) {
                complete.hidden = false;
                // The next step compares the value with the images, and the interval would bring the first ones late
                fetch('/api/trigger', { method: 'POST' }).catch(() => {});
                document.getElementById('setup-complete-title').focus();
            } else {
                document.getElementById(`${step}-change`).focus();
            }
        }

        /** On arrival the first unfinished step is open. The setup starts with the camera. */
        function openFirstStep() {
            updateSteps();
            if (userActed || activeStep || !regionsKnown) return;
            const first = window.setupMode ? 'camera' : ORDER.find((step) => !isDone(step) && !waitsFor(step));
            if (first) enterStep(first, false);
        }

        /** Called by mqtt-config.js: whether the step is finished, and its result in words. */
        function setMqttState(state) {
            mqttState = state;
            openFirstStep();
        }

        // ============================================================
        // Rotation Controls
        // ============================================================
        const rotationCoarse = document.getElementById('rotation-coarse');
        const rotationFine = document.getElementById('rotation-fine');
        const totalRotationDisplay = document.getElementById('total-rotation');

        let savedRotation = null;

        // Fisheye correction
        const fisheyeSlider = document.getElementById('fisheye-slider');
        const fisheyeValueDisplay = document.getElementById('fisheye-value');

        let savedFisheye = null;

        // Tilt around the horizontal and the vertical axis
        const tiltSliders = ['x', 'y'].map((axis) => document.getElementById(`tilt-${axis}-slider`));
        const tiltDisplays = ['x', 'y'].map((axis) => document.getElementById(`tilt-${axis}-value`));

        let savedTilt = [0, 0];

        function getTotalRotation() {
            const coarse = parseFloat(rotationCoarse.value) || 0;
            const fine = parseFloat(rotationFine.value) || 0;
            return coarse + fine;
        }

        let correctionDebounceTimer = null;
        let previewRequest = 0;
        let openedValues = '0,0,0,0,0';  // of the sliders, to tell a change

        async function fetchCorrectionPreview() {
            const fisheye = parseFloat(fisheyeSlider.value) || 0;
            const rotation = getTotalRotation();
            const [tiltX, tiltY] = getTilt();

            const request = ++previewRequest;  // the sliders move on while the server works

            // Skip server call if all are zero — load raw image directly
            if (fisheye === 0 && rotation === 0 && tiltX === 0 && tiltY === 0) {
                const rawImg = new Image();
                rawImg.onload = () => {
                    if (request !== previewRequest) return;
                    image = rawImg;
                    showImage();
                };
                rawImg.src = '/api/roi/reference-image?t=' + Date.now();
                return;
            }

            try {
                const response = await fetch('/api/roi/correction-preview', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ fisheye_correction: fisheye, rotation: rotation, tilt_x: tiltX, tilt_y: tiltY })
                });
                const data = await response.json();
                if (data.success && data.image) {
                    const newImg = new Image();
                    newImg.onload = () => {
                        if (request !== previewRequest) return;
                        image = newImg;
                        showImage();
                    };
                    newImg.src = data.image;
                } else {
                    showStepMessage('rotation-message', 'No preview. ' + data.message, true);
                }
            } catch (error) {
                showStepMessage('rotation-message', 'No preview. ' + error.message, true);
            }
        }

        function debouncedCorrectionPreview() {
            clearTimeout(correctionDebounceTimer);
            correctionDebounceTimer = setTimeout(fetchCorrectionPreview, 300);
        }

        const getTilt = () => tiltSliders.map((slider) => parseFloat(slider.value) || 0);

        /** Put a correction on the sliders. */
        function setSliders(rotation, fisheye, tilt) {
            rotationCoarse.value = Math.trunc(rotation);
            rotationFine.value = ((rotation - Math.trunc(rotation)) * 10).toFixed(0) / 10;
            fisheyeSlider.value = fisheye;
            tiltSliders.forEach((slider, i) => { slider.value = tilt[i]; });
            if (tilt.some(Boolean)) document.getElementById('tilt-details').open = true;
            showSliderValues();
        }

        function showSliderValues() {
            totalRotationDisplay.textContent = getTotalRotation().toFixed(1);
            fisheyeValueDisplay.textContent = (parseFloat(fisheyeSlider.value) || 0).toFixed(2);
            getTilt().forEach((value, i) => { tiltDisplays[i].textContent = value.toFixed(1); });
        }

        /** A slider was moved by hand. */
        function sliderMoved() {
            if (suggesting) dropSuggestion();
            showSliderValues();
            showStepMessage('rotation-message', '');  // it was about the earlier values
            debouncedCorrectionPreview();
        }

        function resetStep1() {
            dropSuggestion();
            setSliders(0, 0, [0, 0]);
            debouncedCorrectionPreview();
        }

        /** Put the saved correction on the sliders. */
        function showCorrection() {
            overlays.correctionStep = true;
            showStepMessage('rotation-message', '');
            document.getElementById('tilt-details').open = false;
            setSliders(savedRotation || 0, savedFisheye || 0, savedTilt);
            openedValues = sliderValues();
            setOverlayMode(null);
        }

        // ----- Suggestion: it only moves the sliders, and nothing is saved -----

        const suggestBtn = document.getElementById('suggest-btn');
        let suggesting = null;  // the request whose answer is awaited

        /** Forget the last suggestion, also one that is still being calculated. */
        function dropSuggestion() {
            suggesting = null;
            suggestBtn.disabled = false;
            suggestBtn.textContent = 'Suggest';
            showStepMessage('suggest-message', '');
            document.getElementById('turn-36-btn').hidden = true;
        }

        async function suggestCorrection() {
            dropSuggestion();
            const request = suggesting = {};
            suggestBtn.disabled = true;
            suggestBtn.textContent = 'Calculating';
            let data;
            try {
                const response = await fetch('/api/roi/suggest-view', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ rotation: getTotalRotation() })
                });
                data = await response.json();
            } catch (error) {
                data = { success: false, message: 'No suggestion. ' + error.message };
            }
            if (request !== suggesting) return;  // closed, moved by hand or a new image meanwhile
            dropSuggestion();
            suggestBtn.focus({ preventScroll: true });  // a disabled button loses it
            showStepMessage('suggest-message', data.message, !data.success);
            if (!data.success) return;
            setSliders(data.rotation, data.fisheye_correction, [data.tilt_x, data.tilt_y]);
            document.getElementById('turn-36-btn').hidden = data.direction_sure;
            clearTimeout(correctionDebounceTimer);
            fetchCorrectionPreview();
        }

        /** Turn the image further; lens and tilt stay as they are. */
        function turnBy(degrees) {
            if (suggesting) dropSuggestion();
            const total = getTotalRotation() + degrees;
            setSliders(total > 180 ? total - 360 : total, parseFloat(fisheyeSlider.value) || 0, getTilt());
            debouncedCorrectionPreview();
        }

        const sliderValues = () => [rotationCoarse, rotationFine, fisheyeSlider, ...tiltSliders].map((slider) => Number(slider.value)).join();

        function correctionChanged() {
            return sliderValues() !== openedValues;
        }

        async function saveRotation() {
            // The sliders round: without a change the saved numbers stay as they are
            const changed = correctionChanged();
            if (!changed && savedRotation !== null) {  // also values from the config file that no slider can show
                stepSaved('rotation');
                return;
            }
            const total = getTotalRotation();
            const fisheye = changed || savedFisheye === null ? parseFloat(fisheyeSlider.value) || 0 : savedFisheye;
            const tilt = changed ? getTilt() : savedTilt;
            const btn = document.getElementById('save-rotation-btn');
            btn.disabled = true;
            btn.textContent = 'Saving';
            showStepMessage('rotation-message', '');
            let problem = 'It is not known whether the correction was saved.';

            try {
                const response = await fetch('/api/roi/view', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        rotation: Number(total.toFixed(4)), fisheye_correction: fisheye, tilt_x: tilt[0], tilt_y: tilt[1]
                    })
                });
                const data = await response.json();
                if (!data.success) {
                    showStepMessage('rotation-message', data.message || 'Not saved.', true);
                    return;
                }
                problem = 'The correction is saved, but the regions cannot be shown.';
                savedRotation = total;
                savedFisheye = fisheye;
                savedTilt = tilt;
                const moved = data.regions === 'moved';
                if (moved || data.regions === 'check') {
                    await loadRegions();
                    readAllRegions();
                }
                stepSaved('rotation');
                if (moved && !activeStep) showHint('The regions were moved along with the image. Check that they fit.');
            } catch (error) {
                showStepMessage('rotation-message', `${problem} Reload the page. ${error.message}`, true);
            } finally {
                btn.disabled = false;
                btn.textContent = 'Save correction';
            }
        }

        rotationCoarse.addEventListener('input', () => {
            rotationFine.value = 0;
            sliderMoved();
        });
        [rotationFine, fisheyeSlider, ...tiltSliders].forEach((slider) => slider.addEventListener('input', sliderMoved));

        // ============================================================
        // Image Loading
        // ============================================================

        /** Text in place of the image, or below it while another one is on its way. */
        function showLoading(text, fault) {
            loadingIndicator.textContent = text;
            loadingIndicator.className = 'roi-loading' + (fault ? ' wm-status fault' : '');
            loadingIndicator.hidden = !text;
        }

        function showImage() {
            imageLoaded = true;
            canvas.hidden = false;
            showLoading('');
            render();
            if (activeStep === 'markers') overlays.markers.forEach((_, i) => updateMarkerPreview(i));
        }

        /** When the reference image was taken; the age comes from the server. */
        function showReference(info) {
            document.getElementById('reference-age').hidden = !info;
            if (!info) return;
            const time = document.getElementById('reference-time');
            time.setAttribute('datetime', info.taken_at);
            time.textContent = window.wmTime.format(info.taken_at) || info.taken_at;
            ['reference-age-text', 'find-age'].forEach((id) => { document.getElementById(id).textContent = info.age; });
        }

        async function fetchAndReload() {
            const buttons = [reloadBtn, document.getElementById('find-reload-btn')];
            const label = (text) => buttons.forEach((button) => { button.querySelector('span').textContent = text; });
            buttons.forEach((button) => { button.disabled = true; });
            label('Loading');
            showLoading('Fetching a new image from the camera');

            try {
                const response = await fetch('/api/roi/fetch-image', { method: 'POST' });
                const data = await response.json();

                if (data.success) {
                    dropSuggestion();  // it was for the earlier image
                    window.wmFind?.imageReplaced();
                    showReference(data.reference_image);
                    window.wmCamera?.refresh();
                    loadImage();
                    readAllRegions();
                } else {
                    showLoading(data.message, true);
                }
            } catch (error) {
                showLoading('The image could not be loaded: ' + error.message, true);
            } finally {
                buttons.forEach((button) => { button.disabled = false; });
                label('Reload image');
            }
        }

        function loadImage() {
            showLoading('Loading the image');

            // Keep the shown image until the new one is ready: an unloaded image has no size to draw with
            const newImage = new Image();
            pendingImage = newImage;

            newImage.onload = function() {
                if (newImage !== pendingImage) return;  // a later load replaces this one
                image = newImage;
                showImage();
                if (overlays.correctionStep && correctionChanged()) debouncedCorrectionPreview();
            };

            newImage.onerror = function() {
                if (newImage !== pendingImage) return;
                showLoading(cameraReady ? 'The image could not be loaded. Press Reload image.' :
                    'There is no image yet. It appears here once the camera is set.');
            };

            // Load the fully corrected image (fisheye + rotation + expanded canvas applied server-side)
            newImage.src = '/api/roi/corrected-reference-image?t=' + Date.now();
        }

        // ============================================================
        // Config Loading
        // ============================================================
        /** The saved regions, and which of them may not fit the image since the correction was changed. */
        function takeRegions(data) {
            if (data.markers && data.markers.length === 2) {
                saved.markers = data.markers.map(bounds);
                overlays.markers = saved.markers.map(fromSaved);
                showMarkerResults();
            }
            ['digits', 'analogs'].forEach((step) => {
                if (!data[step] || !data[step].rois || !data[step].rois.length) return;
                saved[step] = data[step].rois.map(bounds);
                overlays[step] = saved[step].map(fromSaved);
            });
            outdated.clear();
            (data.regions_to_check || []).filter((step) => saved[step]).forEach((step) => outdated.add(step));
        }

        async function loadRegions() {
            const response = await fetch('/api/roi/config');
            const data = await response.json();
            if (!response.ok) throw new Error(data.message);
            takeRegions(data);
        }

        async function loadConfig() {
            let data;
            try {
                const response = await fetch('/api/roi/config');
                data = await response.json();
                if (!response.ok) throw new Error(data.message);
            } catch (error) {
                // Without the saved regions no step may open: saving it would replace them
                showStepMessage('roi-error', 'The saved regions cannot be shown. ' + error.message, true);
                updateSteps();
                return;
            }

            const isNumber = (value) => value !== null && value !== undefined;
            if (isNumber(data.fisheye_correction)) savedFisheye = data.fisheye_correction;
            if (isNumber(data.rotation)) savedRotation = data.rotation;
            savedTilt = [data.tilt_x || 0, data.tilt_y || 0];
            takeRegions(data);
            cameraReady = !!data.reference_image;
            showReference(data.reference_image);
            regionsKnown = true;
            if (cameraReady) readAllRegions();
            openFirstStep();
            render();
        }

        // ============================================================
        // Initialize
        // ============================================================
        reloadBtn.addEventListener('click', fetchAndReload);
        document.getElementById('test-image-btn').addEventListener('click', testImageSource);
        document.getElementById('image-source-url').addEventListener('keydown', (event) => {
            if (event.key === 'Enter') testImageSource();
        });
        document.getElementById('save-rotation-btn').addEventListener('click', saveRotation);
        document.getElementById('reset-rotation-btn').addEventListener('click', resetStep1);
        suggestBtn.addEventListener('click', suggestCorrection);
        document.getElementById('turn-180-btn').addEventListener('click', () => turnBy(180));
        document.getElementById('turn-36-btn').addEventListener('click', () => turnBy(36));
        document.getElementById('save-markers-btn').addEventListener('click', saveMarkers);
        document.getElementById('save-digits-btn').addEventListener('click', saveDigits);
        document.getElementById('save-analogs-btn').addEventListener('click', saveAnalogs);
        document.getElementById('digits-count').addEventListener('change', updateDigitBoxes);
        document.getElementById('analogs-count').addEventListener('change', updateAnalogBoxes);
        document.getElementById('arrows-mode-select').addEventListener('change', (event) => setArrowsMode(event.target.value));

        const DRAW = { marker: selectMarkerInPicture, digit: selectDigitInPicture, analog: selectAnalogInPicture };
        const FROM_INPUT = { marker: updateMarkerFromInput, digit: updateDigitFromInput, analog: updateAnalogFromInput };
        document.getElementById('roi-steps').addEventListener('click', (event) => {
            const button = event.target.closest('button');
            if (!button) return;
            if (button.dataset.change) openStep(button.dataset.change);
            else if (button.dataset.cancel) cancelStep(button.dataset.cancel);
            else if (button.getAttribute('aria-pressed') === 'true') setOverlayMode(null);
            else if (button.dataset.draw) DRAW[button.dataset.draw](Number(button.dataset.index));
        });
        document.getElementById('roi-steps').addEventListener('change', (event) => {
            const fields = event.target.closest('.region-fields');
            if (fields) FROM_INPUT[fields.dataset.region](Number(fields.dataset.index));
        });

        // The buttons beside a coordinate: click or keyboard once, holding goes on
        let held = null;
        let heldMoved = false;
        const moveBy = (control, pixels) => {
            const { region, index } = control.closest('.region-fields').dataset;
            moveRegion(region, Number(index), control.dataset.move, pixels);
        };
        const letGo = () => { clearTimeout(held); held = null; };
        const moveButton = (event) => event.target.closest('button[data-move]');
        document.getElementById('roi-steps').addEventListener('pointerdown', (event) => {
            const button = moveButton(event);
            heldMoved = false;
            letGo();
            if (!button || event.button !== 0) return;
            const pixels = Number(button.dataset.pixels) * (event.shiftKey ? 10 : 1);
            const again = () => {
                heldMoved = true;
                moveBy(button, pixels);
                held = setTimeout(again, 60);
            };
            held = setTimeout(again, 400);
        });
        ['pointerup', 'pointercancel', 'blur'].forEach((name) => window.addEventListener(name, letGo));
        document.getElementById('roi-steps').addEventListener('pointerout', (event) => { if (moveButton(event)) letGo(); });
        document.getElementById('roi-steps').addEventListener('click', (event) => {
            const button = moveButton(event);
            if (button && !heldMoved) moveBy(button, Number(button.dataset.pixels) * (event.shiftKey ? 10 : 1));
            heldMoved = false;
        });
        document.getElementById('roi-steps').addEventListener('keydown', (event) => {
            heldMoved = false;
            const input = event.target.closest('input[data-move]');
            if (!input || (event.key !== 'ArrowUp' && event.key !== 'ArrowDown')) return;
            event.preventDefault();
            const down = input.dataset.move === 'y';  // the key moves the box where it points
            moveBy(input, ((event.key === 'ArrowDown') === down ? 1 : -1) * (event.shiftKey ? 10 : 1));
        });

        // The age goes on while the page is in the background
        document.addEventListener('visibilitychange', async () => {
            if (document.hidden || !cameraReady) return;
            try {
                const response = await fetch('/api/roi/config');
                if (response.ok) showReference((await response.json()).reference_image);
            } catch (error) { /* connection.js reports a lost connection */ }
        });

        loadConfig();
        loadImage();
        window.wmCamera?.refresh();
