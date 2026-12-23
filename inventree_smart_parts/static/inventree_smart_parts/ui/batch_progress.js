/** Follows a batch import, which runs on the server without this page. */

const INTERVAL = 1500;
const RETRY_INTERVAL = 4000;

/**
 * Ask for the status of a job until it is complete. Returns a function that stops it.
 *
 * InvenTree can be away for a while, for example during a restart. The import goes on
 * afterwards, so this only gives up when InvenTree says that asking is of no use.
 *
 * @param onProgress called with every status
 * @param onInterrupted called when there was no usable answer, before the next try
 * @param onError called with the reason for giving up
 */
export function followJob(url, { onProgress, onInterrupted, onError }) {
    let stopped = false;

    async function ask() {
        const answer = await getJson(url);
        if (stopped) return;
        if (answer.data && !answer.data.error) {
            onProgress(answer.data);
            if (answer.data.status !== 'completed') setTimeout(ask, INTERVAL);
        } else if (answer.status === 401) {
            onError('You are logged out. The import goes on. Log in and reload this page to see it.');
        } else if (answer.data && [403, 404].includes(answer.status)) {
            onError(
                answer.status === 404
                    ? 'This import was not found. InvenTree deletes imports after a few days.'
                    : answer.data.error
            );
        } else {
            onInterrupted();
            setTimeout(ask, RETRY_INTERVAL);
        }
    }

    ask();
    return () => { stopped = true; };
}

/** Return the last jobs of the user, or none if they cannot be loaded. */
export async function getJobs(url) {
    const { data } = await getJson(url);
    return data?.jobs || [];
}

/** Say in a few words how far a job is. */
export function describeJob(job) {
    if (job.status !== 'completed') {
        return `${job.waiting ? 'Waiting' : 'Running'}, ${job.processed_rows} of ${job.total_rows}`;
    }
    const counts = ['created', 'updated', 'skipped', 'failed'].filter((name) => job[name]);
    return counts.map((name) => `${job[name]} ${name}`).join(', ') || 'Completed';
}

/** Return the HTTP status and the data. There is no data if the answer is not JSON. */
async function getJson(url) {
    try {
        const response = await fetch(url);
        const isJson = (response.headers.get('content-type') || '').includes('json');
        return { status: response.status, data: isJson ? await response.json() : null };
    } catch {
        return { status: 0, data: null };
    }
}
