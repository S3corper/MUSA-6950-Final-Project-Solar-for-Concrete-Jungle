(() => {
  const gridUrl = './assets/terrain-grid.bin';
  const tileSize = 65;
  const source = 'https://data.gov.hk/en-data/dataset/hk-landsd-openmap-5m-grid-dtm';
  let gridRequest;

  async function readGrid() {
    const response = await fetch(gridUrl);
    if (!response.ok || !response.body) throw new Error('Unable to load the elevation grid.');
    const stream = response.body.pipeThrough(new DecompressionStream('gzip'));
    const buffer = await new Response(stream).arrayBuffer();
    const header = new DataView(buffer);
    const [west, south, east, north] = [0, 8, 16, 24].map(offset => header.getFloat64(offset, true));
    const width = header.getUint32(32, true);
    const height = header.getUint32(36, true);
    if (width < 2 || height < 2 || buffer.byteLength !== 40 + width * height * 2 ||
        !(west < east && south < north)) throw new Error('Invalid atlas terrain grid.');
    return {west, south, east, north, width, height, elevations: new Int16Array(buffer, 40)};
  }

  function makeProvider(C, grid) {
    const tilingScheme = new C.GeographicTilingScheme();
    const flat = new Float32Array(tileSize * tileSize);
    const {west, south, east, north, width, height, elevations} = grid;
    const colsPerDegree = (width - 1) / (east - west);
    const rowsPerDegree = (height - 1) / (north - south);
    const credit = new C.Credit(
      '<a href="' + source + '">Terrain © Hong Kong Lands Department via DATA.GOV.HK</a>', true
    );

    return new C.CustomHeightmapTerrainProvider({
      width: tileSize,
      height: tileSize,
      tilingScheme,
      credit,
      callback(x, y, level) {
        const rectangle = tilingScheme.tileXYToRectangle(x, y, level);
        const left = C.Math.toDegrees(rectangle.west);
        const right = C.Math.toDegrees(rectangle.east);
        const bottom = C.Math.toDegrees(rectangle.south);
        const top = C.Math.toDegrees(rectangle.north);
        if (right < west || left > east || top < south || bottom > north) return flat;

        const result = new Float32Array(tileSize * tileSize);
        const stepX = (right - left) / (tileSize - 1);
        const stepY = (top - bottom) / (tileSize - 1);
        for (let row = 0; row < tileSize; row++) {
          const j = (north - (top - row * stepY)) * rowsPerDegree;
          if (j < 0 || j > height - 1) continue;
          const j0 = Math.min(Math.floor(j), height - 2);
          const fractionY = j - j0;
          const start = j0 * width;
          for (let col = 0; col < tileSize; col++) {
            const i = (left + col * stepX - west) * colsPerDegree;
            if (i < 0 || i > width - 1) continue;
            const i0 = Math.min(Math.floor(i), width - 2);
            const fractionX = i - i0;
            const a = start + i0;
            const b = a + width;
            const topSample = elevations[a] + (elevations[a + 1] - elevations[a]) * fractionX;
            const bottomSample = elevations[b] + (elevations[b + 1] - elevations[b]) * fractionX;
            result[row * tileSize + col] = (topSample + (bottomSample - topSample) * fractionY) / 10;
          }
        }
        return result;
      }
    });
  }

  async function init(viewer, controls) {
    const C = window.Cesium;
    const label = document.createElement('label');
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = true;
    label.append(checkbox, ' Terrain');
    controls.append(label);

    const flat = viewer.terrainProvider;
    let elevated;
    const update = () => {
      if (viewer.isDestroyed() || !elevated) return;
      viewer.terrainProvider = checkbox.checked ? elevated : flat;
      viewer.scene.globe.depthTestAgainstTerrain = checkbox.checked;
      viewer.scene.requestRender();
    };
    checkbox.addEventListener('change', update);

    try {
      gridRequest ??= readGrid();
      elevated = makeProvider(C, await gridRequest);
      update();
    } catch (error) {
      gridRequest = undefined;
      checkbox.checked = false;
      checkbox.disabled = true;
      label.lastChild.textContent = ' Terrain unavailable';
      console.warn(error);
    }
  }

  window.solarTerrain = {init};
})();
