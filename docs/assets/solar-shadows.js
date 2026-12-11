(() => {
  const packs = new Map();
  const colors = Object.freeze({
    groundSun: [232, 220, 149, 151],
    groundShade: [45, 41, 88, 179],
    roofSun: [255, 179, 60],
    roofShade: [129, 93, 171],
    context: [130, 136, 138]
  });
  let options, layer, layerViewer, displayed, pending, checkbox, controlText, note;
  const description = 'Modeled building shadows at the middle of the selected hour in Hong Kong time.';
  const isLit = (bits, index) => Boolean(bits[index >>> 3] & (128 >>> (index & 7)));

  async function unpack(encoded) {
    const bytes = Uint8Array.from(atob(encoded), char => char.charCodeAt(0));
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }

  function loadPack(key) {
    if (!packs.has(key)) {
      const slug = key.toLowerCase().replaceAll(' ', '-');
      packs.set(key, (async () => {
        const response = await fetch('./assets/shadows/' + encodeURIComponent(slug) + '.json');
        if (!response.ok) throw new Error('Could not load the area sunlight masks.');
        const {frames, ground, roofSun, ...metadata} = await response.json();
        const [masks, groundMask, roofFrames] = await Promise.all([unpack(frames), unpack(ground), unpack(roofSun)]);
        const stride = Math.ceil(metadata.width * metadata.height / 8);
        const roofStride = Math.ceil(metadata.roofCount / 8);
        const frameCount = Math.max(...metadata.hours) + 1;
        if (masks.length !== frameCount * stride || groundMask.length !== stride ||
            roofFrames.length !== frameCount * roofStride) {
          throw new Error('The area sunlight masks are incomplete.');
        }
        return {...metadata, masks, stride, groundMask, roofFrames, roofStride};
      })().catch(error => {
        packs.delete(key);
        throw error;
      }));
    }
    return packs.get(key);
  }

  function indexFor(pack, date, hour) {
    const day = pack.dates.indexOf(date);
    return day < 0 ? -1 : pack.hours[day * 24 + hour] ?? -1;
  }

  async function roofFrame(key, date, hour) {
    const pack = await loadPack(key);
    const index = indexFor(pack, date, hour);
    if (index < 0) return null;
    const offset = index * pack.roofStride;
    return {bits: pack.roofFrames.subarray(offset, offset + pack.roofStride), count: pack.roofCount};
  }

  function initControls() {
    if (checkbox) return;
    const panel = document.getElementById('scene')?.closest('section');
    const controls = panel?.querySelector('.controls');
    const key = panel?.querySelector('.map-key');
    if (!controls) return;
    const label = document.createElement('label');
    checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = true;
    checkbox.addEventListener('change', () => show(options));
    controlText = document.createTextNode(' Ground shadows');
    label.append(checkbox, controlText);
    controls.append(label);
    if (key) {
      note = document.createElement('span');
      key.append(note);
    }
  }

  function report(message) {
    if (note) note.textContent = message ? ' · ' + message : '';
  }

  function clearLayer() {
    if (layer) {
      layerViewer.imageryLayers.remove(layer, true);
      layerViewer.scene.requestRender();
    }
    layer = layerViewer = displayed = undefined;
  }

  function imagery(pack, frameIndex, sunShade) {
    const {width, height, bounds, masks, stride, groundMask} = pack;
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    const pixels = context.createImageData(width, height);
    const packed = masks.subarray(frameIndex * stride, (frameIndex + 1) * stride);
    for (let i = 0; i < width * height; i++) {
      const shaded = isLit(packed, i);
      if (shaded || sunShade && isLit(groundMask, i)) {
        pixels.data.set(shaded ? colors.groundShade : colors.groundSun, i * 4);
      }
    }
    context.putImageData(pixels, 0, 0);
    const provider = new Cesium.SingleTileImageryProvider({
      url: document.baseURI,
      tileWidth: width,
      tileHeight: height,
      rectangle: Cesium.Rectangle.fromDegrees(...bounds)
    });
    provider.requestImage = async () => canvas;
    return provider;
  }

  async function show(next) {
    if (!next?.viewer) return;
    options = next;
    const {viewer, key, date, hour, wholeDay, sunShade} = next;
    initControls();
    if (checkbox) {
      checkbox.disabled = wholeDay;
      controlText.textContent = sunShade ? ' Ground sun and shade' : ' Ground shadows';
    }
    if (wholeDay || checkbox?.checked === false) {
      pending = undefined;
      clearLayer();
      report(wholeDay ? 'Choose an hourly view to see ground shadows.' : 'Ground shading is hidden.');
      return;
    }
    const stamp = key + '/' + date + '/' + hour + '/' + Boolean(sunShade);
    if (displayed?.stamp === stamp && displayed.viewer === viewer) {
      pending = undefined;
      return;
    }
    if (pending?.stamp === stamp && pending.viewer === viewer) return;
    const request = {stamp, viewer, key};
    pending = request;
    if (displayed?.key !== key || displayed.viewer !== viewer) clearLayer();

    try {
      const pack = await loadPack(key);
      if (pending !== request) return;
      const frameIndex = indexFor(pack, date, hour);
      clearLayer();
      if (frameIndex >= 0) {
        layer = viewer.imageryLayers.addImageryProvider(imagery(pack, frameIndex, sunShade));
        layerViewer = viewer;
        report(sunShade ? '' : description);
      } else {
        report('The sun is below the modeled horizon for this hour.');
      }
      displayed = request;
      viewer.scene.requestRender();
    } catch (error) {
      if (pending !== request) return;
      clearLayer();
      report('Ground sunlight classes could not be loaded.');
      console.warn(error);
    } finally {
      if (pending === request) pending = undefined;
    }
  }

  window.solarShadows = {show, roofFrame, colors, isLit};
})();
