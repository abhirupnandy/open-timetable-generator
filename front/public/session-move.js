const moveDialog = document.querySelector('[data-move-dialog]');

if (moveDialog && typeof moveDialog.showModal === 'function') {
    const form = moveDialog.querySelector('form');
    const fields = form.elements;
    const summary = moveDialog.querySelector('[data-move-summary]');
    const slot = moveDialog.querySelector('[data-move-slot]');
    const error = moveDialog.querySelector('[data-move-error]');
    const cancel = moveDialog.querySelector('[data-move-cancel]');
    const save = form.querySelector('[type="submit"]');
    const periods = new Map(Array.from(fields.period.options, (option) => [Number(option.value), option]));
    let activeCard;

    const grid = document.querySelector('[data-move-grid]');
    let draggedCard;
    let dropPeriod;

    function durationOf(card) {
        return Number(card.dataset.moveEnd) - Number(card.dataset.moveStart) + 1;
    }

    function fitsPeriod(start, duration) {
        return duration > 0 && Array.from({length: duration}, (_, offset) => start + offset)
            .every((period) => periods.has(period));
    }

    function openMove(card, targetDay = card.dataset.moveDay, targetPeriod = card.dataset.moveStart) {
        activeCard = card;
        const {moveSession, moveDay, moveStart, moveEnd, moveSubject, moveGroup, moveRoom, moveFaculty} = card.dataset;
        form.reset();
        error.hidden = true;
        fields.session.value = moveSession;
        fields.day.value = targetDay;
        const duration = durationOf(card);
        for (const [number, option] of periods) {
            const fits = fitsPeriod(number, duration);
            option.hidden = option.disabled = !fits;
            if (fits) {
                const last = periods.get(number + duration - 1);
                const range = duration > 1 ? `P${number}–P${last.value}` : `P${number}`;
                const time = option.dataset.start && last.dataset.end ? ` · ${option.dataset.start}–${last.dataset.end}` : '';
                option.textContent = range + time;
            }
        }
        fields.period.value = targetPeriod;
        if (fields.period.selectedOptions[0]?.disabled) {
            fields.period.selectedIndex = -1;
        }
        summary.textContent = `${moveSubject} · ${moveGroup}`;
        const day = Array.from(fields.day.options).find((option) => option.value === moveDay)?.textContent ?? moveDay;
        slot.textContent = `Currently ${day}, P${moveStart}${duration > 1 ? `–P${moveEnd}` : ''}`;
        moveDialog.querySelector('[data-move-current-room]').textContent = `Keep ${moveRoom || 'online'}`;
        moveDialog.querySelector('[data-move-current-faculty]').textContent = `Keep ${moveFaculty}`;
        moveDialog.showModal();
        fields.day.focus();
    }

    for (const card of document.querySelectorAll('[data-move-session]')) {
        card.setAttribute('aria-haspopup', 'dialog');
        card.draggable = grid?.contains(card) ?? false;
        card.addEventListener('click', (event) => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
                return;
            }
            event.preventDefault();
            openMove(card);
        });
    }

    function showDropTarget(period = null) {
        if (dropPeriod !== period) {
            dropPeriod?.removeAttribute('data-drop-target');
            dropPeriod = period;
            dropPeriod?.setAttribute('data-drop-target', '');
        }
    }

    if (grid) {
        document.querySelector('[data-drag-hint]').hidden = false;
        grid.addEventListener('dragstart', (event) => {
            draggedCard = event.target.closest('[data-move-session]');
            if (draggedCard) {
                event.dataTransfer.setData('text/plain', draggedCard.dataset.moveSession);
                event.dataTransfer.effectAllowed = 'move';
                draggedCard.setAttribute('data-dragging', '');
            }
        });
        grid.addEventListener('dragover', (event) => {
            if (!draggedCard) {
                return;
            }
            const day = event.target.closest('[data-drop-day]');
            const period = day && Array.from(day.querySelectorAll('[data-drop-period]')).find((cell) => {
                const {left, right} = cell.getBoundingClientRect();
                return event.clientX >= left && event.clientX < right;
            });
            if (!period || !fitsPeriod(Number(period.dataset.dropPeriod), durationOf(draggedCard))) {
                showDropTarget();
                return;
            }
            event.preventDefault();
            event.dataTransfer.dropEffect = 'move';
            showDropTarget(period);
        });
        grid.addEventListener('dragleave', (event) => {
            if (!grid.contains(event.relatedTarget)) {
                showDropTarget();
            }
        });
        grid.addEventListener('drop', (event) => {
            if (!draggedCard || !dropPeriod) {
                return;
            }
            event.preventDefault();
            const card = draggedCard;
            const day = dropPeriod.closest('[data-drop-day]').dataset.dropDay;
            const period = dropPeriod.dataset.dropPeriod;
            finishDrag();
            openMove(card, day, period);
        });
        grid.addEventListener('dragend', finishDrag);
    }

    function finishDrag() {
        showDropTarget();
        draggedCard?.removeAttribute('data-dragging');
        draggedCard = null;
    }

    cancel.addEventListener('click', () => moveDialog.close());
    moveDialog.addEventListener('cancel', (event) => {
        if (save.disabled) {
            event.preventDefault();
        }
    });
    moveDialog.addEventListener('close', () => activeCard?.focus());

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (save.disabled) {
            return;
        }
        const body = new FormData(form);
        const placement = body.get('placement');
        body.delete('placement');
        if (placement === 'online') {
            body.set('online', '1');
        } else if (placement.startsWith('room:')) {
            body.set('room', placement.slice('room:'.length));
        }
        error.hidden = true;
        cancel.disabled = save.disabled = true;
        save.textContent = 'Saving…';
        try {
            const response = await fetch(form.action, {
                method: 'POST',
                headers: {Accept: 'application/json'},
                body,
            });
            const result = await response.json().catch(() => ({}));
            if (response.ok && result.location) {
                window.location.assign(result.location);
                return;
            }
            showError(result.detail ?? 'The session could not be saved. Reload the page and try again.');
        } catch {
            showError('The timetable service could not be reached. Check the connection and try again.');
        } finally {
            cancel.disabled = save.disabled = false;
            save.textContent = 'Save as draft';
        }
    });

    function showError(message) {
        error.textContent = message;
        error.hidden = false;
        document.dispatchEvent(new CustomEvent('portal:toast', {detail: {kind: 'error', message}}));
    }
}
