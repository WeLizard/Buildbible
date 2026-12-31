// Russian counting words for every screen: 1 вещь, 2 вещи, 5 вещей.
(function () {
  const plural = (n, one, few, many) => {
    const d = n % 10, h = n % 100;
    return d === 1 && h !== 11 ? one : d >= 2 && d <= 4 && (h < 12 || h > 14) ? few : many;
  };
  // A moment of the journal, which is kept in UTC, by the clock of who reads it; a day without an hour stays a day.
  const when = iso => {
    const said = String(iso || ''), day = /^\d{4}-\d{2}-\d{2}$/.test(said), d = new Date(day ? `${said}T00:00` : said);
    if (!said || isNaN(d)) return said;
    const year = d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric';
    return d.toLocaleString('ru-RU', { day: 'numeric', month: 'short', year, ...(day ? {} : { hour: '2-digit', minute: '2-digit' }) });
  };
  window.BBWords = { plural, when };
})();
