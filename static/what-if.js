(() => {
  const form = document.getElementById('what-if-filters');
  if (!form) return;
  const candidate = form.elements.candidate;
  const month = form.elements.month;
  const start = form.elements.start_date;
  const end = form.elements.end_date;
  document.querySelectorAll('[data-scenario-field]').forEach(field => {
    const name = field.dataset.scenarioField;
    const applies = { apple_pay: 'apple-card', prime: 'chase-prime-visa', bofa_category: 'bofa-customized-cash', bilt_category: 'bilt-obsidian' };
    if (applies[name]) field.hidden = candidate.value !== applies[name];
  });
  function submit(input) {
    if (input === month) { start.value = ''; end.value = ''; }
    if (input === start || input === end) month.value = '';
    end.setCustomValidity(start.value && end.value && start.value > end.value ? 'End date must be on or after start date.' : '');
    form.requestSubmit();
  }
  form.addEventListener('change', event => {
    if (event.target.matches('select, input[type="number"]')) submit(event.target);
  });
  [start, end].forEach(input => window.cardWalletDateCommit(input, () => submit(input)));
})();
