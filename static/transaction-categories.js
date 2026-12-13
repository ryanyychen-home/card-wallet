(() => {
  for (const form of document.querySelectorAll('.category-form')) {
    const select = form.querySelector('select');
    let previous = select.value;
    select.addEventListener('change', async () => {
      const status = form.querySelector('.category-status');
      const data = new FormData(form);
      select.disabled = true;
      status.textContent = 'Saving merchant category…';
      try {
        const response = await fetch(form.action, {
          method: 'POST', body: data, credentials: 'same-origin',
          headers: {Accept: 'application/json'},
        });
        if (!response.ok) throw new Error('Save failed');
        const result = await response.json();
        if (!result.saved) throw new Error('Save failed');
        window.location.reload();
      } catch {
        select.value = previous;
        select.disabled = false;
        status.textContent = 'Could not save. Please try again.';
      }
    });
  }
})();
