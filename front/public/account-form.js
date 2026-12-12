const accountType = document.querySelector('#account-type');
const accountFields = document.querySelectorAll('[data-account-types]');

function displayAccountFields() {
    for (const fieldset of accountFields) {
        const visible = fieldset.dataset.accountTypes.split(' ').includes(accountType.value);
        fieldset.hidden = !visible;
        for (const control of fieldset.querySelectorAll('input, select')) {
            control.disabled = !visible;
            control.required = visible;
        }
    }
}

accountType.addEventListener('change', displayAccountFields);
displayAccountFields();
