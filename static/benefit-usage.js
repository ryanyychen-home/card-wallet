(() => {
  if (/^#credit-/.test(window.location.hash)) {
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
  }
  document.querySelectorAll('[data-benefit-usage]').forEach((form) => {
    const status = form.querySelector('[name="usage_status"]');
    const fields = form.querySelector('.partial-fields');
    const used = form.querySelector('[name="used_amount"]');
    const message = form.querySelector('.usage-status');
    const expiry = form.querySelector('[name="expires_on"]');
    const usedOn = form.querySelector('[name="used_on"]');
    let saving = false;
    function update() {
      const partial = status.value === 'partial';
      fields.hidden = !partial;
      used.disabled = !partial;
      used.required = partial;
      if (usedOn) form.querySelector('.entry-used-date').hidden = status.value === 'unused';
    }
    update();
    status.addEventListener('change', () => {
      update();
      if (status.value === 'partial') {
        used.focus();
      } else {
        form.requestSubmit();
      }
    });
    form.querySelector('[name="expires_on"]').addEventListener('change', () => form.requestSubmit());
    if (usedOn) usedOn.addEventListener('change', () => form.requestSubmit());
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (saving || !form.reportValidity()) return;
      saving = true;
      const data = new FormData(form);
      const controls = [...form.querySelectorAll('input, select, button')];
      const previousDisabled = controls.map(control => control.disabled);
      controls.forEach(control => { control.disabled = true; });
      message.textContent = 'Saving…';
      try {
        const response = await fetch(form.action, {
          method: 'POST', body: data, credentials: 'same-origin',
          headers: { Accept: 'application/json' },
        });
        if (!response.ok) throw new Error();
        const result = await response.json();
        if (!result.saved) throw new Error();
        form.querySelector('.expiry-label').textContent = result.date_label;
        form.querySelector('.expiry-na').hidden = !result.date_na;
        expiry.hidden = result.date_na;
        expiry.value = result.credit_date;
        if (usedOn) usedOn.value = result.used_on;
        const remaining = form.closest('tr').querySelector('.benefit-remaining');
        const amount = document.createElement('strong');
        amount.textContent = Number(result.remaining).toLocaleString('en-US', { style: 'currency', currency: 'USD' });
        remaining.replaceChildren(amount);
        if (result.expired) {
          const note = document.createElement('p');
          note.className = 'small muted';
          note.textContent = 'Expired';
          remaining.append(note);
        }
        if (result.forfeited) {
          const note = document.createElement('p');
          note.className = 'small muted';
          note.textContent = 'Unused promo value forfeited';
          remaining.append(note);
        }
        message.textContent = 'Saved';
      } catch {
        message.textContent = 'Could not save. Please try again.';
      } finally {
        controls.forEach((control, index) => { control.disabled = previousDisabled[index]; });
        saving = false;
      }
    });
  });
})();
