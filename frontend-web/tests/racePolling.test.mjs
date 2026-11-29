import assert from 'node:assert/strict';
import test from 'node:test';
import { createNonOverlappingPoll } from '../src/racePolling.ts';

test('a leaderboard response slower than multiple polling intervals is still displayed', async () => {
  let finishResponse;
  const slowResponse = new Promise((resolve) => { finishResponse = resolve; });
  let requests = 0;
  const displayed = [];
  const poller = createNonOverlappingPoll(async (isActive) => {
    const request = ++requests;
    await slowResponse;
    if (isActive()) displayed.push(request);
  });

  const firstRequest = poller.run(); // initial fetch
  await poller.run(); // tick at three seconds, while the response is pending
  await poller.run(); // tick at six seconds, while the response is pending
  assert.equal(requests, 1);
  assert.deepEqual(displayed, []);

  finishResponse(); // response arrives after both polling ticks
  await firstRequest;
  assert.deepEqual(displayed, [1]);
  await poller.run(); // next tick may fetch again
  assert.equal(requests, 2);
  poller.stop();
});

test('a response from a previous pool cannot update the selected pool', async () => {
  let finishOldResponse;
  const oldResponse = new Promise((resolve) => { finishOldResponse = resolve; });
  const displayed = [];
  const oldPool = createNonOverlappingPoll(async (isActive) => {
    await oldResponse;
    if (isActive()) displayed.push('old pool');
  });
  const pendingOldRequest = oldPool.run();
  oldPool.stop();

  const newPool = createNonOverlappingPoll(async (isActive) => {
    if (isActive()) displayed.push('new pool');
  });
  await newPool.run();
  finishOldResponse();
  await pendingOldRequest;
  assert.deepEqual(displayed, ['new pool']);
  newPool.stop();
});
