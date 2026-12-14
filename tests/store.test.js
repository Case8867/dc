const assert = require('node:assert/strict');
const test = require('node:test');
const config = require('../miniprogram/config');
test.describe('store', () => {
let saved, role = 'elder', previousMode;
test.beforeEach(() => { previousMode = config.mode; config.mode = 'demo'; saved = undefined; role = 'elder'; global.wx = {
  getStorageSync: key => key === 'demoData' ? saved : key === 'demoRole' ? role : '',
  setStorageSync: (key, value) => { if (key === 'demoData') saved = value; },
}; });
test.afterEach(() => { config.mode = previousMode; });
const store = require('../miniprogram/utils/store');

test('a demo order is saved and can be accepted once', async () => {
  const order = await store.createOrder({ patientName: '测试用户', hospital: '测试医院', department: '内科', visitAt: '2026-12-01 09:00', serviceItems: ['候诊陪同'], budgetMin: 100, budgetMax: 200 });
  assert.equal((await store.getOrder(order.id)).status, 'pending');
  role = 'guide'; await store.acceptOrder(order.id);
  assert.equal((await store.getOrder(order.id)).status, 'accepted');
  await assert.rejects(store.acceptOrder(order.id), /不可接单/);
  role = 'elder';
});

test('completed demo orders cannot be cancelled', async () => {
  await assert.rejects(store.cancelOrder('demo-2'), /不可取消/);
});

test('demo service events follow arrival, start, then handoff', async () => {
  const order = await store.createOrder({ patientName: '测试用户', hospital: '测试医院', department: '内科', visitAt: '2026-12-02 09:00', serviceItems: ['候诊陪同'], budgetMin: 100, budgetMax: 200 });
  role = 'guide'; await store.acceptOrder(order.id);
  await assert.rejects(store.addServiceEvent(order.id, '完成交接'), /先记录/);
  await store.addServiceEvent(order.id, '到达医院');
  await store.addServiceEvent(order.id, '开始陪诊');
  await store.addServiceEvent(order.id, '完成交接');
  assert.equal((await store.getOrder(order.id)).status, 'completed');
  role = 'elder';
});

test('guide demo role cannot list or read user records and reminders', async () => {
  role = 'user';
  const records = await store.listRecords();
  const reminders = await store.listReminders();
  assert.ok(records.some(record => record.id === 'record-1'));
  assert.ok(reminders.some(reminder => reminder.id === 'reminder-1'));

  role = 'guide';
  assert.deepEqual(await store.listRecords(), []);
  assert.deepEqual(await store.listReminders(), []);
  assert.equal(await store.getRecord('record-1'), undefined);

  role = 'user';
  assert.equal((await store.getRecord('record-1')).id, 'record-1');
});

test('guide demo role cannot write or update user-only records, reminders, or reviews', async () => {
  role = 'guide';
  await assert.rejects(store.createReminder({ title: 'guide-only', content: 'private', remindAt: '2026-12-01 08:00' }), /仅用户/);
  await assert.rejects(store.toggleReminder('reminder-1'), /仅用户/);
  await assert.rejects(store.addRecord({ title: 'guide-only' }), /仅用户/);
  await assert.rejects(store.review('demo-2', { rating: 5, content: 'guide-only' }), /仅用户/);

  role = 'user';
  assert.deepEqual((await store.listReminders()).map(reminder => reminder.id), ['reminder-1']);
  assert.deepEqual((await store.listRecords()).map(record => record.id), ['record-1']);
  assert.equal((await store.getOrder('demo-2')).review, undefined);
});

});
