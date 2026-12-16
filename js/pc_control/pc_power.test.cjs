const assert = require('node:assert/strict')
const {EventEmitter} = require('node:events')
const fs = require('node:fs')
const test = require('node:test')
const vm = require('node:vm')
const PcPower = require('./pc_power.js')
const PcSocketObservation = require('../../zigbee2mqtt/pc_socket_observation.js')

function controller() {
  let time = 1_000_000
  const commands = []
  const reads = []
  const pc = new PcPower({
    sendState: (state) => commands.push(state),
    readRelay: () => reads.push(time),
    logger: {info() {}},
    now: () => time,
  })
  return {
    pc, commands, reads,
    at(seconds) { time = 1_000_000 + seconds * 1000 },
    state(state) { pc.observe({state, observedAt: time}, false) },
    power(watts, options = {}) {
      pc.observe({watts, observedAt: time + (options.delta ?? 0)}, options.retained ?? false)
    },
  }
}

test('OFF history and cached startup watts cannot cut power after a press', () => {
  const h = controller()
  h.state('OFF')
  for (let second = 1; second <= 60; second++) {
    h.at(second)
    h.power(0)
  }
  h.pc.requestOn('button')
  h.state('ON')
  for (let second = 61; second < 180; second++) {
    h.at(second)
    h.power(0)
  }
  h.at(180)
  h.state('ON')
  h.power(142)
  assert.deepEqual(h.commands, ['ON'])
  assert.ok(h.reads.length > 0)
})

test('external ON gets grace and a complete interval of fresh idle readings', () => {
  const h = controller()
  h.state('ON')
  for (let second = 60; second < 540; second += 60) {
    h.at(second)
    h.state('ON')
    h.power(0)
  }
  assert.deepEqual(h.commands, [])
  h.at(540)
  h.state('ON')
  h.power(0)
  assert.deepEqual(h.commands, ['OFF'])
  for (let second = 600; second <= 960; second += 60) {
    h.at(second)
    h.state('ON')
    h.power(0)
  }
  assert.deepEqual(h.commands, ['OFF'])
  h.at(1020)
  h.state('ON')
  h.power(0)
  assert.deepEqual(h.commands, ['OFF', 'OFF'])
})

test('high power, reconnect, telemetry gaps and a fresh ON request clear idle evidence', () => {
  const h = controller()
  h.state('ON')
  for (let second = 120; second <= 480; second += 60) {
    h.at(second)
    h.state('ON')
    h.power(0)
  }
  h.at(540)
  h.state('ON')
  h.power(110)
  h.at(600)
  h.state('ON')
  h.power(0)
  h.at(1020)
  h.state('ON')
  h.power(0)
  h.pc.reset()
  h.power(0, {retained: true})
  h.state('ON')
  for (let second = 1080; second <= 1500; second += 60) {
    h.at(second)
    h.state('ON')
    h.power(0)
  }
  h.pc.requestOn('button')
  h.state('ON')
  h.at(1560)
  h.power(0)
  assert.deepEqual(h.commands, ['ON'])
})

test('invalid, retained, delayed and duplicate readings cannot satisfy the idle timeout', () => {
  const h = controller()
  h.state('ON')
  for (let second = 120; second <= 600; second += 60) {
    h.at(second)
    h.state('ON')
    h.power(null)
    h.power(0, {retained: true})
    h.power(0, {delta: -11_000})
    h.power(0, {delta: 1})
  }
  assert.deepEqual(h.commands, [])
  h.power(0)
  for (let repeat = 0; repeat < 20; repeat++) h.power(0)
  assert.deepEqual(h.commands, [])
})

test('production message routes support both button formats and never toggle the PC off', () => {
  const commands = []
  const emitter = new EventEmitter()
  const source = fs.readFileSync(require.resolve('./pc.js'), 'utf8')
  const logger = {info() {}, verbose() {}, debug() {}}
  const mqtt = {Emitter: emitter, start() {}, publish(topic, body) {commands.push([topic, JSON.parse(body)])}}
  vm.runInNewContext(source, {
    __dirname,
    Date,
    require(name) {
      if (name === './logger.js') return {logger}
      if (name === './mqtt.js') return mqtt
      return require(name)
    },
  })
  const inject = (topic, body, retained = false) => emitter.emit('mqtt', {topic, msg: JSON.stringify(body), retained})
  inject('lzig/pc socket', {state: 'OFF', power: 0})
  inject('lzig/pc button', {action: 'single'}, true)
  inject('lzig/pc button', {action: 'double', click: 'single'})
  inject('lzig/pc button', {battery: 100})
  inject('lzig/pc button', {action: 'single', click: 'single'})
  inject('lzig/pc-observation', {state: 'ON', observedAt: Date.now()})
  inject('lzig/pc button', {click: 'single'})
  inject('lzig/sonos button', {action: 'single'})
  inject('lzig/sonos button', {click: 'single'})
  assert.deepEqual(commands.filter(([topic]) => topic === 'lzig/pc socket/set').map(([, body]) => body.state), ['ON', 'ON'])
  assert.deepEqual(commands.filter(([topic]) => topic.includes('sonos')).map(([, body]) => body.state), ['ON', 'ON', 'OFF', 'OFF'])
})

test('observer only emits the PC endpoint’s actual relay or measured active power', () => {
  const reports = []
  let listener
  const eventBus = {onDeviceMessage(owner, callback) {listener = callback}, removeListeners() {}}
  const mqtt = {publish(topic, payload, options) {
    reports.push([topic, JSON.parse(payload), options.clientOptions.retain])
    return Promise.resolve()
  }}
  const observer = new PcSocketObservation(null, mqtt, null, null, eventBus, null, {warning() {}})
  observer.start()
  const event = {
    device: {zh: {ieeeAddr: '0x540f57fffe1667a2'}},
    endpoint: {ID: 1, getClusterAttributeValue(cluster, key) {return key === 'acPowerDivisor' ? 10 : 1}},
    type: 'readResponse',
    cluster: 'haElectricalMeasurement',
    data: {activePower: 1100},
  }
  listener(event)
  listener({...event, data: {rmsVoltage: 230}})
  listener({...event, data: {activePower: -32768}})
  listener({...event, device: {zh: {ieeeAddr: '0x0000000000000000'}}})
  listener({...event, type: 'attributeReport', cluster: 'genOnOff', data: {onOff: 1}})
  assert.deepEqual(reports.map(([topic, body, retained]) => [topic, body.watts ?? body.state, retained]), [
    ['pc-observation', 110, false], ['pc-observation', 'ON', false],
  ])
})
