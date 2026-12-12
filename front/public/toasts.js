const toastRegion = document.querySelector('[data-portal-toasts]');

if (toastRegion) {
    const list = toastRegion.querySelector('[data-toast-list]');
    const template = toastRegion.querySelector('[data-toast-template]');
    const titles = new Map([
        ['success', 'Success'],
        ['warning', 'Warning'],
        ['error', 'Error'],
        ['info', 'Notice'],
    ]);
    const lifetimes = {success: 5500, warning: 8500, info: 6500};
    const storageKey = 'portal-toast-after-reload';

    function show(toast, announce) {
        const kind = toast.dataset.toast;
        const content = toast.querySelector('[data-toast-text]').textContent;
        const close = toast.querySelector('[data-toast-close]');
        close.hidden = false;
        let remaining = lifetimes[kind];
        let startedAt;
        let timer;
        let hovered = false;

        function dismiss() {
            window.clearTimeout(timer);
            toast.remove();
        }

        function pause() {
            if (timer !== undefined) {
                window.clearTimeout(timer);
                remaining -= performance.now() - startedAt;
                timer = undefined;
            }
        }

        function resume() {
            if (remaining !== undefined && timer === undefined && !hovered && !toast.contains(document.activeElement)) {
                startedAt = performance.now();
                timer = window.setTimeout(dismiss, remaining);
            }
        }

        close.addEventListener('click', dismiss);
        toast.addEventListener('mouseenter', () => {
            hovered = true;
            pause();
        });
        toast.addEventListener('mouseleave', () => {
            hovered = false;
            resume();
        });
        toast.addEventListener('focusin', pause);
        toast.addEventListener('focusout', () => window.setTimeout(resume, 0));
        resume();

        if (announce) {
            const region = toastRegion.querySelector(kind === 'error' ? '[data-toast-alert]' : '[data-toast-status]');
            const announcement = document.createElement('div');
            announcement.textContent = titles.get(kind) + '. ' + content;
            region.append(announcement);
            window.setTimeout(() => announcement.remove(), 10000);
        }
    }

    function add({kind, message} = {}, announce = true) {
        if (typeof message !== 'string' || !message.trim()) {
            return;
        }
        kind = titles.has(kind) ? kind : 'info';
        const toast = template.content.firstElementChild.cloneNode(true);
        toast.dataset.toast = kind;
        toast.querySelector('[data-toast-title]').textContent = titles.get(kind);
        toast.querySelector('[data-toast-text]').textContent = message.trim();
        list.append(toast);
        show(toast, announce);
    }

    const initial = [...list.querySelectorAll('[data-toast]')];
    for (const toast of initial) {
        show(toast, true);
    }
    for (const notice of document.querySelectorAll('[data-toast-message]')) {
        add({kind: notice.dataset.toastKind, message: notice.dataset.toastMessage}, false);
    }

    document.addEventListener('portal:toast', (event) => add(event.detail));
    document.addEventListener('portal:toast-after-reload', (event) => {
        try {
            sessionStorage.setItem(storageKey, JSON.stringify({path: location.pathname, toast: event.detail}));
        } catch {
            add(event.detail);
            event.preventDefault();
        }
    });

    let validationNoticePending = false;
    document.addEventListener('invalid', () => {
        if (!validationNoticePending) {
            validationNoticePending = true;
            add({kind: 'warning', message: 'Check the highlighted fields before submitting.'});
            window.setTimeout(() => { validationNoticePending = false; }, 0);
        }
    }, true);

    try {
        const pending = JSON.parse(sessionStorage.getItem(storageKey));
        sessionStorage.removeItem(storageKey);
        if (pending?.path === location.pathname) {
            add(pending.toast);
        }
    } catch {
        // The page still displays inline run status when browser storage is unavailable.
    }
}
