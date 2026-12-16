const fs = require('fs');
const {logger} = require('./logger.js')
const mqtt = require('./mqtt.js')
const PcPower = require('./pc_power.js')
const config = JSON.parse(fs.readFileSync(__dirname+'/config.json'))

const zigbeeBase = config.status.pc.split('/')[0]
const pcObservationTopic = `${zigbeeBase}/pc-observation`
const bridgeStateTopic = `${zigbeeBase}/bridge/state`
const ephemeral = {qos: 0, retain: false}
const pc = new PcPower({
  sendState: (state) => mqtt.publish(config.control.pc, JSON.stringify({state}), ephemeral),
  readRelay: () => mqtt.publish(`${config.status.pc}/get`, '{"state":""}', ephemeral),
  logger,
})

let retro_light_status = "nothing"
let retro_dimmer_status = {"alive":false,"list":[0,0,0,0,0,0,0,0]}

let auto_on_off = true
let sonos_off = true

function retro_light(topic,message){
  if(message.hasOwnProperty("click")){
    logger.verbose(`retro light> ${topic} : click = ${message.click}`)
    if(message.click == "single"){
      if(retro_light_status == "off"){
        logger.info(`retro light> switching on`)
        mqtt.publish(config.control.retro_light_relay,"on")
      }else{
        logger.info(`retro light> switching off`)
        mqtt.publish(config.control.retro_light_relay,"off")
      }
    }
  }else if(topic == config.status.retro_light_relay){
    logger.debug(`retro light> relay : ${message}`)
    retro_light_status = message
  }else if(topic == config.status.retro_light_dimmer){
    if(message.hasOwnProperty("alive")){
      logger.info(`retro light> dimmer : ${JSON.stringify(message)}`)
      if(message.alive == true){
        if(message.list[0] == 800){
          mqtt.publish(config.control.retro_light_dimmer,`{"all":3000}`)
        }
      }
      retro_dimmer_status = message
    }
  }
}

function sonos_button(topic,message){
  const action = message.action ?? message.click
  if(action !== undefined){
    logger.verbose(`sonos> ${topic} : action = ${action}`)
    if(action == "single"){
      if(sonos_off){
        logger.info(`sonos> switching on`)
        mqtt.publish(config.control.sonos_front,'{"state":"ON"}')
        mqtt.publish(config.control.sonos_rear,'{"state":"ON"}')
        sonos_off = false
      }else{
        logger.info(`sonos> switching off`)
        mqtt.publish(config.control.sonos_front,'{"state":"OFF"}')
        mqtt.publish(config.control.sonos_rear,'{"state":"OFF"}')
        sonos_off = true
      }
    }
  }
}

function pc_button(message, retained){
  if(!retained && (message.action ?? message.click) === "single"){
    pc.requestOn('single button press')
  }
}

function office_chair_vibration(topic,message){
  if(message.hasOwnProperty("action")){
    logger.verbose(`pc> ${topic} : action = ${message.action}`)
    if((message.action == "tilt") || (message.action == "vibration")){
      if(auto_on_off){
        pc.requestOn('chair moved')
      }else{
        logger.info(`pc> chair moved - but auto_on_off false => No action taken`)
      }
    }
  }
}

mqtt.Emitter.on('mqtt',(data)=>{
  try{
    if(data.topic == pcObservationTopic){
      pc.observe(JSON.parse(data.msg), data.retained)
    }else if(data.topic == bridgeStateTopic){
      pc.reset()
      if(JSON.parse(data.msg).state === 'online') pc.checkRelay(Date.now())
    }else if(data.topic == "lzig/pc button"){
      pc_button(JSON.parse(data.msg), data.retained)
    }else if(data.topic == "lzig/sonos button"){
      sonos_button(data.topic,JSON.parse(data.msg))
    }else if(data.topic == "lzig/office chair vibration" && !data.retained){
      office_chair_vibration(data.topic,JSON.parse(data.msg))
    }else if(data.topic == config.status.retro_light_relay){
      retro_light(data.topic,data.msg)
    }else if(data.topic == config.status.retro_light_dimmer){
      retro_light(data.topic,JSON.parse(data.msg))
    }else if(data.topic == "lzig/retro button"){
      retro_light(data.topic,JSON.parse(data.msg))
    }
  }catch(e){
    logger.info(`pc> Handling all exceptions : ${e.message}`)
  }
})

mqtt.Emitter.on('disconnected', () => pc.reset())
mqtt.Emitter.on('subscribed', () => pc.checkRelay(Date.now()))
logger.info('pc control started with ON-only button and fresh-power cutoff')
mqtt.start([pcObservationTopic, bridgeStateTopic])
