sudo cp py/nrf_mesh/nrf_mesh.service /lib/systemd/system/
sudo chmod 644 /lib/systemd/system/nrf_mesh.service
sudo chmod +x py/nrf_mesh/nrf_mesh.py
sudo systemctl daemon-reload
sudo systemctl enable nrf_mesh.service
sudo systemctl start nrf_mesh.service
sudo systemctl status nrf_mesh.service

# Heat Cut, Bathroom and PC Power are user services. Their units are in each `user/` directory.

sudo cp py/hover/hover.service /lib/systemd/system/
sudo chmod 644 /lib/systemd/system/hover.service
sudo chmod +x py/hover/hover.py
sudo systemctl daemon-reload
sudo systemctl enable hover.service
sudo systemctl start hover.service

sudo cp js/window_roll/roll.service /lib/systemd/system/
sudo chmod 644 /lib/systemd/system/roll.service
sudo chmod +x js/window_roll/roll.js
sudo systemctl daemon-reload
sudo systemctl enable roll.service
sudo systemctl start roll.service

sudo cp js/lifx/lifx.service /lib/systemd/system/
sudo chmod 644 /lib/systemd/system/lifx.service
sudo chmod +x js/lifx/run.js
sudo systemctl daemon-reload
sudo systemctl enable lifx.service
sudo systemctl start lifx.service

sudo cp py/hue/hue.service /lib/systemd/system/
sudo chmod 644 /lib/systemd/system/hue.service
sudo chmod +x py/hue/hue.py
sudo systemctl daemon-reload
sudo systemctl enable hue.service
sudo systemctl start hue.service

if [ "$(hostname -s)" = "silent" ]; then
    echo "Silent uses the Influx collector user service. See py/influx/readme.md."
else
    sudo cp py/influx/influx_mqtt.service /lib/systemd/system/
    sudo chmod 644 /lib/systemd/system/influx_mqtt.service
    sudo chmod +x py/influx/influx_client.py
    sudo systemctl daemon-reload
    sudo systemctl enable influx_mqtt.service
    sudo systemctl start influx_mqtt.service
fi

sudo cp js/camera_lapse/lapse.service /lib/systemd/system/
sudo chmod 644 /lib/systemd/system/lapse.service
sudo chmod +x js/camera_lapse/lapse.js
sudo systemctl daemon-reload
sudo systemctl enable lapse.service
sudo systemctl start lapse.service

sudo cp js/sonos/sonos.service /lib/systemd/system/
sudo chmod 644 /lib/systemd/system/sonos.service
sudo chmod +x js/sonos/node-sonos-http-api/server.js
sudo systemctl daemon-reload
sudo systemctl enable sonos.service
sudo systemctl start sonos.service



sudo systemctl set-property nrf_mesh.service Framework=raspi_iot
hover
roll
lifx
hue
influx_mqtt
lapse
