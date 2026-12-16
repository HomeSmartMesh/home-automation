check_service () {
    STATUS="$(systemctl is-active $1)"
    if [ "${STATUS}" = "active" ]; then
        echo "$1 is running"
    else 
        echo "$1 is dead"  
    fi
}

check_service "nrf_mesh"
check_service "hue"
check_service "telegraf"
check_service "zigbee2mqtt"
check_service "bathroom"
if [ "$(hostname -s)" = "silent" ]; then
    if systemctl --user is-active --quiet influx_mqtt.service; then
        echo "influx_mqtt user service is running"
    else
        echo "influx_mqtt user service is inactive"
    fi
else
    check_service "influx_mqtt"
fi
check_service "lifx"
check_service "roll"
check_service "watchbots"
check_service "heat_cut"
check_service "home_status"
check_service "pc_power"
check_service "lapse"

#check now the Docker Compose containers
docker compose ps
