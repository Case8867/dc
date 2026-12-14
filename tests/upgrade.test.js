const test = require('node:test');
const assert = require('node:assert/strict');
const config = require('../miniprogram/config');
test.describe('upgrade', () => {
const storage = new Map();
function installWx() { global.wx = { getStorageSync: key => storage.get(key), setStorageSync: (key, value) => storage.set(key, structuredClone(value)) }; global.getApp = () => ({ globalData: { role: storage.get('demoRole') || 'elder' } }); }
let previousMode;
test.beforeEach(() => { previousMode = config.mode; config.mode = 'demo'; storage.clear(); installWx(); });
test.afterEach(() => { config.mode = previousMode; });
const store = require('../miniprogram/utils/store');

test('city directory keeps hospitals and doctors in their own city and hospital', async () => {
  assert.equal(typeof store.listHospitals, 'function');
  const hospitals = await store.listHospitals({ city: '北京市' });
  assert.ok(hospitals.length > 1);
  assert.ok(hospitals.every(x => x.city === '北京市'));
  assert.deepEqual(await store.listHospitals({ city: '不存在的城市' }), []);
  const doctors = await store.listDoctors(hospitals[0].id);
  assert.ok(doctors.length);
  assert.ok(doctors.every(x => x.hospitalId === hospitals[0].id));
});

test('a directed appointment can only be accepted by its selected companion', async () => {
  assert.equal(typeof store.listGuides, 'function');
  const [guide] = await store.listGuides({ city: '北京市' });
  const order = await store.createOrder({ patientName: '本人', hospital: '示例医院', department: '内科', visitAt: '2026-12-01 09:00', serviceItems: ['陪同挂号'], budgetMin: 100, budgetMax: 200, guideId: guide.id });
  storage.set('demoRole', 'guide');
  if (guide.id !== 'guide-demo') await assert.rejects(store.acceptOrder(order.id), /预约/);
  storage.set('demoRole', 'elder');
  await assert.rejects(store.acceptOrder(order.id), /陪诊师/);
});

test('order chat survives role switch and rejects blank messages', async () => {
  assert.equal(typeof store.sendChatMessage, 'function');
  storage.set('demoRole', 'elder');
  const order = await store.createOrder({ patientName: '本人', hospital: '示例医院', department: '内科', visitAt: '2026-12-01 09:00', serviceItems: ['陪同挂号'], budgetMin: 100, budgetMax: 200, guideId: 'guide-demo' });
  await store.sendChatMessage(order.id, '请在门诊大厅等我', 'client-1');
  await store.sendChatMessage(order.id, '请在门诊大厅等我', 'client-1');
  storage.set('demoRole', 'guide');
  await store.sendChatMessage(order.id, '好的，我会提前到达', 'client-2');
  const messages = await store.listChatMessages(order.id);
  assert.equal(messages.length, 2);
  assert.equal(messages[0].mine, false);
  assert.equal(messages[1].mine, true);
  await assert.rejects(store.sendChatMessage(order.id, '   ', 'client-3'), /内容/);
  await assert.rejects(store.listChatMessages('missing'), /订单/);
  storage.set('demoRole', 'elder');
});

test('manual city choice clears old coordinates and denied GPS keeps the chosen city', async () => {
  const location = require('../miniprogram/utils/location');
  location.save({ city: '北京市', latitude: 39.9, longitude: 116.4, source: 'gps' });
  const chosen = location.chooseRegion(['广东省', '广州市', '越秀区']);
  assert.equal(chosen.city, '广州市'); assert.equal(chosen.latitude, undefined);
  global.wx.getLocation = options => options.fail({ errMsg: 'getLocation:fail auth deny' });
  await assert.rejects(location.locate(), /定位未授权/);
  assert.equal(location.get().city, '广州市');
});

test('changing hospitals or departments clears the previously selected doctor', async () => {
  let definition; global.Page = page => { definition = page; };
  delete require.cache[require.resolve('../miniprogram/pages/form/index')];
  require('../miniprogram/pages/form/index');
  const page = { ...definition, data: structuredClone(definition.data), setData(values) { for (const [key, value] of Object.entries(values)) { const path = key.split('.'); let target = this.data; for (const part of path.slice(0, -1)) target = target[part]; target[path.at(-1)] = value; } } };
  const hospitals = await store.listHospitals({ city: '北京市' });
  await page.hospital({ detail: { item: hospitals[0] } });
  page.department({ detail: { item: { id: '心内科' } } });
  const doctor = page.data.doctors[1]; page.doctor({ detail: { item: doctor } });
  assert.equal(page.data.order.doctorId, doctor.id);
  page.department({ detail: { item: { id: '骨科' } } });
  assert.equal(page.data.order.doctorId, '');
  assert.ok(page.data.doctors.slice(1).every(d => d.department === '骨科'));
  await page.hospital({ detail: { item: hospitals[1] } });
  assert.equal(page.data.order.department, ''); assert.equal(page.data.order.doctorId, ''); assert.deepEqual(page.data.doctors, []);
  delete global.Page;
});

test('old city responses cannot overwrite the current city directory', async () => {
  let definition; global.Page = value => { definition = value; };
  delete require.cache[require.resolve('../miniprogram/pages/directory/index')]; require('../miniprogram/pages/directory/index');
  const page = { ...definition, data: structuredClone(definition.data), setData(values) { Object.assign(this.data, values); } };
  const location = require('../miniprogram/utils/location');
  const original = store.listHospitals; let oldResolve;
  store.listHospitals = area => area.city === '北京市' ? new Promise(resolve => { oldResolve = resolve; }) : Promise.resolve([{ id: 'sh', name: '上海医院', city: '上海市' }]);
  try {
    location.save({ city: '北京市', label: '北京' }); const first = page.refresh();
    location.save({ city: '上海市', label: '上海' }); await page.refresh();
    oldResolve([{ id: 'bj', name: '北京医院', city: '北京市' }]); await first;
    assert.equal(page.data.cityLabel, '上海'); assert.equal(page.data.hospitals[0].id, 'sh');
  } finally { store.listHospitals = original; delete global.Page; }
});

test('manual search returns matching city and hospital choices', async () => {
  assert.equal(typeof store.searchDirectory, 'function');
  const results = await store.searchDirectory('人民医院');
  assert.ok(results.some(x => x.type === 'city' && x.city === '北京市'));
  assert.ok(results.some(x => x.type === 'hospital' && x.name === '北京大学人民医院' && x.city === '北京市'));
  assert.deepEqual(await store.searchDirectory('完全不存在的地点'), []);
});

test('opening the location page immediately attempts device location', async () => {
  let definition; global.Page = page => { definition = page; };
  delete require.cache[require.resolve('../miniprogram/pages/location/index')]; require('../miniprogram/pages/location/index');
  let attempts = 0;
  global.wx.getLocation = options => { attempts++; options.success({ latitude: 39.9042, longitude: 116.4074 }); };
  const page = { ...definition, data: structuredClone(definition.data), setData(values) { Object.assign(this.data, values); } };
  await page.onLoad();
  assert.equal(attempts, 1);
  assert.equal(page.data.current.city, '北京市');
  assert.equal(page.data.busy, false);
  delete global.Page;
});

test('a slower earlier search cannot replace the latest search results', async () => {
  let definition; global.Page = page => { definition = page; };
  delete require.cache[require.resolve('../miniprogram/pages/location/index')]; require('../miniprogram/pages/location/index');
  const page = { ...definition, data: structuredClone(definition.data), setData(values) { Object.assign(this.data, values); } };
  const original = store.searchDirectory, pending = new Map();
  store.searchDirectory = query => new Promise(resolve => pending.set(query, resolve));
  try {
    const first = page.search({ detail: { value: '北京' } });
    const second = page.search({ detail: { value: '上海' } });
    pending.get('上海')([{ id: 'city:上海市', type: 'city', city: '上海市', label: '上海市' }]); await second;
    pending.get('北京')([{ id: 'city:北京市', type: 'city', city: '北京市', label: '北京市' }]); await first;
    assert.equal(page.data.results[0].city, '上海市');
  } finally { store.searchDirectory = original; delete global.Page; }
});

test('manual region choice saves the city and returns to the previous page', () => {
  let definition; global.Page = page => { definition = page; };
  delete require.cache[require.resolve('../miniprogram/pages/location/index')]; require('../miniprogram/pages/location/index');
  const page = { ...definition, data: structuredClone(definition.data), setData(values) { Object.assign(this.data, values); } };
  let returned = false; global.wx.navigateBack = () => { returned = true; };
  page.region({ detail: { value: ['浙江省', '杭州市', '西湖区'] } });
  assert.equal(storage.get('serviceLocation').city, '杭州市'); assert.equal(returned, true);
  delete global.Page;
});

});
