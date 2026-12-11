(() => {
  const ASSETS = './assets/context/';
  const TILE_URL = 'https://mapapi.hkmapservice.gov.hk/gs/api/v1.0.0/xyz/imagery/WGS84/{z}/{x}/{y}.png';
  const states = new WeakMap();

  function init({ viewer, el }) {
    if (states.has(viewer)) return;
    const C = window.Cesium;
    const state = {
      areas: new Map(),
      activeKey: null,
      activePrimitive: null,
      active: true
    };
    states.set(viewer, state);

    const credit = new C.Credit(
      '<a href="https://api.portal.hkmapservice.gov.hk/disclaimer">' +
      '<img src="./assets/context/landsd-logo.jpg" height="18" alt="Lands Department"> ' +
      'Aerial photograph © Lands Department</a> · Satellite imagery © NASA/USGS',
      true
    );
    const provider = new C.UrlTemplateImageryProvider({
      url: TILE_URL,
      minimumLevel: 0,
      maximumLevel: 19,
      tilingScheme: new C.WebMercatorTilingScheme(),
      credit
    });
    const imagery = viewer.imageryLayers.addImageryProvider(provider, 0);
    imagery.saturation = 0.7;
    imagery.brightness = 0.85;

    const controls = el('reset')?.parentElement;
    if (controls) {
      addToggle(controls, 'Satellite', checked => {
        imagery.show = checked;
        viewer.scene.requestRender();
      });
      addToggle(controls, 'Nearby buildings', checked => {
        state.active = checked;
        if (state.activePrimitive) state.activePrimitive.show = checked;
        viewer.scene.requestRender();
      });
    }
  }

  function addToggle(controls, text, onChange) {
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.checked = true;
    input.addEventListener('change', () => onChange(input.checked));
    label.append(input, ' ', text);
    controls.append(label);
  }

  function buildingPrimitive(viewer, rows) {
    const C = window.Cesium;
    const gray = C.Color.fromCssColorString('#d5d7d8');
    const color = C.ColorGeometryInstanceAttribute.fromColor(gray);
    const vertexFormat = C.PerInstanceColorAppearance.VERTEX_FORMAT;
    const geometryInstances = rows.map(([base, top, rings]) => {
      const positions = C.Cartesian3.fromDegreesArray(rings[0]);
      const holes = rings.slice(1).map(ring => (
        new C.PolygonHierarchy(C.Cartesian3.fromDegreesArray(ring))
      ));
      const geometry = new C.PolygonGeometry({
        polygonHierarchy: new C.PolygonHierarchy(positions, holes),
        vertexFormat,
        height: top,
        extrudedHeight: base,
        granularity: C.Math.toRadians(0.005)
      });
      return new C.GeometryInstance({ geometry, attributes: { color } });
    });

    return viewer.scene.primitives.add(new C.Primitive({
      geometryInstances,
      appearance: new C.PerInstanceColorAppearance({ closed: true, translucent: false }),
      asynchronous: true,
      allowPicking: false,
      show: false
    }));
  }

  async function loadArea(key) {
    const slug = key.toLowerCase().replaceAll(' ', '-');
    const response = await fetch(ASSETS + encodeURIComponent(slug) + '.json');
    if (!response.ok) throw new Error('Building context request returned ' + response.status);
    return response.json();
  }

  async function showArea({ viewer, key }) {
    const state = states.get(viewer);
    if (!state) return;
    state.activeKey = key;
    if (state.activePrimitive) state.activePrimitive.show = false;
    state.activePrimitive = null;
    viewer.scene.requestRender();

    if (!state.areas.has(key)) state.areas.set(key, { rows: loadArea(key) });
    const entry = state.areas.get(key);
    try {
      const rows = await entry.rows;
      if (state.activeKey !== key || viewer.isDestroyed()) return;
      if (!entry.primitive && rows.length) entry.primitive = buildingPrimitive(viewer, rows);
      if (!entry.primitive) return;
      state.activePrimitive = entry.primitive;
      entry.primitive.show = state.active;
      viewer.scene.requestRender();
    } catch (error) {
      if (state.areas.get(key) === entry) state.areas.delete(key);
      console.warn('Nearby buildings could not load for ' + key, error);
    }
  }

  window.solarContext = { init, showArea };
})();
