const test = require('node:test');
const assert = require('node:assert/strict');
const config = require('../miniprogram/config');
const store = require('../miniprogram/utils/store');
function mount(file, kind = 'Page') {
  let definition; global[kind] = value => { definition = value; };
  const target = require.resolve('../miniprogram/' + file); delete require.cache[target]; require(target); delete global[kind];
  return { ...definition, ...definition.methods, data: structuredClone(definition.data || {}), properties: {},
    setData(values) { for (const [key, value] of Object.entries(values)) { const path = key.split('.'); let target = this.data; for (const part of path.slice(0, -1)) target = target[part]; target[path.at(-1)] = value; } } };
}
const tick = () => new Promise(resolve => setImmediate(resolve));
test.describe('coordination page behavior', () => {
  let storage, mode, reply, contact, createAgentConversation, replyAgentConversation, listAgentMessages, calls, toasts;
  test.beforeEach(() => {
    mode = config.mode; config.mode = 'demo'; reply = store.agentReply; contact = store.getOrderContact;
    createAgentConversation = store.createAgentConversation; replyAgentConversation = store.replyAgentConversation; listAgentMessages = store.listAgentMessages;
    storage = new Map([['sessionToken', 'session-a'], ['demoRole', 'user']]); calls = []; toasts = [];
    global.getApp = () => ({ globalData: { role: storage.get('demoRole') } });
    global.wx = { getStorageSync: key => storage.get(key), setStorageSync: (key, value) => storage.set(key, structuredClone(value)),
      showToast: options => toasts.push(options.title), showModal: options => options.success && options.success({ confirm: true }),
      makePhoneCall: options => { calls.push(options.phoneNumber); if (options.success) options.success({}); } };
  });
  test.afterEach(() => { config.mode = mode; store.agentReply = reply; store.getOrderContact = contact; store.createAgentConversation = createAgentConversation; store.replyAgentConversation = replyAgentConversation; store.listAgentMessages = listAgentMessages; });
  function form() {
    const page = mount('pages/form/index');
    page.setData({ departments: [{ id: '内科', label: '内科' }], 'order.hospitalId': 'h1', 'order.hospital': '示例医院', 'order.department': '内科' });
    return page;
  }
  test('booking AI creates a persistent conversation and never chooses the department itself', async () => {
    const page = form(); let title = ''; let sent;
    store.createAgentConversation = async value => { title = value; return { id: 'agent-1' }; };
    store.replyAgentConversation = async (conversationId, content, context) => {
      sent = { conversationId, content, context };
      return {
        userMessage: { id: 'u1', role: 'user', content },
        assistantMessage: { id: 'a1', role: 'assistant', content: '参考科室：内科。请以医院分诊为准。', sources: [], knowledgeStatus: 'empty' },
        demo: false,
      };
    };
    page.adviceInput({ detail: { value: '最近胸闷，持续两天' } });
    await page.sendDepartmentMessage();
    assert.match(title, /示例医院/);
    assert.deepEqual(sent, { conversationId: 'agent-1', content: '最近胸闷，持续两天', context: { hospitalId: 'h1', selectedDepartment: '内科' } });
    assert.equal(page.data.agentConversationId, 'agent-1');
    assert.equal(page.data.agentMessages.length, 2);
    assert.equal(page.data.agentMessages[1].content, '参考科室：内科。请以医院分诊为准。');
    assert.equal(page.data.order.department, '内科');
    assert.equal(page.data.adviceBusy, false);
  });
  test('follow-up questions reuse one conversation and retain reference metadata', async () => {
    const page = form(); const ids = []; let created = 0;
    store.createAgentConversation = async () => { created += 1; return { id: 'agent-followup' }; };
    store.replyAgentConversation = async (conversationId, content) => {
      ids.push(conversationId);
      const n = ids.length;
      return {
        userMessage: { id: 'u' + n, role: 'user', content },
        assistantMessage: { id: 'a' + n, role: 'assistant', content: '回复' + n, sources: n === 1 ? [{ documentId: 'doc-1', title: '就医科普', page: 2 }] : [], knowledgeStatus: 'used' },
        demo: false,
      };
    };
    page.adviceInput({ detail: { value: '我最近头晕' } }); await page.sendDepartmentMessage();
    page.adviceInput({ detail: { value: '还需要补充哪些情况？' } }); await page.sendDepartmentMessage();
    assert.equal(created, 1);
    assert.deepEqual(ids, ['agent-followup', 'agent-followup']);
    assert.equal(page.data.agentMessages.length, 4);
    assert.equal(page.data.agentMessages[1].sources[0].title, '就医科普');
  });
  test('failed booking AI reply keeps the draft and retries within the same conversation', async () => {
    const page = form(); let created = 0, attempts = 0;
    store.createAgentConversation = async () => { created += 1; return { id: 'agent-retry' }; };
    store.replyAgentConversation = async (conversationId, content) => {
      attempts += 1;
      if (attempts === 1) throw new Error('网络连接失败');
      return {
        userMessage: { id: 'u2', role: 'user', content },
        assistantMessage: { id: 'a2', role: 'assistant', content: '请咨询医院分诊台。', sources: [] },
        demo: false,
      };
    };
    page.adviceInput({ detail: { value: '咨询科室' } }); await page.sendDepartmentMessage();
    assert.equal(page.data.adviceDraft, '咨询科室');
    assert.match(page.data.adviceError, /网络/);
    await page.sendDepartmentMessage();
    assert.equal(created, 1);
    assert.equal(page.data.agentMessages.length, 2);
    assert.equal(page.data.adviceDraft, '');
  });
  test('old hospital responses cannot enter the new hospital conversation', async () => {
    const page = form(); let finish;
    store.createAgentConversation = async () => ({ id: 'agent-old-hospital' });
    store.replyAgentConversation = () => new Promise(resolve => { finish = resolve; });
    page.adviceInput({ detail: { value: '咨询当前医院科室' } });
    const pending = page.sendDepartmentMessage();
    await new Promise(resolve => setImmediate(resolve));
    await page.hospital({ detail: { item: { id: 'h2', name: '另一所医院', departments: ['骨科'] } } });
    finish({
      userMessage: { id: 'u-old', role: 'user', content: '咨询当前医院科室' },
      assistantMessage: { id: 'a-old', role: 'assistant', content: '旧医院回复', sources: [] },
      demo: false,
    });
    await pending;
    assert.equal(page.data.agentConversationId, '');
    assert.deepEqual(page.data.agentMessages, []);
    assert.equal(page.data.order.hospitalId, 'h2');
  });
  test('returning to booking form restores server-saved AI messages', async () => {
    config.mode = 'api'; const page = form(); let loaded = '';
    page.agentSession = 'session-a'; page.hidden = true; page.restoreAgentHistory = true;
    page.setData({ agentConversationId: 'agent-saved' });
    store.listAgentMessages = async id => {
      loaded = id;
      return [{ id: 'saved-a', role: 'assistant', content: '已保存的回复', sources: [], knowledgeStatus: 'empty' }];
    };
    page.onShow(); await tick();
    assert.equal(loaded, 'agent-saved');
    assert.equal(page.data.agentMessages[0].content, '已保存的回复');
    assert.equal(page.data.adviceRestoring, false);
  });
  test('hospital changes clear the selected meeting and the next step requires a meeting', async () => {
    const page = form(); const original = { type: 'custom', detail: '原医院二楼' };
    page.setData({ 'order.meeting': original }); await page.hospital({ detail: { item: { id: 'h2', name: '新医院', departments: ['内科'] } } });
    assert.equal(page.data.order.meeting.type, ''); assert.equal(page.data.order.meeting.detail, '');
    page.setData({ step: 2, 'order.department': '内科', 'order.visitAt': '2026-12-01 09:00' }); page.next();
    assert.equal(page.data.step, 2); assert.match(toasts.at(-1), /地点/);
  });
  test('native calls are made only for API contact results and never persist the number', async () => {
    assert.equal(typeof store.getOrderContact, 'function'); config.mode = 'api';
    const button = mount('components/order-contact/index', 'Component'); button.properties = { orderId: 'o1', enabled: true }; button.data.enabled = true;
    store.getOrderContact = async () => ({ role: 'guide', name: '陪诊师', maskedPhone: '138****0000', phoneNumber: '13800000000' });
    await button.call(); assert.deepEqual(calls, ['13800000000']); assert.equal(JSON.stringify([...storage.values()]).includes('13800000000'), false);
    config.mode = 'demo'; store.getOrderContact = async () => ({ role: 'guide', demo: true, name: '示例陪诊师' });
    await button.call(); assert.equal(calls.length, 1); assert.equal(button.data.busy, false);
  });
  test('late contact results after leaving or switching account cannot start a call', async () => {
    assert.equal(typeof store.getOrderContact, 'function'); config.mode = 'api'; let finish;
    store.getOrderContact = () => new Promise(resolve => { finish = resolve; });
    const button = mount('components/order-contact/index', 'Component'); button.properties = { orderId: 'o1', enabled: true }; button.data.enabled = true;
    const pending = button.call(); button.pageLifetimes.hide.call(button);
    finish({ phoneNumber: '13800000000' }); await pending; assert.equal(calls.length, 0);
    const second = button.call(); storage.set('sessionToken', 'session-b'); finish({ phoneNumber: '13800000000' }); await second;
    assert.equal(calls.length, 0); assert.equal(button.data.busy, false);
  });
  test('a public order without server capabilities exposes no new private actions', async () => {
    const original = store.getOrder;
    store.getOrder = async () => ({ id: 'public', status: 'pending', hospital: '示例医院', events: [], serviceItems: [] });
    try {
      storage.set('demoRole', 'guide'); const page = mount('pages/detail/index'); page.onLoad({ id: 'public' }); page.onShow(); await tick();
      assert.equal(page.data.order.canCall, false); assert.equal(page.data.order.canEditMeeting, false); assert.equal(page.data.order.canConfirmMeeting, false);
    } finally { store.getOrder = original; }
  });
  test('a chosen meeting reaches the created order through the booking submit action', async () => {
    const page = form();
    page.meeting({ detail: { value: { type: 'custom', detail: '门诊楼服务台旁' } } });
    page.setData({ budgetId: '100', 'order.visitAt': '2026-12-01 09:00', 'order.budgetMin': 100, 'order.budgetMax': 200, 'order.patientName': '本人' });
    let redirected = ''; global.wx.redirectTo = options => { redirected = options.url; };
    await page.submit();
    const created = (await store.listOrders())[0];
    assert.equal(created.meeting.detail, '门诊楼服务台旁'); assert.equal(created.meeting.revision, 1);
    assert.match(redirected, /\/pages\/detail\/index\?id=/); assert.equal(page.data.busy, false);
  });
  test('detail saves the selected location and the other participant confirms that version', async () => {
    const created = await store.createOrder({ hospital: '示例医院', department: '内科', visitAt: '2026-12-01 09:00', budgetMin: 100, budgetMax: 200, serviceItems: ['陪同挂号'], meeting: { type: 'main_entrance', detail: '' } });
    storage.set('demoRole', 'guide'); await store.acceptOrder(created.id); storage.set('demoRole', 'user');
    const page = mount('pages/detail/index'); page.onLoad({ id: created.id }); page.onShow(); await tick();
    page.editMeeting(); page.meeting({ detail: { value: { type: 'custom', detail: '门诊楼服务台旁' } } }); await page.saveMeeting(); await tick();
    assert.equal(page.data.meetingEditing, false); assert.equal(page.data.order.meeting.revision, 2); assert.match(page.data.order.meetingText, /服务台/);
    storage.set('demoRole', 'guide'); page.onShow(); await tick(); assert.equal(page.data.order.canConfirmMeeting, true);
    await page.confirmMeeting(); await tick();
    assert.equal(page.data.order.meetingAgreed, true); assert.equal(page.data.order.canConfirmMeeting, false);
    page.editMeeting(); await page.saveMeeting(); await tick();
    assert.equal(page.data.order.meeting.revision, 2); assert.equal(page.data.order.meetingAgreed, true);
  });
  test('contact errors or malformed numbers never open the dialer', async () => {
    config.mode = 'api';
    const button = mount('components/order-contact/index', 'Component'); button.properties = { orderId: 'o1', enabled: true };
    store.getOrderContact = async () => { throw new Error('订单已结束'); }; await button.call();
    assert.equal(calls.length, 0); assert.match(toasts.at(-1), /订单已结束/);
    store.getOrderContact = async () => ({ phoneNumber: '138****0000' }); await button.call();
    assert.equal(calls.length, 0); assert.match(toasts.at(-1), /可用联系电话/); assert.equal(button.data.busy, false);
    button.properties.enabled = false; await button.call(); assert.equal(calls.length, 0);
  });
});
