const idleWatts = 10
const startupGraceMs = 120_000
const idleTimeoutMs = 420_000
const relayReadIntervalMs = 60_000
const maxReadingGapMs = 90_000
const maxDeliveryDelayMs = 10_000
const cutoffCooldownMs = 60_000

class PcPower {
  constructor({sendState, readRelay, logger, now = Date.now}) {
    Object.assign(this, {sendState, readRelay, logger, now})
    this.reset()
  }

  reset() {
    this.phase = 'unknown'
    this.acceptAfter = this.now()
    this.lastObservationAt = null
    this.lastRelayAt = null
    this.lastRelayReadAt = null
    this.lastPowerAt = null
    this.idleSince = null
  }

  requestOn(source) {
    this.reset()
    this.logger.info(`pc> ${source}: requesting relay ON and clearing idle history`)
    this.sendState('ON')
    this.checkRelay(this.now())
  }

  checkRelay(now) {
    if (this.lastRelayAt !== null && now - this.lastRelayAt < relayReadIntervalMs) return
    if (this.lastRelayReadAt !== null && now - this.lastRelayReadAt < relayReadIntervalMs) return
    this.lastRelayReadAt = now
    this.readRelay()
  }

  observe(message, retained) {
    const now = this.now()
    const {observedAt, state, watts} = message
    if (retained || !Number.isSafeInteger(observedAt) || observedAt < this.acceptAfter
        || observedAt > now || now - observedAt > maxDeliveryDelayMs
        || (this.lastObservationAt !== null && observedAt < this.lastObservationAt)) return

    if (state === 'ON' || state === 'OFF') {
      this.lastObservationAt = observedAt
      this.lastRelayAt = observedAt
      if (state === 'OFF') {
        this.phase = 'off'
        this.idleSince = null
        this.lastPowerAt = null
      } else if (this.phase === 'unknown' || this.phase === 'off') {
        this.phase = 'starting'
        this.graceUntil = now + startupGraceMs
        this.logger.info('pc> relay ON confirmed, starting 120 s startup grace')
      }
      return
    }

    if (!Number.isFinite(watts) || watts < 0 || observedAt === this.lastPowerAt) return
    this.lastObservationAt = observedAt
    this.checkRelay(now)
    if (this.phase === 'unknown' || this.phase === 'off') return
    if (this.phase === 'starting' && observedAt < this.graceUntil) return
    if (this.phase === 'cutoff' && observedAt < this.retryAfter) return

    const previousPowerAt = this.lastPowerAt
    this.lastPowerAt = observedAt
    if (now - this.lastRelayAt > maxReadingGapMs || watts >= idleWatts) {
      this.phase = 'monitoring'
      this.idleSince = null
      return
    }

    if (this.phase !== 'idle' || observedAt - previousPowerAt > maxReadingGapMs) {
      this.phase = 'idle'
      this.idleSince = observedAt
      return
    }

    const idleMs = observedAt - this.idleSince
    if (idleMs < idleTimeoutMs) return
    this.phase = 'cutoff'
    this.retryAfter = now + cutoffCooldownMs
    this.idleSince = null
    this.logger.info(`pc> automatic OFF: relay ON, below ${idleWatts} W for ${idleMs / 1000} s, last reading ${watts} W (${now - observedAt} ms old)`)
    this.sendState('OFF')
  }
}

module.exports = PcPower
