(() => {
  const form = document.getElementById('transaction-filters') || document.getElementById('statement-filters');
  if (!form) return;
  function submitFilter(target) {
    const start = form.querySelector('[name="start_date"]');
    const end = form.querySelector('[name="end_date"]');
    const month = form.querySelector('[name="month"]');
    if (target === month && start && end) {
      start.value = '';
      end.value = '';
    } else if (target.matches('input[type="date"]') && month) {
      month.value = '';
    }
    if (start && end) {
      end.setCustomValidity(start.value && end.value && start.value > end.value ? 'End date must be on or after start date.' : '');
    }
    form.requestSubmit();
  }
  form.addEventListener('change', (event) => {
    if (event.target.matches('select')) submitFilter(event.target);
  });
  form.querySelectorAll('input[type="date"]').forEach(input => window.cardWalletDateCommit(input, () => submitFilter(input)));
})();
