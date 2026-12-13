(() => {
  const form = document.getElementById('statement-review');
  const rows = document.getElementById('transaction-rows');
  const totalForms = document.getElementById('id_tx-TOTAL_FORMS');
  function refresh() {
    for (const row of rows.querySelectorAll('tr')) {
      const excluded = row.querySelector('[name$="-DELETE"]').checked;
      row.classList.toggle('excluded', excluded);
    }
  }
  document.getElementById('add-transaction').addEventListener('click', () => {
    const index = Number(totalForms.value);
    if (index >= 500) return;
    const template = document.getElementById('transaction-template');
    const container = document.createElement('tbody');
    container.innerHTML = template.innerHTML.replaceAll('__prefix__', String(index));
    rows.append(container.firstElementChild);
    totalForms.value = index + 1;
    rows.lastElementChild.querySelector('input').focus();
    refresh();
  });
  form.addEventListener('input', refresh);
  refresh();
})();
