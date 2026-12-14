const config = require('../config');
const api = require('./api');
const directory = require('./directory');
const meeting = require('./meeting');

const seed = {
  orders: [
    { id: 'demo-1', hospital: '东城人民医院', department: '心内科', visitAt: '2026-11-05 08:30', patientName: '王阿姨', budgetMin: 180, budgetMax: 260, serviceItems: ['陪同挂号', '候诊陪同'], notes: '步行较慢', status: 'accepted', guideId: 'guide-demo', guideName: '周师傅（示例）', meeting: { type: 'outpatient_lobby', detail: '一层服务台旁', revision: 1, confirmedBy: ['user'], updatedBy: 'user' }, events: [{ title: '陪诊师已接单', at: '2026-11-02 10:12', by: '周师傅' }] },
    { id: 'demo-2', hospital: '市第二医院', department: '内分泌科', visitAt: '2026-10-21 09:00', patientName: '王阿姨', budgetMin: 160, budgetMax: 220, serviceItems: ['复诊陪同'], notes: '', status: 'completed', guideId: 'guide-demo', guideName: '周师傅（示例）', events: [{ title: '服务已完成', at: '2026-10-21 12:00', by: '周师傅' }] },
  ],
  records: [{ id: 'record-1', title: '心电图检查报告', hospital: '东城人民医院', recordDate: '2026-10-21', patientName: '王阿姨', demo: true }],
  family: [{ id: 'family-1', name: '林女士', relation: '女儿', status: 'confirmed' }, { id: 'family-2', name: '王阿姨', relation: '母亲', status: 'confirmed' }],
  reminders: [{ id: 'reminder-1', title: '复诊前准备', remindAt: '2026-11-05 07:00', content: '带医保卡、检查报告和就诊卡', done: false }],
  messages: [{ id: 'message-1', title: '陪诊订单已确认', content: '周师傅将为您提供服务', target: '/pages/detail/index?id=demo-1' }],
};

function localData() {
  const saved = wx.getStorageSync('demoData');
  if (saved && saved.orders) return { ...saved, orders: saved.orders.map(o => o.guideName && !o.guideId && o.status !== 'pending' ? { ...o, guideId: 'guide-demo' } : o), chats: saved.chats || {} };
  const fresh = JSON.parse(JSON.stringify({ ...seed, chats: {} }));
  wx.setStorageSync('demoData', fresh);
  return fresh;
}

function save(data) { wx.setStorageSync('demoData', data); }
function list(key, remote) { return config.mode === 'api' ? remote() : Promise.resolve(localData()[key] || []); }
function now() { return new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 16).replace('T', ' '); }
function id() { return 'demo-' + Date.now() + '-' + Math.floor(Math.random() * 1000); }
function role() { return wx.getStorageSync('demoRole') === 'guide' ? 'guide' : 'user'; }
function requireDemoUserDataAccess() { if (config.mode === 'demo' && role() === 'guide') throw new Error('仅用户可操作个人资料'); }
function visible(order) { return role() !== 'guide' || order.guideId === 'guide-demo' || (!order.guideId && order.status === 'pending'); }
function participant(order) { return role() !== 'guide' || order.guideId === 'guide-demo'; }
function demoOrder(order) {
  if (!order) return order;
  if (!participant(order)) {
    const result = {};
    for (const key of ['id', 'hospitalId', 'hospital', 'city', 'department', 'visitAt', 'budgetMin', 'budgetMax', 'serviceItems', 'status']) result[key] = order[key];
    return { ...result, events: [] };
  }
  const active = ['accepted', 'serving'].includes(order.status);
  const canEditMeeting = active || role() !== 'guide' && order.status === 'pending';
  return { ...order, customerName: '下单客户（示例）', permissions: {
    canCall: active && !!order.guideId,
    canEditMeeting,
    canConfirmMeeting: active && !!order.meeting && !(order.meeting.confirmedBy || []).includes(role()),
  } };
}
function coordinatedOrder(orderId) {
  const data = localData(), order = data.orders.find(item => item.id === orderId);
  if (!order || !participant(order)) throw new Error('没有此订单的操作权限');
  return { data, order };
}

async function createOrder(order) {
  const error = api.validateOrder(order);
  if (error) throw new Error(error);
  if (config.mode === 'api') return api.createOrder(order);
  const data = localData();
  if (role() === 'guide') throw new Error('请使用用户端预约陪诊');
  const guide = order.guideId && directory.guides.find(g => g.id === order.guideId);
  if (order.guideId && !guide) throw new Error('所选陪诊师不存在');
  const created = { ...order, ...(order.meeting ? { meeting: { type: order.meeting.type, detail: order.meeting.detail.trim(), revision: 1, confirmedBy: ['user'], updatedBy: 'user' } } : {}), id: id(), status: 'pending', guideName: guide ? guide.name : '', events: [{ title: guide ? '已向陪诊师发出预约' : '已发布陪诊需求', at: now(), by: '用户' }] };
  data.orders.unshift(created); save(data); return demoOrder(created);
}

async function updateMeeting(orderId, body) {
  const error = meeting.validate(body);
  if (error) throw new Error(error);
  if (!Number.isInteger(body.expectedRevision) || body.expectedRevision < 0) throw new Error('请重新加载地点后重试');
  const payload = { type: body.type, detail: body.detail.trim(), expectedRevision: body.expectedRevision };
  if (config.mode === 'api') return api.updateMeeting(orderId, payload);
  const { data, order } = coordinatedOrder(orderId);
  if (!demoOrder(order).permissions.canEditMeeting) throw new Error('当前订单不可修改地点');
  const revision = order.meeting ? order.meeting.revision : 0;
  if (revision !== body.expectedRevision) throw new Error('见面地点已更新，请重新加载后确认');
  if (order.meeting && order.meeting.type === payload.type && order.meeting.detail === payload.detail) return demoOrder(order);
  order.meeting = { type: payload.type, detail: payload.detail, revision: revision + 1, confirmedBy: [role()], updatedBy: role() };
  order.events.push({ title: '见面地点已更新', at: now(), by: role() === 'guide' ? '陪诊师' : '下单客户' });
  save(data); return demoOrder(order);
}
async function confirmMeeting(orderId, expectedRevision) {
  if (!Number.isInteger(expectedRevision) || expectedRevision < 1) throw new Error('请先约定见面地点');
  if (config.mode === 'api') return api.confirmMeeting(orderId, expectedRevision);
  const { data, order } = coordinatedOrder(orderId);
  if (!['accepted', 'serving'].includes(order.status)) throw new Error('当前订单不可确认地点');
  if (!order.meeting || order.meeting.revision !== expectedRevision) throw new Error('见面地点已更新，请重新加载后确认');
  if (!order.meeting.confirmedBy.includes(role())) {
    order.meeting.confirmedBy.push(role());
    order.events.push({ title: '已确认见面地点', at: now(), by: role() === 'guide' ? '陪诊师' : '下单客户' });
    save(data);
  }
  return demoOrder(order);
}
async function getOrderContact(orderId) {
  if (config.mode === 'api') return api.getOrderContact(orderId);
  const { order } = coordinatedOrder(orderId);
  if (!demoOrder(order).permissions.canCall) throw new Error('接单后至服务结束前可电话联系');
  return { demo: true, role: role() === 'guide' ? 'user' : 'guide', name: role() === 'guide' ? '下单客户（示例）' : order.guideName };
}

async function acceptOrder(orderId) {
  if (config.mode === 'api') return api.acceptOrder(orderId);
  const data = localData(), order = data.orders.find(x => x.id === orderId);
  if (role() !== 'guide') throw new Error('仅陪诊师可接单');
  if (order && order.guideId && order.guideId !== 'guide-demo') throw new Error('此预约已指定其他陪诊师');
  if (!order || order.status !== 'pending') throw new Error('订单已被接单或不可接单');
  order.status = 'accepted'; order.guideName = '周师傅（示例）'; order.guideId = 'guide-demo';
  order.events.push({ title: '陪诊师已接单', at: now(), by: '周师傅' }); save(data); return order;
}

async function cancelOrder(orderId) {
  if (config.mode === 'api') return api.cancelOrder(orderId, '用户取消');
  const data = localData(), order = data.orders.find(x => x.id === orderId);
  if (role() === 'guide') throw new Error('请使用用户端取消预约');
  if (!order || !['pending', 'accepted'].includes(order.status)) throw new Error('当前订单不可取消');
  order.status = 'cancelled'; order.events.push({ title: '订单已取消', at: now(), by: '用户' }); save(data); return order;
}

async function addServiceEvent(orderId, title) {
  if (config.mode === 'api') return api.addServiceEvent(orderId, { title });
  const data = localData(), order = data.orders.find(x => x.id === orderId);
  if (role() !== 'guide' || (order && order.guideId !== 'guide-demo')) throw new Error('仅接单陪诊师可记录服务');
  if (!order || !['accepted', 'serving'].includes(order.status)) throw new Error('当前订单不能记录服务');
  const arrived = order.events.some(event => event.title === '到达医院');
  const started = order.events.some(event => event.title === '开始陪诊');
  if (!['到达医院', '开始陪诊', '添加服务节点', '完成交接'].includes(title)) throw new Error('不支持的服务节点');
  if (title === '到达医院' && arrived) throw new Error('已记录到达医院');
  if (title === '开始陪诊' && (!arrived || started)) throw new Error('请先记录到达医院');
  if (['添加服务节点', '完成交接'].includes(title) && !started) throw new Error('请先记录开始陪诊');
  order.status = title === '完成交接' ? 'completed' : 'serving';
  order.events.push({ title, at: now(), by: '周师傅' }); save(data); return order;
}

async function createReminder(reminder) {
  if (config.mode === 'api') return api.createReminder(reminder);
  requireDemoUserDataAccess();
  const data = localData(), created = { ...reminder, id: id(), done: false };
  data.reminders.unshift(created); save(data); return created;
}

async function toggleReminder(reminderId) {
  if (config.mode === 'api') return api.request('/reminders/' + encodeURIComponent(reminderId) + '/complete', 'POST');
  requireDemoUserDataAccess();
  const data = localData(), reminder = data.reminders.find(x => x.id === reminderId);
  if (reminder) { reminder.done = !reminder.done; save(data); }
  return reminder;
}

async function addRecord(record) {
  if (config.mode === 'api') return api.createRecord(record);
  requireDemoUserDataAccess();
  const data = localData(), created = { ...record, id: id(), demo: true };
  data.records.unshift(created); save(data); return created;
}

async function review(orderId, body) {
  if (config.mode === 'api') return api.submitReview(orderId, body);
  requireDemoUserDataAccess();
  const data = localData(), order = data.orders.find(x => x.id === orderId);
  if (!order || order.status !== 'completed' || order.review) throw new Error('当前订单不能评价');
  order.review = body; save(data); return order;
}

function chatOrder(orderId) {
  const order = localData().orders.find(x => x.id === orderId);
  if (!order || !order.guideId || !visible(order)) throw new Error('订单不存在或尚未选择陪诊师');
  return order;
}
async function listChatMessages(orderId) {
  if (config.mode === 'api') return api.listChatMessages(orderId);
  chatOrder(orderId);
  return (localData().chats[orderId] || []).map(m => ({ ...m, mine: m.senderRole === role() }));
}
async function sendChatMessage(orderId, content, clientId) {
  if (typeof content !== 'string' || !content.trim() || content.trim().length > 1000) throw new Error('请输入 1–1000 字聊天内容');
  if (config.mode === 'api') return api.sendChatMessage(orderId, content.trim(), clientId);
  const order = chatOrder(orderId);
  if (['cancelled', 'completed'].includes(order.status)) throw new Error('订单已结束，仅可查看聊天记录');
  const data = localData(), messages = data.chats[orderId] || [];
  let message = messages.find(m => m.clientId === clientId && m.senderRole === role());
  if (!message) { message = { id: id(), content: content.trim(), clientId, senderRole: role(), senderName: role() === 'guide' ? '周师傅（示例）' : '用户（示例）', at: now() }; messages.push(message); }
  data.chats[orderId] = messages; save(data); return { ...message, mine: true };
}
async function agentReply(messages) {
  if (config.mode === 'api') return api.agentReply(messages);
  return { reply: '您可以先选择所在城市，再选择医院、科室和医生；需要陪诊时，可在「找陪诊师」中发起预约。就诊时请携带身份证、医保卡和既往检查资料。', demo: true };
}
async function createAgentConversation(title) {
  if (config.mode === 'api') return api.createAgentConversation(title);
  return { id: 'demo-agent-' + id(), title: String(title || '科室咨询').slice(0, 80) };
}
async function listAgentMessages(conversationId) {
  if (config.mode === 'api') return api.listAgentMessages(conversationId);
  return [];
}
async function replyAgentConversation(conversationId, content, departmentContext) {
  if (typeof content !== 'string' || !content.trim() || content.trim().length > 1000) throw new Error('请输入 1–1000 字咨询内容');
  if (!conversationId) throw new Error('AI 会话尚未建立，请重试');
  if (config.mode === 'api') return api.replyAgentConversation(conversationId, content.trim(), departmentContext);
  const nowText = now();
  return {
    conversation: { id: conversationId, title: '科室咨询' },
    userMessage: { id: id(), role: 'user', content: content.trim(), sources: [], knowledgeStatus: 'not_enabled', createdAt: nowText },
    assistantMessage: { id: id(), role: 'assistant', content: '当前为演示模式，尚未连接真实 AI 模型。请参考上方医院科室目录自行选择；不确定时可咨询医院分诊台。', sources: [], knowledgeStatus: 'not_enabled', createdAt: nowText },
    demo: true,
  };
}

module.exports = {
  get mode() { return config.mode; }, listOrders: () => config.mode === 'api' ? api.listOrders() : Promise.resolve(localData().orders.filter(visible).map(demoOrder)),
  verifyPhoneNumber: (code) => config.mode === 'api' ? api.verifyPhoneNumber(code) : Promise.reject(new Error('账号服务暂不可用')),
  lookupBindingPhone: (phone) => config.mode === 'api' ? api.lookupBindingPhone(phone) : Promise.reject(new Error('账号服务暂不可用')),
  listBindings: () => config.mode === 'api' ? api.listBindings() : Promise.resolve({ incoming: [], outgoing: [] }),
  createBinding: (targetId) => config.mode === 'api' ? api.createBinding(targetId) : Promise.reject(new Error('账号服务暂不可用')),
  createBindingInvite: () => config.mode === 'api' ? api.createBindingInvite() : Promise.reject(new Error('账号服务暂不可用')),
  redeemBindingInvite: (token) => config.mode === 'api' ? api.redeemBindingInvite(token) : Promise.reject(new Error('账号服务暂不可用')),
  respondBinding: (id, action) => config.mode === 'api' ? api.respondBinding(id, action) : Promise.reject(new Error('账号服务暂不可用')),
  listAvailableOrders: () => config.mode === 'api' ? api.listAvailableOrders() : Promise.resolve(localData().orders.filter(x => x.status === 'pending' && visible(x)).map(demoOrder)),
  getOrder: async (orderId) => config.mode === 'api' ? api.getOrder(orderId) : demoOrder(localData().orders.find(x => x.id === orderId && visible(x))),
  listRecords: () => config.mode === 'demo' && role() === 'guide' ? Promise.resolve([]) : list('records', api.listRecords),
  getRecord: (recordId) => config.mode === 'demo' && role() === 'guide' ? Promise.resolve(undefined) : config.mode === 'api' ? api.getRecord(recordId) : Promise.resolve(localData().records.find(x => x.id === recordId)),
  listReminders: () => config.mode === 'demo' && role() === 'guide' ? Promise.resolve([]) : list('reminders', api.listReminders),
  listMessages: () => list('messages', api.listMessages),
  getGuideProfile: () => config.mode === 'api' ? api.getGuideProfile() : Promise.resolve({ name: '周师傅', area: '东城区、朝阳区', experience: '3 年陪诊服务经验', reviewStatus: 'approved' }),
  getIncome: () => config.mode === 'api' ? api.getIncome() : Promise.resolve({ total: 2480, pending: 420, settled: 2060, items: [] }),
  getGuideReviews: () => config.mode === 'api' ? api.getGuideReviews() : Promise.resolve({ rating: 4.9, count: 126, items: [] }),
  listPatients: () => config.mode === 'api' ? api.listPatients() : Promise.resolve([{ id: 'self', name: '本人' }]),
  listHospitals: (location) => config.mode === 'api' ? api.listHospitals(location) : Promise.resolve(directory.hospitals.filter(h => directory.sameCity(h.city, location.city))),
  searchDirectory: (query) => {
    const q = String(query || '').trim().toLocaleLowerCase();
    if (!q) return Promise.resolve([]);
    if (config.mode === 'api') return api.searchDirectory(q);
    const matchingHospitals = directory.hospitals.filter(h => h.name.toLocaleLowerCase().includes(q) || h.city.toLocaleLowerCase().includes(q));
    const matchingCities = directory.cities.filter(c => c.city.toLocaleLowerCase().includes(q) || matchingHospitals.some(h => h.city === c.city)).map(c => ({ id: 'city:' + c.city, type: 'city', city: c.city, label: c.city, address: '按城市查看医院和陪诊师' }));
    const hospitalResults = matchingHospitals.map(h => ({ ...h, type: 'hospital', label: h.name }));
    return Promise.resolve([...matchingCities, ...hospitalResults].slice(0, 20));
  },
  listDoctors: (hospitalId, department) => config.mode === 'api' ? api.listDoctors(hospitalId, department) : Promise.resolve(directory.doctors.filter(d => d.hospitalId === hospitalId && (!department || d.department === department))),
  listGuides: (location) => config.mode === 'api' ? api.listGuides(location) : Promise.resolve(directory.guides.filter(g => directory.sameCity(g.city, location.city) && (!location.hospitalId || g.hospitalIds.includes(location.hospitalId)))),
  listConversations: async () => config.mode === 'api' ? api.listConversations() : localData().orders.filter(o => o.guideId && visible(o)).map(o => ({ id: o.id, title: role() === 'guide' ? o.patientName : o.guideName, subtitle: o.hospital, status: o.status })),
  listChatMessages, sendChatMessage, agentReply,
  createAgentConversation, listAgentMessages, replyAgentConversation,
  createOrder, acceptOrder, cancelOrder, addServiceEvent, createReminder, toggleReminder, addRecord, review,
  updateMeeting, confirmMeeting, getOrderContact,
};
