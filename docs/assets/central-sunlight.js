(() => {
  const panel = document.getElementById('central-sunlight');
  const status = panel.querySelector('.central-sunlight-status');
  const sliders = Array.from(panel.querySelectorAll('input[type="range"]'));
  const colors = [
    [0, 0, 0, 0],
    [207, 227, 213, 230],
    [105, 99, 158, 230],
    [255, 206, 100, 240],
    [51, 36, 84, 240],
  ];

  function setPalette() {
    panel.querySelectorAll('.central-sunlight-swatch').forEach((swatch, index) => {
      swatch.style.backgroundColor = `rgb(${colors[index + 1].slice(0, 3).join(' ')})`;
    });
  }

  async function loadMaps() {
    const response = await fetch('./assets/notebook-central-sunlight.bin');
    if (!response.ok || !response.body) throw new Error('Central sunlight maps unavailable.');

    const decoded = response.body.pipeThrough(new DecompressionStream('gzip'));
    const bytes = new Uint8Array(await new Response(decoded).arrayBuffer());
    const endOfHeader = bytes.indexOf(10);
    if (endOfHeader < 0) throw new Error('Central sunlight maps are missing metadata.');
    const header = JSON.parse(new TextDecoder().decode(bytes.subarray(0, endOfHeader)));
    const {width, height, labels} = header;
    const pixels = bytes.subarray(endOfHeader + 1);
    if (width < 1 || height < 1 || labels.length !== 24 || pixels.length !== width * height * labels.length) {
      throw new Error('Central sunlight maps are incomplete.');
    }
    return {...header, pixels};
  }

  function attachSlider(slider, maps) {
    const card = slider.closest('.central-sunlight-card');
    const canvas = card.querySelector('canvas');
    const time = card.querySelector('output');
    const stats = card.querySelector('.central-sunlight-stats');
    const season = card.dataset.season;
    canvas.width = maps.width;
    canvas.height = maps.height;
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Central sunlight maps require Canvas.');
    const image = ctx.createImageData(maps.width, maps.height);
    const frameLength = maps.width * maps.height;
    const percent = (sun, shade) => Math.round(100 * sun / Math.max(sun + shade, 1));

    function render() {
      const hour = String(slider.value).padStart(2, '0') + ':00';
      const frame = maps.labels.indexOf(`${season} ${hour}`);
      if (frame === -1) return;
      const base = frame * frameLength;
      const counts = [0, 0, 0, 0, 0];
      for (let pixel = 0; pixel < frameLength; pixel++) {
        const classification = maps.pixels[base + pixel];
        image.data.set(colors[classification], pixel * 4);
        counts[classification]++;
      }
      ctx.putImageData(image, 0, 0);
      time.textContent = hour + ' HKT';
      slider.setAttribute('aria-valuetext', time.textContent);
      stats.textContent = counts[1] + counts[3] === 0
        ? 'No direct sun reaches the mapped surfaces.'
        : `Direct sun reaches ${percent(counts[1], counts[2])}% of mapped ground and ${percent(counts[3], counts[4])}% of mapped roofs.`;
    }
    slider.addEventListener('input', render);
    render();
  }

  setPalette();
  status.hidden = false;
  loadMaps().then(maps => {
    sliders.forEach(slider => attachSlider(slider, maps));
    sliders.forEach(slider => { slider.disabled = false; });
    status.hidden = true;
  }).catch(error => {
    console.error(error);
    status.textContent = 'The interactive Central maps could not be loaded. Use the notebook figure above.';
  });
})();
