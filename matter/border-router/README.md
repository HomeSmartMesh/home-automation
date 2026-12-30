# Thread border router on Silent

The official [OpenThread container](https://github.com/openthread/ot-br-posix/tree/main/etc/docker/border-router), started on 2026-12-30 with the Nordic dongle that stayed plugged into Silent. The radio firmware of the old setup, of March 2023, is accepted by it.

```bash
docker volume create otbr-data
docker run -d --name otbr --restart unless-stopped --network host --cap-add NET_ADMIN \
  --device /dev/serial/by-id/usb-Nordic_Semiconductor_ASA_Thread_Co-Processor_556E4B5960F0669B-if00:/dev/ttyACM0 \
  --device /dev/net/tun -v otbr-data:/data \
  -e OT_RCP_DEVICE='spinel+hdlc+uart:///dev/ttyACM0?uart-baudrate=1000000' \
  -e OT_INFRA_IF=enp3s0 -e OT_THREAD_IF=wpan0 -e OT_LOG_LEVEL=5 \
  --log-opt max-size=10m --log-opt max-file=3 \
  openthread/border-router:sha-0e5b64f@sha256:410aa53708eff2e04d5098c05f56b5e89e3883bdf20623a905e11cc6e28c9f4d
```

- The network is `silent-thread` on channel 25. Zigbee is on channel 11. The network and its key are in the volume `otbr-data` and nowhere in git. The Matter Server has a copy for pairing.
- `docker exec otbr ot-ctl state` should say `leader`. After a restart of the container this took about 14 s.
- NAT64, the way for Thread devices to the IPv4 internet, was switched off with `docker exec otbr ot-ctl nat64 disable`. The container turns it on again at its next start.
- If the dongle drops off USB, the container has to be restarted by hand: `docker restart otbr`.
- The firewall and routes from before are in `~/matter-setup/before.txt` on Silent. They already contained four IPv4 rules left by the router that was retired on 2026-12-12. The container uses the same rules and removes them when it stops.

Undo with `docker stop otbr && docker rm otbr`. The volume keeps the network.
