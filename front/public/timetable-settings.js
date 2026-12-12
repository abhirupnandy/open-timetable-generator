const form = document.querySelector('[data-structured-settings]');

if (form) {
    let nextIndex = 0;
    const query = (selector) => [...form.querySelectorAll(selector)];
    const getPeriods = () => query('[data-setting-row="period"]');

    function updateCalendar() {
        const periods = getPeriods();
        if (!periods.length) {
            return;
        }

        const teachingDays = new Set(query('[data-calendar-day]:checked').map((day) => day.value));
        for (const cell of query('[data-calendar-col]')) {
            cell.classList.toggle('portal-calendar-off', !teachingDays.has(cell.dataset.calendarCol));
        }
        for (const [index, row] of periods.entries()) {
            row.querySelector('[data-period-number]').textContent = 'P' + (index + 1);
            row.querySelector('[data-period-start]').setAttribute('aria-label', 'Period ' + (index + 1) + ' start');
            row.querySelector('[data-period-end]').setAttribute('aria-label', 'Period ' + (index + 1) + ' end');
            row.querySelectorAll('[data-calendar-cell]').forEach((cell) => cell.replaceChildren());
            const remove = row.querySelector('[data-remove-setting]');
            if (remove) {
                remove.disabled = periods.length === 1;
                remove.setAttribute('aria-label', 'Remove period ' + (index + 1));
            }
        }

        for (const row of query('[data-setting-row="block"]')) {
            const day = row.querySelector('[data-block-day]').value;
            const number = row.querySelector('[data-block-period]').valueAsNumber;
            const label = row.querySelector('[data-block-label]').value;
            const period = periods[number - 1];
            if (!day || !period) {
                continue;
            }

            const cell = [...period.querySelectorAll('[data-calendar-cell]')].find((item) => item.dataset.calendarCol === day);
            if (cell) {
                const block = document.createElement('div');
                block.className = 'portal-block-label';
                block.textContent = label || 'Blocked';
                cell.append(block);
            }
        }
    }

    function refresh() {
        for (const container of query('[data-setting-rows]')) {
            const empty = container.querySelector(':scope > [data-empty-settings]');
            if (empty) {
                empty.hidden = Boolean(container.querySelector(':scope > [data-setting-row]'));
            }
        }
        updateCalendar();
    }

    form.addEventListener('click', (event) => {
        const add = event.target.closest('[data-add-setting]');
        const remove = event.target.closest('[data-remove-setting]');
        if (add) {
            const type = add.dataset.addSetting;
            const joint = add.closest('[data-joint-index]');
            const scope = type === 'member' ? joint : form;
            const template = scope.querySelector('[data-setting-template="' + type + '"]');
            const target = scope.querySelector('[data-setting-rows="' + type + '"]');
            const newRow = template.content.firstElementChild.cloneNode(true);
            const key = type === 'member' ? joint.dataset.jointIndex : 'new' + (++nextIndex);
            for (const input of newRow.querySelectorAll('[name]')) {
                input.name = input.name.replace('__row__', key).replace('__joint__', key);
            }
            if (type === 'joint') {
                newRow.dataset.jointIndex = key;
            }
            newRow.querySelectorAll('[data-add-setting], [data-remove-setting]').forEach((button) => {
                button.hidden = false;
            });
            target.insertBefore(newRow, target.querySelector(':scope > [data-empty-settings]'));
            newRow.querySelector('input, select')?.focus();
        } else if (remove) {
            const row = remove.closest('[data-setting-row]');
            const addControl = row.dataset.settingRow === 'member'
                ? row.closest('[data-joint-index]').querySelector('[data-add-setting="member"]')
                : form.querySelector('[data-add-setting="' + row.dataset.settingRow + '"]');
            const focusTarget = row.nextElementSibling?.querySelector('input, select')
                ?? row.previousElementSibling?.querySelector('input, select')
                ?? addControl;
            if (row.dataset.settingRow === 'period') {
                const number = getPeriods().indexOf(row) + 1;
                for (const input of query('[data-block-period], #calendar-lunch')) {
                    if (input.valueAsNumber === number) {
                        input.value = '';
                    } else if (input.valueAsNumber > number) {
                        input.value = input.valueAsNumber - 1;
                    }
                }
            }
            row.remove();
            focusTarget?.focus();
        } else {
            return;
        }
        refresh();
    });

    form.addEventListener('input', (event) => {
        if (event.target.matches('[data-calendar-day], [data-block-day], [data-block-period], [data-block-label]')) {
            updateCalendar();
        }
    });

    query('[data-add-setting], [data-remove-setting]').forEach((button) => {
        button.hidden = false;
    });
    refresh();
}
