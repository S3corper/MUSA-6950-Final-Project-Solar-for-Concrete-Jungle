(() => {
  const labels = {
    Central: 'Central - CBD',
    'Mong Kok': 'Mong Kok - Dense mixed-use',
    'Kwun Tong': 'Kwun Tong - Industrial / commercial',
    'Tin Shui Wai': 'Tin Shui Wai - Planned new town',
  };
  const number = new Intl.NumberFormat('en-HK', { maximumFractionDigits: 2 });
  const formatEnergy = value => value > 0 && value < 0.01 ? '<0.01' : number.format(value);
  const addText = (parent, tag, copy, className) => {
    const node = document.createElement(tag);
    node.textContent = copy;
    if (className) node.className = className;
    parent.append(node);
    return node;
  };

  let ui;
  let state;
  let dataset;
  let previousPeriod;
  let totals;
  let rankedBlocks;
  let previousArea;
  let previousTable;

  function setup(root, areas) {
    root.innerHTML = `
      <section class="panel atlas-area-comparison" aria-labelledby="atlas-area-heading">
        <h2 id="atlas-area-heading">Four-area comparison</h2>
        <p class="atlas-rank-period"></p>
        <ul class="atlas-rank-legend" aria-label="Chart legend">
          <li><span class="atlas-roof-swatch" aria-hidden="true"></span> Rooftops</li>
          <li><span class="atlas-wall-swatch" aria-hidden="true"></span> Façades</li>
        </ul>
        <ul class="atlas-area-bars" aria-label="Modeled incident solar energy by area"></ul>
      </section>
      <section class="panel atlas-top-buildings" aria-labelledby="atlas-rank-heading">
        <h2 id="atlas-rank-heading">Top 50 buildings</h2>
        <p>Ranking uses the modeled building blocks. Select a building to locate it in the atlas.</p>
        <div class="atlas-rank-filters">
          <label>Sort by
            <select class="atlas-rank-sort">
              <option value="total">Combined</option>
              <option value="roof">Rooftops</option>
              <option value="wall">Façades</option>
            </select>
          </label>
          <label>Area <select class="atlas-rank-area"><option value="">All four areas</option></select></label>
        </div>
        <div class="atlas-rank-scroll" tabindex="0" role="region" aria-label="Building rankings table">
          <table>
            <caption class="atlas-rank-caption"></caption>
            <thead><tr><th scope="col">Building</th><th scope="col">Area</th><th scope="col">Rooftop MWh</th><th scope="col">Façade MWh</th><th scope="col">Total MWh</th></tr></thead>
            <tbody></tbody>
          </table>
        </div>
      </section>
    `;
    const find = selector => root.querySelector(selector);
    ui = {
      root,
      period: find('.atlas-rank-period'),
      chart: find('.atlas-area-bars'),
      sort: find('.atlas-rank-sort'),
      area: find('.atlas-rank-area'),
      caption: find('.atlas-rank-caption'),
      body: find('tbody'),
    };
    for (const area of areas) ui.area.add(new Option(areaLabel(area), area));
    ui.sort.addEventListener('change', drawTable);
    ui.area.addEventListener('change', drawTable);
    ui.body.addEventListener('click', event => {
      const button = event.target.closest('button[data-block]');
      if (button) state.selectBuilding(button.dataset.area, button.dataset.block);
    });
  }

  function areaLabel(name) {
    return state.areaLabel?.(name) ?? labels[name] ?? name;
  }

  function energy(values) {
    if (!state.wholeDay) return values[state.day * 24 + state.hour];
    const start = state.day * 24;
    let sum = 0;
    for (let offset = 0; offset < 24; offset++) sum += values[start + offset];
    return sum;
  }

  function measure() {
    totals = [];
    rankedBlocks = [];
    for (const [name, source] of Object.entries(state.data.sites)) {
      const roof = state.hourly ? energy(source.hours.roof) : source.stats.annual_roof_kwh;
      const wall = state.hourly ? energy(source.hours.wall) : source.stats.annual_wall_kwh;
      totals.push({ area: name, roof, wall, total: roof + wall });
      for (const [key, building] of Object.entries(source.blocks)) {
        const roof = state.hourly ? energy(building.hourRoof) : building.roof;
        const wall = state.hourly ? energy(building.hourWall) : building.wall;
        rankedBlocks.push({ area: name, key, building, roof, wall, total: roof + wall });
      }
    }
  }

  function showArea() {
    for (const row of ui.chart.children) {
      if (row.dataset.area === state.area) row.setAttribute('aria-current', 'true');
      else row.removeAttribute('aria-current');
    }
  }

  function drawChart() {
    const scale = Math.max(1, ...totals.map(row => row.total));
    const divisor = state.hourly ? 1_000 : 1_000_000;
    const unit = state.hourly ? 'MWh' : 'GWh';
    const rows = document.createDocumentFragment();
    for (const { area, roof, wall, total } of totals) {
      const row = addText(rows, 'li', '', 'atlas-area-row');
      row.dataset.area = area;
      addText(row, 'strong', areaLabel(area), 'atlas-area-name');
      const bar = addText(row, 'div', '', 'atlas-area-bar');
      bar.setAttribute('aria-hidden', 'true');
      addText(bar, 'span', '', 'atlas-roof-swatch').style.width = 100 * roof / scale + '%';
      addText(bar, 'span', '', 'atlas-wall-swatch').style.width = 100 * wall / scale + '%';
      addText(row, 'span', formatEnergy(total / divisor) + ' ' + unit, 'atlas-area-total');
      addText(row, 'span',
        'Rooftops ' + formatEnergy(roof / divisor) + ' ' + unit + ' · Façades ' + formatEnergy(wall / divisor) + ' ' + unit,
        'atlas-area-breakdown');
    }
    ui.chart.replaceChildren(rows);
    showArea();
  }

  function drawTable() {
    const area = ui.area.value;
    const sort = ui.sort.value;
    const tableKey = [previousPeriod, area, sort].join('|');
    if (tableKey === previousTable) return;
    previousTable = tableKey;

    const selection = rankedBlocks
      .filter(row => (!area || row.area === area) && row[sort] > 0)
      .sort((a, b) => b[sort] - a[sort] || b.total - a.total)
      .slice(0, 50);
    const focused = ui.body.contains(document.activeElement) ? document.activeElement : null;
    let nextFocus;
    const rows = document.createDocumentFragment();
    for (const { area, key, building, roof, wall, total } of selection) {
      const row = addText(rows, 'tr', '');
      const heading = addText(row, 'th', '');
      heading.scope = 'row';
      const name = state.buildingLabel?.(area, building) || building.name || 'Unnamed building · ' + building.id;
      const button = addText(heading, 'button', name, 'atlas-rank-building');
      button.type = 'button';
      button.dataset.area = area;
      button.dataset.block = key;
      if (focused?.dataset.area === area && focused.dataset.block === key) nextFocus = button;
      addText(row, 'td', areaLabel(area));
      for (const value of [roof, wall, total]) addText(row, 'td', formatEnergy(value / 1_000));
    }
    if (!selection.length) {
      const row = addText(rows, 'tr', '');
      addText(row, 'td', 'No positive modeled values for this selection.').colSpan = 5;
    }
    ui.body.replaceChildren(rows);
    if (focused) (nextFocus ?? ui.sort).focus({ preventScroll: true });
  }

  function render(options) {
    const root = document.getElementById('atlas-rankings');
    if (!root) return;
    state = options;
    if (dataset !== state.data || ui?.root !== root) {
      setup(root, Object.keys(state.data.sites));
      dataset = state.data;
      previousPeriod = previousTable = previousArea = undefined;
    }

    const period = state.hourly ? [state.day, state.wholeDay ? 'day' : state.hour].join('|') : 'annual';
    if (period !== previousPeriod) {
      previousPeriod = period;
      const hour = String(state.hour).padStart(2, '0') + ':00';
      const interval = state.hourly ? (state.wholeDay ? 'Selected day' : 'Hour starting ' + hour + ' HKT') : '2024 annual total';
      ui.period.textContent = interval + ' · Modeled incident solar energy across each study area';
      ui.caption.textContent = interval + ' · Modeled incident solar energy';
      measure();
      drawChart();
    }
    if (state.area !== previousArea) {
      previousArea = state.area;
      showArea();
    }
    drawTable();
  }

  window.solarRankings = { render };
})();
