import os
import sys
import paho.mqtt.client as mqtt
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS
import requests
import datetime
import logging as log
import cfg
from time import sleep
import socket
import json
import re
from mqtt import mqtt_start
import dateutil.parser
from dotenv import load_dotenv
import utils as utl
from telemetry_storage import TelemetryStorage

def name_room(name):
    text = name.lower()
    for name,room_list in devices["rooms"].items():
        if(text in room_list):
            return name
    if("office" in text):
        return "office"
    elif("living" in text):
        return "livingroom"
    elif("bath" in text):
        return "bathroom"
    elif("bed" in text):
        return "bedroom"
    elif("kitchen" in text):
        return "kitchen"
    elif("hall" in text):
        return "hallway"
    elif("balcony" in text):
        return "balcony"
    return None

def name_function(name):
    text = name.lower()
    func_list = []
    for func,devices_list in devices["functions"].items():
        if(text in devices_list):
            func_list.append(func)
    if("heat" in text):
        func_list.append("heat")
    if("weather" in text):
        func_list.append("weather")
    if("switch" in text):
        func_list.append("switch")
    if("socket" in text):
        func_list.append("socket")
    if("button" in text):
        func_list.append("button")
    return "-".join(func_list)

def name_device_model(model):
    text = model.lower()
    for model,models_list in devices["models"].items():
        if(text in models_list):
            return model
    return None

def add_room(data_point):
    name = data_point["tags"]["name"]
    room = name_room(name)
    if(room is not None):
        data_point["tags"]["room"] = room
    return

def add_function(data_point):
    name = data_point["tags"]["name"]
    func_list_string = name_function(name)
    if(func_list_string):
        data_point["tags"]["function"] = func_list_string
    return

def add_device_model(data_point):
    name = data_point["tags"]["name"]
    device_model = name_device_model(name)
    if(device_model is not None):
        data_point["tags"]["model"] = device_model
    return

def set_type(fields,param,set_type):
    if(param in fields):
        if(set_type == "float"):
            fields[param] = float(fields[param])
        elif(set_type == "int"):
            fields[param] = int(fields[param])
        elif(set_type == "bool"):
            fields[param] = bool(fields[param])
        elif(set_type == "boolstring"):
            if(fields[param].lower in ["on","true","1"]):
                fields[param] = True
            elif(fields[param].lower in ["off","false","0"]):
                fields[param] = False
            else:
                del fields[param]
        else:
            log.error(f"unknown type {set_type}")
    return

def check_all_types(fields):
    for type_name,type_val in devices["allowed_fields"].items():
        set_type(fields,type_name,type_val)
    return

def check_allowed_fields(fields):
    for key in list(fields.keys()):#list is to copy and allow change
        if (fields[key] is None):
            del fields[key]
        if(key not in list(devices["allowed_fields"].keys())):
            del fields[key]
    return
def last_seen_fresh(last_seen_text):
    last_seen_time = dateutil.parser.parse(last_seen_text).replace(tzinfo=None)
    diff = datetime.datetime.now() - last_seen_time
    if(diff.total_seconds() > 2):
        return False
    else:
        return True

def check_last_seen_discard(fields,name):
    is_last_seen_relevant = False
    if("last_seen" in fields):
        is_last_seen_relevant = True
        last_seen = fields["last_seen"]
        del fields["last_seen"]
        is_last_seen_fresh = last_seen_fresh(last_seen)
    if(is_last_seen_relevant) and (not is_last_seen_fresh):
        log.info("postdiscarded from "+name+" last seen at "+last_seen)
    return is_last_seen_relevant

def check_range_discard(fields,name):
    for key in fields.keys():
        if(key in devices["range"]):
            min = devices["range"][key]["min"]
            max = devices["range"][key]["max"]
            val = fields[key]
            if((val < min) or (val > max)):
                log.warning(f"val {val} out of range [{min},{max}] from {name}")
                return True
    return False

def object_to_text(data):
    point = data["measurement"]
    if("tags" in data):
        point += ","
        for key,tag in data["tags"].items():
            tag = tag.replace(" ","\ ").replace(",","\,").replace("=","\=")
            point += f"{key}={tag},"
        point = point[:-1]
    point += " "
    for key,field in data["fields"].items():
        point += f"{key}={field},"
    point = point[:-1]
    return point

def post_message(point,topic):
    try:
        record = object_to_text(point)
        write_api.write(bucket=bucket, org=org, record=record)
        log.debug(f"{topic} posted '{record}'")
    except requests.exceptions.ConnectionError:
        log.error("ConnectionError sample skipped "+topic)
    except Exception as e:
        log.error(e)
    #except influxdb.exceptions.InfluxDBClientError as e:
    #    log.error("InfluxDBClientError with "+topic+" : " +payload+" >>> "+str(e) )
    return


def construct_shellies(topic,payload):
    data_point = None
    if(topic in devices["friendly_names"]["topics"]):
        topic_parts = topic.split('/')
        sensor = topic_parts[4]
        value = float(payload)
        name = devices["friendly_names"]["topics"][topic]
        data_point = {
                "measurement": "socket",
                "tags":{
                    "group":"shellies",
                    "name":name
                },
                "fields": {
                    sensor: value
                }
            }
    return data_point

def construct_nrf(topic_parts,payload):
    data_point = None
    name = topic_parts[1]
    fields = json.loads(payload)
    check_allowed_fields(fields)
    check_all_types(fields)
    if(check_last_seen_discard(fields,name)):
        return
    if("temperature" in fields):
        data_point = {
                "measurement": "weather",
                "fields": fields
            }
    elif("light" in fields):
        data_point = {
                "measurement": "light",
                "fields": {"ambient":fields["light"]}
            }
    elif("alive_count" in fields):
        data_point = {
                "measurement": "state",
                "fields": fields
            }
    elif("voltage" in fields):
        data_point = {
                "measurement": "state",
                "fields": fields
            }
    elif("rssi" in fields):
        data_point = {
                "measurement": "network",
                "fields": fields
            }
    else:
        print("unknown fields")
        print(fields)
        return
    data_point["tags"] = {
        "name":name,
        "group":topic_parts[0],
    }
    return data_point

def construct_thread_tags(topic_parts,payload):
    data_point = None
    name = topic_parts[1]
    fields = json.loads(payload)
    check_allowed_fields(fields)
    check_all_types(fields)
    if(check_last_seen_discard(fields,name)):
        return
    if(len(topic_parts) == 3):
        measurement = topic_parts[2]
    else:
        measurement = "ambient"#all in one so no specific measurement
    data_point = {
            "measurement"   : measurement,
            "tags":{
                "group"         :topic_parts[0],
                "name"        :topic_parts[1],
            },
            "fields"        :fields
        }
    return data_point

def construct_lzig(topic_parts,payload,retained=False):
    if(len(topic_parts) != 2):
        return
    data_point = None
    name = topic_parts[1]
    fields = json.loads(payload)
    energy_field = devices.get("zigbee_energy_fields", {}).get(name)
    if energy_field and fields.get("energy") is None:
        energy = fields.get(energy_field)
        if type(energy) in (int, float) and energy >= 0:
            fields["energy"] = energy
    if telemetry and name in telemetry.contact_names:
        fields.pop("contact", None)
    if "contact" in fields:
        last_seen = fields.get("last_seen")
        if (type(fields["contact"]) is not bool or retained
                or (last_seen and not last_seen_fresh(last_seen))):
            del fields["contact"]
    check_allowed_fields(fields)
    check_all_types(fields)
    if(check_last_seen_discard(fields,name)):
        return
    if(check_range_discard(fields,name)):
        return
    if("pm25" in fields):
        measurement = "air"
    elif("temperature" in fields):
        measurement = "weather"
    elif("current" in fields):
        measurement = "socket"
    elif("current_heating_setpoint" in fields):
        measurement = "heating"
    elif("linkquality" in fields or "contact" in fields):
        measurement = "network"
    else:
        return None
    data_point = {
            "measurement": measurement,
            "fields": fields,
            "tags":{
                "group"         :topic_parts[0],
                "name"        :topic_parts[1],
            },
        }
    return data_point

def construct_esphome(topic_parts,payload):
    if(len(topic_parts) != 4):
        return
    data_point = None
    group = topic_parts[0]
    name = topic_parts[1]
    measurement = topic_parts[2]
    field = topic_parts[3]
    fields = {field:payload}
    check_allowed_fields(fields)
    check_all_types(fields)
    if(not fields):
        return None
    data_point = {
            "measurement":  measurement,
            "fields"     :  fields,
            "tags":{
                "group" :   group,
                "name"  :   name,
            },
        }
    return data_point

def construct_generic(topic_parts,payload):
    if(len(topic_parts) != 2):
        return None
    data_point = None
    name = topic_parts[1]
    fields = json.loads(payload)
    check_allowed_fields(fields)
    check_all_types(fields)
    if(check_last_seen_discard(fields,name)):
        return
    data_point = {
            "measurement": name,
            "fields": fields,
            "tags":{
                "group"         :topic_parts[0],
                "name"        :topic_parts[1],
            },
        }
    return data_point

# -------------------- mqtt events -------------------- 
def mqtt_on_message(client, userdata, msg):
    topic_parts = msg.topic.split('/')
    try:
        if telemetry and telemetry.consume(msg):
            return
        post = None
        payload = msg.payload.decode('utf-8')
        if topic_parts[:2] == ["lzig", "battery-observation"]:
            if len(topic_parts) != 3 or msg.retain or not re.fullmatch(r"0x[0-9a-f]{16}", topic_parts[2]):
                return
            data = json.loads(payload)
            voltage, stamp = data.get("voltage"), data.get("observedAt")
            now_ms = int(datetime.datetime.now().timestamp() * 1000)
            if (type(voltage) is int and 1000 <= voltage <= 20000 and
                    type(stamp) is int and now_ms - 60_000 <= stamp <= now_ms + 2000):
                point = (Point("battery_observation").tag("group", "lzig").tag("name", topic_parts[2])
                         .field("voltage", voltage).time(stamp, WritePrecision.MS))
                write_api.write(bucket=bucket, org=org, record=point)
            return
        if(topic_parts[0] == "shellies"):
            post = construct_shellies(msg.topic,payload)
        elif(topic_parts[0] == "nrf"):
            post = construct_nrf(topic_parts,payload)
        elif(topic_parts[0] == "thread_tags"):
            post = construct_thread_tags(topic_parts,payload)
        elif(topic_parts[0] == "lzig"):
            post = construct_lzig(topic_parts,payload,retained=msg.retain)
        elif(topic_parts[0] == "esphome"):
            post = construct_esphome(topic_parts,payload)
        else:
            post = construct_generic(topic_parts,payload)
        if(post != None):
            add_room(post)
            add_device_model(post)
            add_function(post)
            post_message(post,msg.topic)
    except:
        log.exception("message")

# -------------------- main -------------------- 
load_dotenv()
config = cfg.configure_log(__file__)
root_path = os.path.join(os.path.dirname(__file__),"../..")

devices = utl.load_yaml(os.path.join(root_path,"devices.yaml"))
# -------------------- influxDB client -------------------- 
bucket = config["influxdb"]["bucket"]
org = config["influxdb"]["org"]
write_client = InfluxDBClient(  url=config["influxdb"]["url"],
                            token=os.getenv("INFLUXDB_TOKEN"),
                            org=org)
write_api = write_client.write_api(write_options=SYNCHRONOUS)

def telemetry_tags(point):
    add_room(point)
    add_device_model(point)
    add_function(point)

policy_path = os.path.join(root_path, 'telemetry-policy.yaml')
telemetry = TelemetryStorage(utl.load_yaml(policy_path),
                             lambda points: write_api.write(bucket=bucket, org=org, record=points),
                             telemetry_tags) if os.path.isfile(policy_path) else None

# -------------------- Mqtt Client -------------------- 
#will start a separate thread for looping
clientMQTT = mqtt_start(config,mqtt_on_message,True)

while(True):
    sleep(3)
    if telemetry:
        telemetry.flush()
    #The MQTT keeps looping on a thead
    #All there is to do here is not to exit
