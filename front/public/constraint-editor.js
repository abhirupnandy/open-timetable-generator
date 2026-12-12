const editor = document.querySelector('[data-constraint-editor]');

if (editor) {
    const source = editor.querySelector('textarea');
    const settings = editor.querySelector('[data-settings-fields]');
    const raw = editor.querySelector('[data-settings-json]');
    const toggle = editor.querySelector('[data-settings-toggle]');
    let controls = [];

    function labelFor(key) {
        const label = key.replaceAll('_', ' ');
        return label.charAt(0).toUpperCase() + label.slice(1);
    }

    function field(parent, key, value, target) {
        const row = document.createElement('label');
        row.className = 'portal-setting';
        const longList = Array.isArray(value) && JSON.stringify(value).length > 36;
        if (longList) {
            row.classList.add('portal-setting-wide');
        }
        const label = document.createElement('span');
        label.textContent = labelFor(key);
        row.append(label);

        let input;
        let read;
        if (key === 'mode' && ['off', 'soft', 'hard'].includes(value)) {
            input = document.createElement('select');
            input.className = 'portal-select';
            for (const mode of ['off', 'soft', 'hard']) {
                input.add(new Option(labelFor(mode), mode, false, mode === value));
            }
            read = () => input.value;
        } else if (typeof value === 'boolean') {
            input = document.createElement('select');
            input.className = 'portal-select';
            input.add(new Option('Enabled', 'true', false, value));
            input.add(new Option('Disabled', 'false', false, !value));
            read = () => input.value === 'true';
        } else if (longList) {
            input = document.createElement('textarea');
            input.className = 'portal-input portal-config-editor';
            input.rows = Math.min(10, Math.max(2, value?.length ?? 1));
            input.spellcheck = false;
            input.value = JSON.stringify(value, null, 2);
            read = () => JSON.parse(input.value);
        } else if (Array.isArray(value) || value === null) {
            input = document.createElement('input');
            input.className = 'portal-input portal-config-editor';
            input.placeholder = value === null ? 'None' : '[]';
            input.value = value === null ? '' : JSON.stringify(value);
            read = () => value === null && input.value.trim() === '' ? null : JSON.parse(input.value);
        } else {
            input = document.createElement('input');
            input.className = 'portal-input';
            input.type = typeof value === 'number' ? 'number' : 'text';
            input.step = 'any';
            input.value = value;
            read = () => input.type === 'number' ? input.valueAsNumber : input.value;
        }
        input.disabled = source.readOnly;
        input.required = typeof value === 'number';
        input.autocomplete = 'off';
        input.addEventListener('input', () => input.setCustomValidity(''));
        controls.push({input, read, target, key});
        row.append(input);
        parent.append(row);
    }

    function build(parent, values) {
        for (const [key, value] of Object.entries(values)) {
            if (value && typeof value === 'object' && !Array.isArray(value)) {
                const group = document.createElement('fieldset');
                group.className = 'portal-setting-group';
                const title = document.createElement('legend');
                title.textContent = labelFor(key);
                group.append(title);
                build(group, value);
                parent.append(group);
            } else {
                field(parent, key, value, values);
            }
        }
    }

    let values;
    function showFields() {
        try {
            values = JSON.parse(source.value);
        } catch {
            return false;
        }
        if (!values || Array.isArray(values) || typeof values !== 'object') {
            return false;
        }
        controls = [];
        settings.replaceChildren();
        build(settings, values);
        raw.hidden = true;
        settings.hidden = false;
        toggle.hidden = false;
        toggle.textContent = 'Show JSON';
        return true;
    }

    function syncFields() {
        for (const {input, read, target, key} of controls) {
            if (!input.reportValidity()) {
                return false;
            }
            try {
                target[key] = read();
            } catch {
                input.setCustomValidity('Enter a valid JSON value.');
                input.reportValidity();
                return false;
            }
        }
        source.value = JSON.stringify(values, null, 2);
        return true;
    }

    toggle.addEventListener('click', () => {
        if (!raw.hidden) {
            if (!showFields()) {
                source.setCustomValidity('Enter a JSON object to display its fields.');
                source.reportValidity();
            }
        } else if (syncFields()) {
            raw.hidden = false;
            settings.hidden = true;
            toggle.textContent = 'Show fields';
        }
    });
    source.addEventListener('input', () => source.setCustomValidity(''));
    editor.addEventListener('submit', (event) => {
        if (raw.hidden && !syncFields()) {
            event.preventDefault();
        }
    });
    showFields();
}
