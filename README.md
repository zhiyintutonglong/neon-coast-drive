# NEON COAST 3.1

20x20 city, 6 tuned cars, 90-degree cornering, first-person cockpit, cinematic post-processing,
multi-path real multiplayer (MQTT / ntfy / WebRTC P2P), free roam on foot.
Open the Pages URL on your phone to play.

Multiplayer:
- Auto: public MQTT brokers + ntfy.sh relay, 6 rooms, same-room players share a map.
- No server: tap "直连" to create an invite link; friend opens it and sends back the answer link.
- Self-host: python3 relay_server.py 9001 then use ?mqtt=ws://<ip>:9001/mqtt or ?ntfy=http://<ip>:9001
- ?room=3 fixes a room. ?mqtt= / ?ntfy= use a custom relay.
