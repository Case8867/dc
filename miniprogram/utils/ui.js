const store = require('./store');
function role() { return getApp().globalData.role; }
function open(url) {
  const path = url.split('?')[0];
  if (['/pages/home/index', '/pages/orders/index', '/pages/me/index'].includes(path)) wx.switchTab({ url: path });
  else wx.navigateTo({ url });
}
function notify(error) { wx.showToast({ title: error.message || '操作失败', icon: 'none' }); }
function load(page, key, fn) {
  const session = () => require('../config').mode === 'demo' ? role() : wx.getStorageSync('sessionToken');
  const token = session(), generation = (page.loadGeneration || 0) + 1;
  page.loadGeneration = generation;
  const current = () => page.loadGeneration === generation && token === session();
  page.setData({ loading: true, error: '' });
  fn().then(data => { if (current()) page.setData({ [key]: data, loading: false }); }).catch(error => { if (current()) page.setData({ error: error.message, loading: false }); });
}
function syncTab(page, selected) {
  const bar = typeof page.getTabBar === 'function' && page.getTabBar();
  if (bar) bar.setData({ selected });
}
module.exports = { role, open, notify, load, syncTab, get demo() { return require('../config').mode === 'demo'; } };
