const bulkActions = document.querySelector('[data-record-bulk]');

if (bulkActions) {
    const selections = [...document.querySelectorAll('[data-record-select]')];
    const selectAll = document.querySelector('[data-record-select-all]');
    const count = bulkActions.querySelector('[data-record-bulk-count]');
    const list = bulkActions.querySelector('[data-record-bulk-list]');
    const open = bulkActions.querySelector('[data-confirm-open]');
    const submit = bulkActions.querySelector('[type="submit"]');

    function updateSelection() {
        const selected = selections.filter((control) => control.checked);
        selectAll.checked = selected.length === selections.length;
        selectAll.indeterminate = selected.length > 0 && selected.length < selections.length;
        count.textContent = `${selected.length} selected`;
        open.disabled = submit.disabled = selected.length === 0;
        list.hidden = selected.length === 0;
        list.replaceChildren(...selected.map((control) => {
            const item = document.createElement('li');
            item.textContent = control.dataset.recordSelect;
            return item;
        }));
    }

    selectAll.hidden = count.hidden = false;
    selectAll.addEventListener('change', () => {
        for (const control of selections) {
            control.checked = selectAll.checked;
        }
        updateSelection();
    });
    for (const control of selections) {
        control.addEventListener('change', updateSelection);
    }
    updateSelection();
}
