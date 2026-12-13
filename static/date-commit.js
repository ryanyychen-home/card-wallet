// Native date fields emit intermediate years such as 0002 while being typed.
// Commit keyboard edits on blur/Enter; calendar selections can commit on change.
window.cardWalletDateCommit = (input, commit) => {
  if (!input || input.readOnly) return;
  let keyboardEditing = false;
  let committed = input.value;
  const save = () => {
    if (!input.validity.valid || (input.value && !/^\d{4}-\d{2}-\d{2}$/.test(input.value))) return;
    if (input.value === committed) return;
    committed = input.value;
    commit();
  };
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter') {
      event.preventDefault();
      keyboardEditing = false;
      save();
    } else if (!['Tab', 'Shift', 'Control', 'Alt', 'Meta', 'Escape'].includes(event.key)) {
      keyboardEditing = true;
    }
  });
  input.addEventListener('change', () => { if (!keyboardEditing) save(); });
  input.addEventListener('blur', () => { keyboardEditing = false; save(); });
};
