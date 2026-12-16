const fs = require('fs')
const mqtt = require('mqtt')
const {logger} = require('./logger.js')
const events = require('events')
const Emitter = new events.EventEmitter()

const config = JSON.parse(fs.readFileSync(__dirname+'/config.json'))
var client;

const options = {qos:2, retain:false}

function onMessageArrived(topic,message,packet) {
  logger.debug(`mqtt> ${topic} : ${message}`);
  Emitter.emit('mqtt',{topic:topic,msg:message,retained:packet.retain});
}

function start(extraTopics){
  logger.info(`creating client connection to ${config.mqtt.host}:${config.mqtt.port}`);
  client = mqtt.connect(`mqtt://${config.mqtt.host}:${config.mqtt.port}`, {
    queueQoSZero: false,
    resubscribe: false,
  });
  client.on('connect', () => {
    logger.info("onConnect");
    client.subscribe([...config.mqtt.subscriptions, ...extraTopics], (error, grants) => {
      if(error || grants.some(grant => grant.qos === 128)){
        logger.error(`MQTT subscription failed: ${error?.message ?? 'broker rejected topic'}`);
        return;
      }
      Emitter.emit('subscribed');
    });
  });
  client.on('close', () => {
    logger.warn("MQTT disconnected");
    Emitter.emit('disconnected');
  });
  client.on('message',onMessageArrived);
}

function publish(topic,message,publishOptions = options){
  client.publish(topic,message,publishOptions)
}
//----------------------------------------------------------------------------------
module.exports = {start,Emitter,publish}
