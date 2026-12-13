(() => {
  const form = document.getElementById('transaction-filters') || document.getElementById('statement-filters');
  if (!form) return;
  form.addEventListener('change', (event) => {
    if (!event.target.matches('select, input[type="date"]')) return;
    const start = form.querySelector('[name="start_date"]');
    const end = form.querySelector('[name="end_date"]');
    const month = form.querySelector('[name="month"]');
    if (event.target === month && start && end) {
      start.value = '';
      end.value = '';
    } else if (event.target.matches('input[type="date"]') && month) {
      month.value = '';
    }
    if (start && end) {
      end.setCustomValidity(start.value && end.value && start.value > end.value ? 'End date must be on or after start date.' : '');
    }
    form.requestSubmit();
  });
})();
