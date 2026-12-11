(() => {
  'use strict';

  const hoursPerDay = 24;
  const kwhPerMwh = 1000;
  const format = new Intl.NumberFormat('en-HK', { maximumFractionDigits: 1 });
  let lastRender;

  function totalMwh(hours, dayIndex) {
    const start = dayIndex * hoursPerDay;
    return hours.slice(start, start + hoursPerDay).reduce((sum, value) => sum + value, 0) / kwhPerMwh;
  }

  function node(tag, text, className) {
    const item = document.createElement(tag);
    if (text) item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function dailyRow({ date, roof, wall, total }, maximum, current) {
    const row = document.createElement('tr');
    if (current) row.setAttribute('aria-current', 'true');

    const season = node('th', window.solarSeasons?.label(date) ?? date);
    season.scope = 'row';
    if (current) season.append(node('small', 'On map', 'season-on-map'));
    row.append(season);

    row.append(node('td', format.format(roof)), node('td', format.format(wall)));
    const combined = node('td', format.format(total), 'season-combined');
    const bar = node('div', '', 'season-bar');
    bar.setAttribute('aria-hidden', 'true');
    const roofs = node('span', '', 'season-roof');
    const facades = node('span', '', 'season-facade');
    roofs.style.width = `${100 * roof / maximum}%`;
    facades.style.width = `${100 * wall / maximum}%`;
    bar.append(roofs, facades);
    combined.append(bar);
    row.append(combined);
    return row;
  }

  function render({ data, area, day, areaLabel }) {
    const section = document.getElementById('season-comparison');
    const hours = data?.sites[area]?.hours;
    if (!section || !hours || !data.dates.length) return;
    const selectedDay = Number(day);
    const region = areaLabel?.(area) ?? area;
    if (
      lastRender?.section === section &&
      lastRender.data === data &&
      lastRender.area === area &&
      lastRender.day === selectedDay &&
      lastRender.region === region
    ) return;

    const totals = data.dates.map((date, index) => {
      const roof = totalMwh(hours.roof, index);
      const wall = totalMwh(hours.wall, index);
      return { date, roof, wall, total: roof + wall };
    });
    const maximum = Math.max(...totals.map(item => item.total)) || 1;
    const heading = node('h2', 'Daily solar energy by season');
    heading.id = 'season-comparison-title';
    const scope = node('p', region, 'season-region');
    const note = node('p', 'Modeled sunlight received across the selected study area on each representative day, summed over 24 hours in Hong Kong time. Values describe incident solar energy.');

    const table = document.createElement('table');
    const labels = table.createTHead().insertRow();
    for (const [text, className] of [
      ['Season', ''],
      ['Roofs (MWh)', 'season-roof-label'],
      ['Façades (MWh)', 'season-facade-label'],
      ['Combined (MWh)', '']
    ]) {
      const header = node('th', text, className);
      header.scope = 'col';
      labels.append(header);
    }
    const body = table.createTBody();
    totals.forEach((item, index) => body.append(dailyRow(item, maximum, index === selectedDay)));

    const scroll = node('div', '', 'season-table-scroll');
    scroll.setAttribute('role', 'region');
    scroll.setAttribute('aria-label', 'Representative day totals');
    scroll.tabIndex = 0;
    scroll.append(table);

    section.setAttribute('aria-labelledby', heading.id);
    section.replaceChildren(heading, scope, note, scroll);
    section.hidden = false;
    lastRender = { section, data, area, day: selectedDay, region };
  }

  window.solarSeasonComparison = { render };
})();
