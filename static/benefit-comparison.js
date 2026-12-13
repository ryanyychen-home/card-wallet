(() => {
  const form = document.getElementById('benefit-comparison-filters');
  if (!form) return;
  const search = document.getElementById('category-search');
  const rows = [...document.querySelectorAll('.category-winner')];
  function filter() {
    const term = search.value.trim().toLocaleLowerCase();
    let count = 0;
    rows.forEach(row => {
      row.hidden = !row.dataset.category.includes(term);
      if (!row.hidden) count++;
      const toggle = row.querySelector('.category-toggle');
      document.getElementById(toggle.getAttribute('aria-controls')).hidden = row.hidden || toggle.getAttribute('aria-expanded') !== 'true';
    });
    document.getElementById('category-no-results').hidden = count > 0;
  }
  rows.forEach(row => {
    const toggle = row.querySelector('.category-toggle');
    toggle.addEventListener('click', () => {
      const expanded = toggle.getAttribute('aria-expanded') !== 'true';
      toggle.setAttribute('aria-expanded', String(expanded));
      toggle.querySelector('span').textContent = expanded ? '▾' : '▸';
      filter();
    });
  });
  search.addEventListener('input', filter);
  form.addEventListener('change', event => {
    if (event.target.matches('input[type="number"]')) form.requestSubmit();
  });
  filter();
})();
