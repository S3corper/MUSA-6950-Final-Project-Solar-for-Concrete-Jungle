(() => {
  'use strict';

  const lookupUrl = new URL('building-lookup.json', document.currentScript.src);
  let buildings = {};
  let loading;

  function load() {
    loading ??= fetch(lookupUrl).then(response => {
      if (!response.ok) throw new Error('Building lookup request failed');
      return response.json();
    }).then(records => {
      buildings = records;
    }).catch(error => {
      loading = undefined;
      console.warn('Building address and camera details are unavailable.', error);
    });
    return loading;
  }

  function details(area, block) {
    const [name, address, addressLevel, bounds] = buildings[area]?.[block?.id] ?? [];
    return {
      name: name || block?.name?.trim() || '',
      address: address || '',
      addressLevel: addressLevel || '',
      bounds
    };
  }

  function label(area, block) {
    const {name, address, addressLevel} = details(area, block);
    const addressLabel = addressLevel === 'Site' ? 'Site address: ' + address : address;
    if (name && address) return name + ' · ' + addressLabel;
    if (address) return 'Unnamed building · ' + addressLabel;
    return (name || 'Unnamed building') + ' · Address unavailable';
  }

  function options(area, blocks) {
    const rows = Object.entries(blocks).map(([key, block]) => ({
      key,
      text: label(area, block),
      top: details(area, block).bounds?.[5] ?? 0
    }));
    rows.sort((first, second) => first.text.localeCompare(second.text, 'en-HK', {numeric: true}) ||
      second.top - first.top);
    const count = new Map();
    const occurrence = new Map();
    for (const {text} of rows) count.set(text, (count.get(text) ?? 0) + 1);
    return rows.map(({text, key}) => {
      if (count.get(text) === 1) return new Option(text, key);
      const number = (occurrence.get(text) ?? 0) + 1;
      occurrence.set(text, number);
      return new Option(text + ' · Block ' + number, key);
    });
  }

  function focus({viewer, key, b}) {
    const {bounds} = details(key, b);
    if (!viewer || !bounds) return false;
    const [west, south, east, north, base, top] = bounds;
    const points = [];
    for (const longitude of [west, east]) {
      for (const latitude of [south, north]) {
        for (const height of [base, top]) {
          points.push(Cesium.Cartesian3.fromDegrees(longitude, latitude, height));
        }
      }
    }
    const sphere = Cesium.BoundingSphere.fromPoints(points);
    const range = Math.max(sphere.radius * 3.4, 65);
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    viewer.camera.flyToBoundingSphere(sphere, {
      duration: reducedMotion ? 0 : 0.85,
      offset: new Cesium.HeadingPitchRange(viewer.camera.heading, -0.76, range)
    });
    viewer.scene.requestRender();
    return true;
  }

  window.solarBuildings = {load, details, label, options, focus};
})();
