# NEON COAST 3.8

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
「画质」cycles 3 tiers: smooth (1x DPR), high (1.5x + bloom/ACES/4x MSAA), ultra (up to 3x DPR, 3-pass bloom, sharpening, chromatic aberration, contact shadow, refined HUD). Ultra auto-enables on flagship devices and steps down if frame time stays high.

## Matchmaking
Default room is a shared 20-minute public slice; a lobby topic broadcasts occupancy so lone players converge into the busiest room. Use `?room=N` for a private room. Street NPC count is 72.

## Dynamic traffic density
28 cars / 72 pedestrians normally; rush hours 07-09 and 17-19 raise to 40 / 100; while a job is active the road clears to 22 / 60 (job takes priority, rush-hour boost disabled). Tap the mission bar to see the current density.

## Global leaderboard (server-side history, RACE ONLY)
`leaderboard.json` in this repo is the authoritative history, aggregated every 5 minutes by GitHub Actions (enabled, `.github/workflows/leaderboard.yml`) from the ntfy.sh topic; the same run mirrors recent scores and relay health into `leaderboard.json` so the page only needs same-origin requests `neoncoast-v3-lb`. **Only the 9-gate time trial counts** — taxi deliveries, escape missions and any other `kind` are rejected at every ingress (local submit, peer broadcast, archive file, ntfy cache poll, aggregator script), identically for all players. **Every finished run is a separate row; one player can hold many rows.** Only exact duplicates of the same run (same name + same time, caused by legacy random identities) are collapsed. Every completed time trial is POSTed to that topic; the page polls the cached topic every 8s while the leaderboard panel is open (20s in background) and the archive every 30s; the workflow merges it with the existing archive, keeps one row per run, sorts ascending, and commits only on change. The page reads this file same-origin, so the TOP 10 is visible even when no other player is online. Score identity (`nc_pid`) and name (`nc_pname`) are persisted in localStorage; the leaderboard key is `(player,time)`, not the player alone. Use `?lbntfy=` to point the archive topic at a self-hosted ntfy relay.

Fastest completed runs across all players (not room-scoped), sorted by completion time ascending, one best time per player. Scores propagate over MQTT lobby topic, ntfy, WebRTC DataChannel and BroadcastChannel, and are cached in localStorage. Tap the mission bar to open the TOP 10 panel.

## Combat
Real players, simulated cars, police cars and street NPCs are all attackable/stealable entities. Simulated cars fight back after being hit.
「画质」 toggles high (DPR<=1.5, bloom/ACES/4x MSAA) and smooth (DPR 1, no post, no blur) modes.
