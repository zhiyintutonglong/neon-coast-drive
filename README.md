# NEON COAST 3.5

20x20 city, 6 tuned cars, 90-degree cornering, first-person cockpit, cinematic post-processing,
on-foot joystick + melee attacks + street NPCs, and simplified multiplayer.
Open the Pages URL on your phone to play.

## Multiplayer (works even with no relay)
- Tap "直连". If public relays are reachable: you get a 6-digit code, friend enters it, done.
- If all relays are blocked (common on CN mobile / WeChat browser): tap "直连" anyway. It now generates an invite link. Send it to a friend; they open it and copy the auto-generated return link; you tap "读剪贴板" or paste it into the input box and tap "输入即连". No server involved.
- You can also fill "中继地址" in the panel (e.g. `ws://<pc-ip>:9001/mqtt`) instead of editing the URL.
- Easiest: tap "直连" to get a 6-digit code (or a link); a friend enters the code and the P2P link is established automatically.
- DataChannel position sync needs no relay after handshake, but the handshake uses one public/self-hosted relay (i.e. no *self-built* server required).
- Auto: public MQTT brokers + ntfy.sh relay, 6 rooms; same-room players share a map.
- Self-host: `python3 relay_server.py 9001`, then `?mqtt=ws://<ip>:9001/mqtt` or `?ntfy=http://<ip>:9001`
- `?room=3` fixes a room. `?mqtt=` / `?ntfy=` use a custom relay.

## Quality
「画质」 toggles high (DPR<=1.5, bloom/ACES/4x MSAA) and smooth (DPR 1, no post, no blur) modes.
