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
for service in heat_cut influx_mqtt bathroom pc_power home-web home-api home-api-gateway; do
    if systemctl --user is-active --quiet "$service.service"; then
        echo "$service user service is running"
    else
        echo "$service user service is inactive"
    fi
done
check_service "lifx"
check_service "roll"
check_service "home_status"
check_service "lapse"

#check now the Docker Compose containers
docker compose ps
