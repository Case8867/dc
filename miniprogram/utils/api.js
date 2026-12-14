const config = require('../config');
const meeting = require('./meeting');

function request(path, method = 'GET', data, anonymous = false) {
  const token = wx.getStorageSync('sessionToken');
  if (!anonymous && !token) return Promise.reject(new Error('请先登录后重试'));
  return new Promise((resolve, reject) => {
    wx.request({
      url: config.baseUrl + path, method, data, timeout: 45000,
      header: { ...(token && !anonymous ? { Authorization: 'Bearer ' + token } : {}), 'Content-Type': 'application/json' },
      success(res) {
        if (!anonymous && token !== wx.getStorageSync('sessionToken')) return reject(new Error('登录状态已变更，请重新加载'));
        if (res.statusCode >= 200 && res.statusCode < 300 && res.data && res.data.code === 0) resolve(res.data.data);
        else {
          const error = new Error((res.data && res.data.message) || '服务暂不可用');
          error.statusCode = res.statusCode;
          error.code = res.data && res.data.code;
          reject(error);
        }
      },
      fail() { reject(new Error('网络连接失败，请稍后重试')); },
    });
  });
}

function validateOrder(order) {
  if (!order.hospital || !order.department || !order.visitAt) return '请填写医院、科室和就诊时间';
  const min = Number(order.budgetMin), max = Number(order.budgetMax);
  if (!Number.isInteger(min) || !Number.isInteger(max) || min <= 0 || max < min) return '请填写正确的预算区间';
  if (!Array.isArray(order.serviceItems) || !order.serviceItems.length) return '请至少选择一项服务';
  if (order.meeting) return meeting.validate(order.meeting) || null;
  return null;
}

function createOrder(order) {
  const error = validateOrder(order);
  return error ? Promise.reject(new Error(error)) : request('/orders', 'POST', order);
}

module.exports = {
  request, validateOrder, createOrder,
  bootstrap: (code) => request('/auth/wechat', 'POST', { code }, true),
  sendAuthCode: (data) => request('/auth/sms-code', 'POST', data, true),
  loginAccount: (data) => request('/auth/login', 'POST', data, true),
  registerAccount: (data) => request('/auth/register', 'POST', data, true),
  resetAccountPassword: (data) => request('/auth/password/reset', 'POST', data, true),
  verifyPhoneNumber: (code) => request('/account/phone', 'POST', { code }),
  lookupBindingPhone: (phone) => request('/bindings/lookup-phone', 'POST', { phone }),
  listBindings: () => request('/bindings'),
  createBinding: (targetId) => request('/bindings', 'POST', { targetId }),
  createBindingInvite: () => request('/bindings/invites', 'POST'),
  redeemBindingInvite: (token) => request('/bindings/invites/redeem', 'POST', { token }),
  respondBinding: (id, action) => {
    if (!['accept', 'reject', 'revoke'].includes(action)) return Promise.reject(new Error('绑定操作无效'));
    return request('/bindings/' + encodeURIComponent(id) + '/' + action, 'POST');
  },
  listOrders: () => request('/orders'),
  listAvailableOrders: () => request('/orders/available'),
  getOrder: (id) => request('/orders/' + encodeURIComponent(id)),
  acceptOrder: (id) => request('/orders/' + encodeURIComponent(id) + '/accept', 'POST'),
  updateOrder: (id, data) => request('/orders/' + encodeURIComponent(id), 'PATCH', data),
  cancelOrder: (id, reason) => request('/orders/' + encodeURIComponent(id) + '/cancel', 'POST', { reason }),
  updateMeeting: (id, data) => request('/orders/' + encodeURIComponent(id) + '/meeting', 'PUT', data),
  confirmMeeting: (id, expectedRevision) => request('/orders/' + encodeURIComponent(id) + '/meeting/confirm', 'POST', { expectedRevision }),
  getOrderContact: (id) => request('/orders/' + encodeURIComponent(id) + '/contact'),
  listRecords: () => request('/records'),
  getRecord: (id) => request('/records/' + encodeURIComponent(id)),
  createRecord: (data) => request('/records', 'POST', data),
  listReminders: () => request('/reminders'),
  createReminder: (data) => request('/reminders', 'POST', data),
  listMessages: () => request('/messages'),
  submitReview: (orderId, data) => request('/orders/' + encodeURIComponent(orderId) + '/review', 'POST', data),
  addServiceEvent: (orderId, data) => request('/orders/' + encodeURIComponent(orderId) + '/events', 'POST', data),
  getGuideProfile: () => request('/guide/profile'),
  saveGuideProfile: (data) => request('/guide/profile', 'PATCH', data),
  getIncome: () => request('/guide/income'),
  getGuideReviews: () => request('/guide/reviews'),
  listPatients: () => request('/patients'),
  listHospitals: (data) => request('/directory/hospitals', 'GET', data),
  searchDirectory: (query) => request('/directory/search', 'GET', { q: query }),
  listDoctors: (hospitalId, department) => request('/directory/doctors', 'GET', { hospitalId, department }),
  listGuides: (data) => request('/directory/guides', 'GET', data),
  reverseLocation: (data) => request('/location/reverse', 'GET', data),
  listConversations: () => request('/conversations'),
  listChatMessages: (id) => request('/orders/' + encodeURIComponent(id) + '/chat'),
  sendChatMessage: (id, content, clientId) => request('/orders/' + encodeURIComponent(id) + '/chat', 'POST', { content, clientId }),
  agentReply: (messages) => request('/agent/reply', 'POST', { messages }),
  createAgentConversation: (title) => request('/agent/conversations', 'POST', { title }),
  listAgentMessages: (id) => request('/agent/conversations/' + encodeURIComponent(id) + '/messages'),
  replyAgentConversation: (id, content, departmentContext) => request(
    '/agent/conversations/' + encodeURIComponent(id) + '/reply',
    'POST',
    { content, ...(departmentContext ? { departmentContext } : {}) },
  ),
};
