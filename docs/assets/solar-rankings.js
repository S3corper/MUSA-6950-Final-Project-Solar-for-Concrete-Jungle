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
  let previousHourPeriod;
  let previousLandPeriod;
  let previousSeasonSelection;
  let previousRankingPeriod;
  let rankedBlocks;
  let previousArea;
  let previousTable;

  function areaChartMarkup(id, heading, label) {
    return `
      <section class="panel atlas-area-comparison" aria-labelledby="${id}">
        <div class="atlas-chart-heading"><h2 id="${id}">${heading}</h2></div>
        <p class="atlas-rank-period"></p>
        <ul class="atlas-rank-legend" aria-label="Chart legend">
          <li><span class="atlas-roof-swatch" aria-hidden="true"></span> Rooftops</li>
          <li><span class="atlas-wall-swatch" aria-hidden="true"></span> Façades</li>
        </ul>
        <ul class="atlas-area-bars" aria-label="${label}"></ul>
      </section>
    `;
  }

  function addChartControl(section, label, source, eventType) {
    const header = section.querySelector('.atlas-chart-heading');
    const wrapper = addText(header, 'label', label, 'atlas-chart-control');
    const control = source.cloneNode(true);
    control.id = 'chart-' + source.id;
    wrapper.append(control);
    control.addEventListener(eventType, () => {
      source.value = control.value;
      source.dispatchEvent(new Event(eventType, {bubbles: true}));
    });
    return control;
  }

  function setup(root, areas) {
    const land = document.getElementById('atlas-land-comparison');
    land.innerHTML = areaChartMarkup('atlas-land-heading', 'Regional comparison per km² of land',
      'Modeled incident solar energy per square kilometer of land by area');
    const season = document.getElementById('season-comparison');
    if (state.hourly) {
      season.innerHTML = areaChartMarkup('season-comparison-title', 'Daily solar energy by season',
        'Modeled incident solar energy for each representative day');
      season.hidden = false;
    }
    root.innerHTML = `
      ${areaChartMarkup('atlas-area-heading', 'Four-area comparison', 'Modeled incident solar energy by area')}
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
      landChart: land.querySelector('.atlas-area-bars'),
      landPeriod: land.querySelector('.atlas-rank-period'),
      seasonChart: season.querySelector('.atlas-area-bars'),
      seasonPeriod: season.querySelector('.atlas-rank-period'),
      sort: find('.atlas-rank-sort'),
      area: find('.atlas-rank-area'),
      caption: find('.atlas-rank-caption'),
      body: find('tbody'),
    };
    if (state.hourly) {
      const {season: mapSeason, area: mapArea, hour: mapHour} = state.mapControls;
      ui.controls = {
        season: addChartControl(land, 'Season', mapSeason, 'change'),
        area: addChartControl(season, 'Area', mapArea, 'change'),
        hour: addChartControl(root, 'Hour (HKT)', mapHour, 'input'),
      };
    }
    for (const area of areas) ui.area.add(new Option(areaLabel(area), area));
    ui.sort.addEventListener('change', drawTable);
    ui.area.addEventListener('change', drawTable);
    ui.body.addEventListener('click', event => {
      const button = event.target.closest('button[data-block]');
      if (button) state.selectBuilding(button.dataset.area, button.dataset.block);
    });
  }

  function syncChartControls(interval) {
    const {season, area, hour} = state.mapControls;
    ui.controls.season.value = season.value;
    ui.controls.area.value = area.value;
    ui.controls.hour.min = hour.min;
    ui.controls.hour.max = hour.max;
    ui.controls.hour.value = hour.value;
    ui.controls.hour.disabled = hour.disabled;
    ui.controls.hour.setAttribute('aria-valuetext', interval);
  }

  function areaLabel(name) {
    return state.areaLabel?.(name) ?? labels[name] ?? name;
  }

  function dailyEnergy(values, day = state.day) {
    const start = day * 24;
    let sum = 0;
    for (let offset = 0; offset < 24; offset++) sum += values[start + offset];
    return sum;
  }

  function drawLandComparison() {
    const date = state.data.dates[state.day];
    const season = window.solarSeasons?.label(date) ?? date;
    const unit = state.hourly ? 'MWh/km²' : 'GWh/km²';
    ui.landPeriod.textContent = state.hourly
      ? `${season} · Modeled incident solar energy for the representative day · ${unit} of land`
      : `2024 annual modeled incident solar energy · ${unit} of land`;
    const landRates = Object.entries(state.data.sites).map(([area, {stats, hours}]) => {
      const landKm2 = stats.land_km2;
      const roof = state.hourly ? dailyEnergy(hours.roof) / landKm2 / 1_000 : stats.annual_roof_mwh_per_land_km2 / 1_000;
      const wall = state.hourly ? dailyEnergy(hours.wall) / landKm2 / 1_000 : stats.annual_wall_mwh_per_land_km2 / 1_000;
      return {key: area, label: areaLabel(area), roof, wall, total: roof + wall, detail: ['Land area', landKm2.toFixed(3) + ' km²']};
    });
    drawChart(ui.landChart, landRates, 1, unit);
  }

  function drawSeasonComparison() {
    const {hours, stats} = state.data.sites[state.area];
    const currentDate = state.data.dates[state.day];
    ui.seasonPeriod.textContent = `${areaLabel(state.area)} · Land area ${stats.land_km2.toFixed(3)} km² · 24-hour incident energy in MWh`;
    const days = state.data.dates.map((date, day) => {
      const roof = dailyEnergy(hours.roof, day);
      const wall = dailyEnergy(hours.wall, day);
      return {key: date, label: window.solarSeasons?.label(date) ?? date, roof, wall, total: roof + wall,
        onMap: date === currentDate};
    });
    drawChart(ui.seasonChart, days, 1_000, 'MWh', currentDate);
  }

  function measureBuildings(hourIndex) {
    rankedBlocks = [];
    const energy = state.wholeDay ? dailyEnergy : values => values[hourIndex];
    for (const [name, source] of Object.entries(state.data.sites)) {
      for (const [key, building] of Object.entries(source.blocks)) {
        const roof = state.hourly ? energy(building.hourRoof) : building.roof;
        const wall = state.hourly ? energy(building.hourWall) : building.wall;
        rankedBlocks.push({ area: name, key, building, roof, wall, total: roof + wall });
      }
    }
  }

  function showCurrent(chart, key) {
    for (const row of chart.children) {
      if (row.dataset.key === key) row.setAttribute('aria-current', 'true');
      else row.removeAttribute('aria-current');
    }
  }

  function drawChart(chart, values, divisor, unit, current = state.area) {
    const scale = Math.max(1, ...values.map(row => row.total));
    const rows = document.createDocumentFragment();
    for (const {key, label, roof, wall, total, detail, onMap} of values) {
      const row = addText(rows, 'li', '', 'atlas-area-row');
      row.dataset.key = key;
      const name = addText(row, 'strong', label, 'atlas-area-name');
      if (onMap) addText(name, 'small', 'On map', 'atlas-season-on-map');
      const bar = addText(row, 'div', '', 'atlas-area-bar');
      bar.setAttribute('aria-hidden', 'true');
      addText(bar, 'span', '', 'atlas-roof-swatch').style.width = 100 * roof / scale + '%';
      addText(bar, 'span', '', 'atlas-wall-swatch').style.width = 100 * wall / scale + '%';
      addText(row, 'span', formatEnergy(total / divisor) + ' ' + unit, 'atlas-area-total');
      addText(row, 'span',
        'Rooftops ' + formatEnergy(roof / divisor) + ' ' + unit + ' · Façades ' + formatEnergy(wall / divisor) + ' ' + unit,
        'atlas-area-breakdown');
      if (detail) {
        const side = addText(row, 'div', '', 'atlas-area-detail');
        addText(side, 'span', detail[0]);
        addText(side, 'strong', detail[1]);
      }
    }
    chart.replaceChildren(rows);
    showCurrent(chart, current);
  }

  function drawTable() {
    const area = ui.area.value;
    const sort = ui.sort.value;
    const tableKey = [previousRankingPeriod, area, sort].join('|');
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
      previousHourPeriod = previousLandPeriod = previousRankingPeriod = previousTable = previousArea = undefined;
      previousSeasonSelection = undefined;
    }

    const hourIndex = state.day * 24 + state.hour;
    const hourPeriod = state.hourly ? hourIndex : 'annual';
    const landPeriod = state.hourly ? state.day : 'annual';
    const rankingPeriod = state.hourly && state.wholeDay ? `day:${state.day}` : hourPeriod;
    const interval = state.hourly
      ? `From ${state.hourLabel(state.hour)} HKT to ${state.hourLabel(state.hour + 1)} HKT`
      : '2024 annual total';
    if (state.hourly) syncChartControls(interval);
    if (landPeriod !== previousLandPeriod) {
      previousLandPeriod = landPeriod;
      drawLandComparison();
    }
    if (state.hourly) {
      const seasonSelection = `${state.area}|${state.day}`;
      if (seasonSelection !== previousSeasonSelection) {
        previousSeasonSelection = seasonSelection;
        drawSeasonComparison();
      }
    }
    if (hourPeriod !== previousHourPeriod) {
      previousHourPeriod = hourPeriod;
      ui.period.textContent = interval + ' · Modeled incident solar energy across each study area';
      const totals = Object.entries(state.data.sites).map(([area, {stats, hours}]) => {
        const roof = state.hourly ? hours.roof[hourIndex] : stats.annual_roof_kwh;
        const wall = state.hourly ? hours.wall[hourIndex] : stats.annual_wall_kwh;
        return {key: area, label: areaLabel(area), roof, wall, total: roof + wall};
      });
      drawChart(ui.chart, totals, state.hourly ? 1_000 : 1_000_000, state.hourly ? 'MWh' : 'GWh');
    }
    if (rankingPeriod !== previousRankingPeriod) {
      previousRankingPeriod = rankingPeriod;
      const rankingInterval = state.hourly && state.wholeDay ? 'Selected day' : interval;
      ui.caption.textContent = rankingInterval + ' · Modeled incident solar energy';
      measureBuildings(hourIndex);
    }
    if (state.area !== previousArea) {
      previousArea = state.area;
      showCurrent(ui.chart, state.area);
      showCurrent(ui.landChart, state.area);
    }
    drawTable();
  }

  window.solarRankings = { render };
})();
