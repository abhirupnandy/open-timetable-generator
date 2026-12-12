function wireRecordChoices(form) {
    const course = form.elements.namedItem('course_id');
    const parent = form.elements.namedItem('parent_group_id');
    const group = form.elements.namedItem('academic_group_id');
    const subject = form.elements.namedItem('subject_id');
    if (!course || (!parent && !group)) {
        return;
    }

    function restrict(select, available) {
        if (!select) {
            return;
        }
        for (const option of select.options) {
            option.disabled = option.hidden = option.value !== '' && !available(option);
        }
        if (select.selectedOptions[0]?.disabled) {
            select.value = '';
        }
    }

    function update() {
        const school = course.selectedOptions[0]?.dataset.schoolId;
        const inCourse = (option) => Boolean(course.value) && option.dataset.courseId === course.value;
        restrict(group, inCourse);
        restrict(parent, (option) => inCourse(option) && option.value !== form.dataset.recordId);
        restrict(subject, (option) => Boolean(course.value) && (!option.dataset.schoolId || option.dataset.schoolId === school));
    }

    course.addEventListener('change', update);
    update();
}

for (const form of document.querySelectorAll('[data-record-editor]')) {
    wireRecordChoices(form);
}

const recordDialog = document.querySelector('[data-record-dialog]');

if (recordDialog && typeof recordDialog.showModal === 'function') {
    const content = recordDialog.querySelector('[data-record-content]');
    let trigger;
    let load;
    let saving = false;

    function announceError(message) {
        document.dispatchEvent(new CustomEvent('portal:toast', {detail: {kind: 'error', message}}));
    }

    function showMessage(message, isError = false) {
        const heading = document.createElement('h2');
        heading.id = 'record-editor-heading';
        heading.textContent = trigger.dataset.recordOpen;
        const notice = document.createElement('p');
        notice.setAttribute('role', isError ? 'alert' : 'status');
        notice.textContent = message;
        const close = document.createElement('button');
        close.type = 'button';
        close.className = 'portal-button portal-button-secondary tw:mt-4';
        close.dataset.recordCancel = '';
        close.textContent = 'Close';
        content.replaceChildren(heading, notice, close);
    }

    function showForm(markup) {
        const page = new DOMParser().parseFromString(markup, 'text/html');
        const form = page.querySelector('[data-record-editor]');
        const heading = page.getElementById('record-editor-heading');
        if (!form || !heading) {
            return false;
        }
        content.replaceChildren(heading, form);
        wireRecordChoices(form);
        const error = form.querySelector('[data-record-form-error]');
        (error ?? heading).focus();
        if (error) {
            announceError(error.textContent.trim());
        }
        return true;
    }

    for (const link of document.querySelectorAll('[data-record-open]')) {
        link.setAttribute('aria-haspopup', 'dialog');
        link.addEventListener('click', async (event) => {
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
                return;
            }
            event.preventDefault();
            trigger = link;
            showMessage('Loading record form…');
            recordDialog.showModal();
            const url = new URL(link.href);
            url.searchParams.set('modal', '1');
            load = new AbortController();
            try {
                const response = await fetch(url, {signal: load.signal});
                if (!response.ok || !showForm(await response.text())) {
                    showMessage('This record form is unavailable. Reload the records page and try again.', true);
                }
            } catch (error) {
                if (error.name !== 'AbortError') {
                    showMessage('Could not load the form. Check the connection and try again.', true);
                }
            }
        });
    }

    recordDialog.addEventListener('click', (event) => {
        if (event.target.closest('[data-record-cancel]')) {
            event.preventDefault();
            if (!saving) {
                recordDialog.close();
            }
        }
    });
    recordDialog.addEventListener('cancel', (event) => {
        if (saving) {
            event.preventDefault();
        }
    });
    recordDialog.addEventListener('close', () => {
        load?.abort();
        trigger?.focus({preventScroll: true});
    });

    recordDialog.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (saving) {
            return;
        }
        const form = event.target;
        const save = form.querySelector('[type="submit"]');
        saving = save.disabled = true;
        const originalLabel = save.textContent;
        save.textContent = 'Saving…';
        let message = 'The record could not be saved. Reload the records page and try again.';
        try {
            const response = await fetch(form.action, {method: 'POST', body: new FormData(form)});
            if (response.ok && response.headers.get('Content-Type')?.includes('application/json')) {
                const result = await response.json();
                window.location.assign(result.location);
                return;
            }
            if (response.status === 422 && showForm(await response.text())) {
                return;
            }
        } catch {
            message = 'Could not reach the timetable service. Check the connection and try again.';
        } finally {
            saving = save.disabled = false;
            save.textContent = originalLabel;
        }
        let error = form.querySelector('[data-record-form-error]');
        if (!error) {
            error = document.createElement('p');
            error.className = 'portal-alert portal-alert-danger tw:mb-0';
            error.setAttribute('role', 'alert');
            error.setAttribute('data-record-form-error', '');
            error.tabIndex = -1;
            form.prepend(error);
        }
        error.textContent = message;
        error.focus();
        announceError(message);
    });
}
