(() => {
  const frames = new Map();
  const folder = key => './assets/surface-frames/' + encodeURIComponent(key.toLowerCase().replaceAll(' ', '-'));

  async function read(url) {
    const response = await fetch(url);
    if (!response.ok || !response.body) throw new Error('Surface data unavailable');
    return new Response(response.body.pipeThrough(new DecompressionStream('gzip')));
  }

  async function layout(key) {
    return (await read(folder(key) + '/layout.bin')).json();
  }

  function day(key, date) {
    const path = folder(key) + '/' + date + '.bin';
    if (!frames.has(path)) {
      frames.set(path, read(path).then(response => response.arrayBuffer()).then(data => new Uint16Array(data)));
      if (frames.size > 2) frames.delete(frames.keys().next().value);
    }
    return frames.get(path);
  }

  function coordinates(rows, geometryIndex, boxes, width, height, wall) {
    const length = rows.reduce((sum, row) => sum + row[geometryIndex].length, 0) / 3;
    if (length * 2 !== boxes.length * 3) throw new Error('Surface layout does not match building geometry');
    const vertices = new Float32Array(length * 2);
    for (let box = 0, vertex = 0; box < boxes.length; box += 4, vertex += 12) {
      const [x, y, w, h] = boxes.slice(box, box + 4);
      const l = x / width, r = (x + w) / width, b = y / height, t = (y + h) / height;
      vertices.set(wall ? [l,b,r,b,r,t,l,b,r,t,l,t] : [l,b,l,t,r,t,l,b,r,t,r,b], vertex);
    }
    return vertices;
  }

  const rgba = ([r, g, b]) => (255 << 24) | (b << 16) | (g << 8) | r;
  let ramp;
  function paint(surface, values, showSun, color, sunColors) {
    ramp ??= Uint32Array.from({length:1001}, (_, value) => rgba(color(value, 1000)));
    const sun = rgba(sunColors.roofSun), shade = rgba(sunColors.roofShade);
    const {pixels, bytes, texture, width, height} = surface;
    for (let i = 0; i < values.length; i++) {
      const packed = values[i];
      pixels[i] = showSun ? ((packed & 32768) ? sun : shade) : ramp[Math.min(1000, packed & 32767)];
    }
    texture.copyFrom({source:{width,height,arrayBufferView:bytes}});
  }

  window.solarSurfaces = {layout, day, coordinates, paint};
})();
