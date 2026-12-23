// The import runs on the server. The page must find back to it after an interruption.
const assert = require('node:assert');
const { afterEach, beforeEach, it, mock } = require('node:test');
const path = require('node:path');

const MODULE = path.join(__dirname, '../../inventree_smart_parts/static/inventree_smart_parts/ui/batch_progress.js');

beforeEach(() => mock.timers.enable({ apis: ['setTimeout'] }));
afterEach(() => mock.timers.reset());

const json = (status, data) => () => new Response(JSON.stringify(data), {
  status, headers: { 'Content-Type': 'application/json' },
});
const html = (status) => () => new Response('<html>', { status, headers: { 'Content-Type': 'text/html' } });
const offline = () => { throw new TypeError('Failed to fetch'); };

/** Follow a job that gets these answers, and return what the page was told. */
async function follow(...answers) {
  const { followJob } = await import(MODULE);
  const told = [];
  global.fetch = async () => answers.shift()();
  followJob('status/1/', {
    onProgress: (job) => told.push(job.status),
    onInterrupted: () => told.push('interrupted'),
    onError: (message) => told.push(message),
  });
  while (answers.length) {
    await new Promise(setImmediate);
    mock.timers.tick(10000);
  }
  await new Promise(setImmediate);
  mock.timers.tick(10000); // asking once more would fail without an answer
  await new Promise(setImmediate);
  return told;
}

it('follows a job until it is complete', async () => {
  assert.deepEqual(
    await follow(json(200, { status: 'pending' }), json(200, { status: 'running' }), json(200, { status: 'completed' })),
    ['pending', 'running', 'completed']
  );
});

it('waits as long as InvenTree restarts', async () => {
  const away = Array.from({ length: 20 }, (_, i) => [offline, html(502), html(404)][i % 3]);
  const told = await follow(...away, json(200, { status: 'completed' }));
  assert.equal(told.length, 21);
  assert.equal(told.at(-1), 'completed');
});

it('gives up when asking again is of no use', async () => {
  assert.match((await follow(json(404, { error: 'Job not found' })))[0], /not found/);
  assert.match((await follow(html(401)))[0], /logged out/);
  assert.deepEqual(await follow(json(403, { error: 'Permission denied' })), ['Permission denied']);
});

it('describes a job in the list', async () => {
  const { describeJob } = await import(MODULE);
  const job = { status: 'running', processed_rows: 3, total_rows: 8, created: 2, updated: 0, skipped: 0, failed: 1 };
  assert.equal(describeJob(job), 'Running, 3 of 8');
  assert.equal(describeJob({ ...job, waiting: true }), 'Waiting, 3 of 8');
  assert.equal(describeJob({ ...job, status: 'completed' }), '2 created, 1 failed');
});
