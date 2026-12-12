const progress = document.querySelector('[data-run-progress]');
let interrupted = false;

function retryRunStatus() {
    if (!interrupted) {
        document.dispatchEvent(new CustomEvent('portal:toast', {detail: {
            kind: 'warning',
            message: 'Run status is temporarily unavailable. Retrying.',
        }}));
    }
    interrupted = true;
    window.setTimeout(refreshRun, 5000);
}

async function refreshRun() {
    try {
        const response = await fetch(progress.dataset.runProgress, {cache: 'no-store'});
        if (response.status >= 500) {
            retryRunStatus();
            return;
        }
        if (!response.ok || response.redirected) {
            document.dispatchEvent(new CustomEvent('portal:toast', {detail: {
                kind: 'warning',
                message: 'Live run updates stopped. Refresh the page to check the status.',
            }}));
            return;
        }

        const run = await response.json();
        interrupted = false;
        if (run.status !== 'running') {
            let toast = {kind: 'error', message: 'Timetable generation failed. See the run details.'};
            if (run.status === 'succeeded') {
                toast = {kind: 'success', message: 'Timetable generation completed.'};
            } else if (run.cancel_requested) {
                toast = {kind: 'warning', message: 'The timetable run ended after cancellation was requested.'};
            }
            const saved = document.dispatchEvent(new CustomEvent('portal:toast-after-reload', {
                detail: toast,
                cancelable: true,
            }));
            if (saved) {
                window.location.reload();
            } else {
                window.setTimeout(() => window.location.reload(), 2500);
            }
            return;
        }

        const stage = run.stage.replaceAll('_', ' ');
        progress.querySelector('[data-stage]').textContent = stage.charAt(0).toUpperCase() + stage.slice(1);
        progress.querySelector('[data-elapsed]').textContent = Math.round(run.elapsed_seconds);
        window.setTimeout(refreshRun, 2000);
    } catch {
        retryRunStatus();
    }
}

if (progress) {
    window.setTimeout(refreshRun, 2000);
}
