(() => {
  'use strict';

  // The model samples the March equinox and the June and December solstices.
  // Calendar-month labels also support dates away from those representative days.
  const seasonByMonth = [
    'Winter', 'Winter', 'Spring', 'Spring', 'Spring', 'Summer',
    'Summer', 'Summer', 'Autumn', 'Autumn', 'Autumn', 'Winter',
  ];

  function name(isoDate) {
    const dateParts = /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/.exec(isoDate);
    return dateParts ? seasonByMonth[Number(dateParts[1]) - 1] : '';
  }

  function label(isoDate) {
    const season = name(isoDate);
    return season ? `${season} (${isoDate})` : isoDate;
  }

  window.solarSeasons = {name, label};
})();
