const shell = document.querySelector('[data-portal-shell]');

if (shell) {
    const sidebar = shell.querySelector('[data-portal-sidebar]');
    const workspace = shell.querySelector('[data-portal-workspace]');
    const toggle = shell.querySelector('[data-nav-toggle]');
    const close = sidebar.querySelector('[data-nav-close]');
    const backdrop = shell.querySelector('.portal-backdrop');
    const desktop = window.matchMedia('(min-width: 64rem)');

    shell.dataset.enhanced = '';
    toggle.hidden = false;
    close.hidden = false;

    function setNavigation(open, restoreFocus = false) {
        shell.toggleAttribute('data-nav-open', open);
        toggle.setAttribute('aria-expanded', String(open));
        backdrop.hidden = !open;
        workspace.inert = open;
        sidebar.inert = !desktop.matches && !open;
        document.body.classList.toggle('portal-nav-open', open);
        if (open) {
            sidebar.setAttribute('role', 'dialog');
            sidebar.setAttribute('aria-modal', 'true');
            sidebar.setAttribute('aria-label', 'Main navigation');
            close.focus();
        } else {
            for (const attribute of ['role', 'aria-modal', 'aria-label']) {
                sidebar.removeAttribute(attribute);
            }
            if (restoreFocus && !desktop.matches) {
                toggle.focus();
            }
        }
    }

    toggle.addEventListener('click', () => setNavigation(true));
    for (const trigger of shell.querySelectorAll('[data-nav-close]')) {
        trigger.addEventListener('click', () => setNavigation(false, true));
    }
    desktop.addEventListener('change', () => setNavigation(false));
    document.addEventListener('keydown', (event) => {
        if (!shell.hasAttribute('data-nav-open')) {
            return;
        }
        if (event.key === 'Escape') {
            setNavigation(false, true);
        } else if (event.key === 'Tab') {
            const links = [...sidebar.querySelectorAll('a[href], button, summary')].filter((item) => item.getClientRects().length);
            const first = links[0];
            const last = links.at(-1);
            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        }
    });
    setNavigation(false);
}

for (const button of document.querySelectorAll('[data-password-toggle]')) {
    const input = document.getElementById(button.getAttribute('aria-controls'));
    button.hidden = false;
    button.addEventListener('click', () => {
        const reveal = input.type === 'password';
        input.type = reveal ? 'text' : 'password';
        button.textContent = reveal ? 'Hide' : 'Show';
        button.setAttribute('aria-pressed', String(reveal));
    });
}

for (const nav of document.querySelectorAll('.portal-tabs')) {
    const current = nav.querySelector('[aria-current]');
    if (current && current.getBoundingClientRect().right > nav.getBoundingClientRect().right) {
        nav.scrollLeft = current.offsetLeft - nav.offsetLeft;
    }
}

const tableCollator = new Intl.Collator(undefined, {numeric: true, sensitivity: 'base'});

for (const table of document.querySelectorAll('[data-sortable-table]')) {
    const body = table.tBodies[0];
    const rows = Array.from(body.rows).filter((row) => !row.hasAttribute('data-table-empty'));
    if (rows.length < 2) {
        continue;
    }

    const headers = [...table.tHead.querySelectorAll('[data-sortable-column]')];
    for (const header of headers) {
        const index = header.cellIndex;
        const numeric = header.dataset.sortableColumn === 'number';
        const values = new Map(rows.map((row) => {
            const cell = row.cells[index];
            return [row, cell.dataset.sortValue ?? cell.textContent.trim()];
        }));
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'portal-table-sort';
        button.textContent = header.textContent.trim();
        const icon = document.createElement('span');
        icon.className = 'portal-table-sort-icon';
        icon.setAttribute('aria-hidden', 'true');
        button.append(icon);
        header.replaceChildren(button);

        button.addEventListener('click', () => {
            const ascending = header.getAttribute('aria-sort') !== 'ascending';
            for (const other of headers) {
                other.removeAttribute('aria-sort');
            }
            header.setAttribute('aria-sort', ascending ? 'ascending' : 'descending');
            rows.sort((a, b) => {
                const left = values.get(a);
                const right = values.get(b);
                if (!left || !right) {
                    return Number(!left) - Number(!right);
                }
                const comparison = numeric ? Number(left) - Number(right) : tableCollator.compare(left, right);
                return ascending ? comparison : -comparison;
            });
            const empty = body.querySelector('[data-table-empty]');
            const sortedRows = document.createDocumentFragment();
            for (const row of rows) {
                sortedRows.append(row);
            }
            body.append(sortedRows);
            if (empty) {
                body.append(empty);
            }
        });
    }
}

for (const search of document.querySelectorAll('[data-table-search]')) {
    const id = search.getAttribute('aria-controls');
    const body = document.getElementById(id).tBodies[0];
    const empty = body.querySelector('[data-table-empty]');
    const count = document.querySelector(`[data-table-search-count="${id}"]`);
    const rows = Array.from(body.rows).filter((row) => row !== empty).map((row) => {
        const text = Array.from(row.cells)
            .filter((cell) => !cell.hasAttribute('data-search-ignore'))
            .map((cell) => cell.textContent.trim()).join(' ').toLocaleLowerCase();
        return {row, text};
    });
    search.closest('[data-table-search-wrap]').hidden = false;
    function applySearch() {
        const terms = search.value.toLocaleLowerCase().trim().split(/\s+/);
        let visible = 0;
        for (const {row, text} of rows) {
            row.hidden = !terms.every((term) => text.includes(term));
            visible += Number(!row.hidden);
        }
        empty.hidden = visible > 0;
        count.textContent = `${visible}${visible < rows.length ? ` of ${rows.length}` : ''} ${rows.length === 1 ? 'account' : 'accounts'}`;
    }
    search.addEventListener('input', applySearch);
    applySearch();
}

for (const confirmation of document.querySelectorAll('[data-portal-confirmation]')) {
    const dialog = confirmation.querySelector('[data-confirm-dialog]');
    if (typeof dialog.showModal !== 'function') {
        continue;
    }

    const fallback = confirmation.querySelector('[data-confirm-fallback]');
    const form = confirmation.querySelector('[data-confirm-form]');
    const trigger = confirmation.querySelector('[data-confirm-open]');
    const cancel = form.querySelector('[data-confirm-cancel]');
    dialog.append(form);
    fallback.hidden = true;
    trigger.hidden = false;
    cancel.hidden = false;

    trigger.addEventListener('click', () => {
        dialog.showModal();
        cancel.focus();
    });
    cancel.addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => {
        if (form.hasAttribute('data-confirm-preserve-selection')) {
            form.elements.namedItem('confirm').checked = false;
        } else {
            form.reset();
        }
        trigger.focus();
    });
}
