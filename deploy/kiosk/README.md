<!-- SPDX-FileCopyrightText: 2026 LabLog contributors -->
<!-- SPDX-License-Identifier: AGPL-3.0-only -->

# LabLog on FieldLab's kiosk box

The kiosk box (FieldLab-Linux, 10.73.10.10) runs the Engine and PostgreSQL 16
in Docker, beside the kiosk's own containers, so every FieldLab PC reaches
LabLog at `http://10.73.10.10:8073` with or without internet (Principle V).

```sh
sudo git clone https://github.com/ckarc/LogLab /opt/lablog
sudo chown -R "$USER": /opt/lablog
/opt/lablog/deploy/kiosk/install.sh
docker compose -f /opt/lablog/deploy/kiosk/compose.yaml exec engine lablog-operator setup CALL
```

- The Engine answers on port 8073 on every address; PostgreSQL only on
  127.0.0.1. Both start again when the box boots.
- People open it at `https://log.fieldlab.w0cy.com`, which the kiosk's own
  proxy serves (`services/proxy` in github.com/ckarc/fieldlab-kiosk) and
  passes to port 8073. Every PC, tablet and phone trusts it already, with
  nothing to install. From there LabLog opens and reloads even while this box
  is down. The certificate lasts about 45 days without internet; if it ever
  runs out, `http://10.73.10.10:8073` still works.
- The database password is made on the first run and kept in
  `deploy/kiosk/.env`, readable only by the kiosk's user. The log lives in
  the Docker volume `lablog_db`.
- The Engine reads the kiosk's MQTT broker on 127.0.0.1:1883 for the GPS fix
  and which internet link is up, so it downloads nothing over Starlink.
- It updates itself: cron runs `autoupdate.sh` every 5 minutes. While the
  gateway says the internet is the shop link (never Starlink or the phone
  tether), it pulls a newer `main` and rebuilds and restarts the Engine when
  the Engine changed (migrations run as it starts). Otherwise it waits and
  LabLog keeps running. A failed build leaves the running Engine alone.
  What it did: `~/.local/state/lablog-kiosk/autoupdate.log`. To stop it,
  remove its line with `crontab -e`.
- Logs: `docker compose -f /opt/lablog/deploy/kiosk/compose.yaml logs engine`.

FieldLab PCs need no settings for it: the Station Agent links to this Engine
by itself, as the station named after the computer (`fl-1` on FL-1), and an
administrator approves it once in LabLog under Menu > Radios and stations > Station Agents.
