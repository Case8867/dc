const assert = require('node:assert/strict');
const test = require('node:test');
test.describe('api', () => {

test.beforeEach(() => { global.wx = {
  getStorageSync: () => '',
  request: ({ success }) => success({ statusCode: 200, data: { code: 0, data: { id: 'o1' } } }),
}; });

const api = require('../miniprogram/utils/api');

test('record grant methods are not exposed by the client API', () => {
  assert.equal('createGrant' in api, false);
  assert.equal('revokeGrant' in api, false);
});

test('rejects invalid order budgets before a request', async () => {
  await assert.rejects(api.createOrder({ hospital: '医院', department: '科室', visitAt: '2026-12-01 09:00', budgetMin: 300, budgetMax: 200 }), /预算/);
});

test('rejects requests when api mode has no session', async () => {
  await assert.rejects(api.request('/orders'), /登录/);
});

test('accepts a valid order payload', () => {
  assert.equal(api.validateOrder({ hospital: '医院', department: '科室', visitAt: '2026-12-01 09:00', budgetMin: 180, budgetMax: 260, serviceItems: ['陪同挂号'] }), null);
});

test('AI conversation requests use authenticated dedicated endpoints', async () => {
  const requests = [];
  global.wx = { getStorageSync: () => 'session-agent', request: options => {
    requests.push(options);
    options.success({ statusCode: 200, data: { code: 0, data: options.url.endsWith('/reply') ? { assistantMessage: { content: '回复' } } : { id: 'agent-1' } } });
  } };
  await api.createAgentConversation('科室咨询');
  await api.replyAgentConversation('agent-1', '最近头晕', { hospitalId: 'hospital-1' });
  assert.ok(requests[0].url.endsWith('/agent/conversations'));
  assert.equal(requests[0].method, 'POST');
  assert.ok(requests[1].url.endsWith('/agent/conversations/agent-1/reply'));
  assert.deepEqual(requests[1].data, { content: '最近头晕', departmentContext: { hospitalId: 'hospital-1' } });
  assert.equal(requests[1].header.Authorization, 'Bearer session-agent');
});

test('in-flight private responses from a previous login are rejected', async () => {
  let token = 'session-A', finish;
  global.wx = { getStorageSync: () => token, request: options => { finish = options.success; } };
  const pending = api.request('/orders'); token = 'session-B';
  finish({ statusCode: 200, data: { code: 0, data: [{ patientName: '用户甲' }] } });
  await assert.rejects(pending, /登录状态/);
});

test('directory search sends the search term through the authenticated search endpoint', async () => {
  let sent;
  global.wx = { getStorageSync: () => 'session-search', request: options => { sent = options; options.success({ statusCode: 200, data: { code: 0, data: [] } }); } };
  assert.deepEqual(await api.searchDirectory('上海人民医院'), []);
  assert.match(sent.url, /\/directory\/search$/);
  assert.deepEqual(sent.data, { q: '上海人民医院' });
  assert.equal(sent.header.Authorization, 'Bearer session-search');
});

});
