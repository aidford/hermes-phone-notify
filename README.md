# phone-notify

![phone-notify](docs/phone-notify-hero.svg)

Ask your assistant what your phone already knows. **phone-notify** keeps the notifications of the apps you choose, turns bank notifications into a ledger, and never taps or sends anything on the phone.

<p align="center"><img src="docs/phone-notify-chat.svg" width="560" alt="/bank in Telegram"></p>

Reads the notification shade (and, optionally, the SMS inbox) of your Android phones over `adb`, **read-only**,
and gives your Hermes agent two tools:

- `phone_feed` — what any configured app said and when ("did Nova Poshta write?", "what did the bank send today?").
- `bank_operations` — card operations parsed from bank notifications/SMS, with totals per currency
  ("how much did I spend this month?", "what did I pay at Silpo?").

Plus the slash command `/bank` (this month's operations, no model call) and optional monthly markdown notes.

Nothing is tapped, dismissed or sent on the phone: the plugin only runs `dumpsys notification --noredact` and
`content query content://sms/inbox`. A phone that is offline is skipped quietly.

## Two ways in

- **Phone app (recommended, one app per device):** the app keeps a `NotificationListenerService` and posts to
  `POST /api/plugins/phone-notify/devices/{device_id}/notifications` on the Hermes dashboard, signed in like any
  dashboard client. If `hermes-mobile-app-connector` is installed, the app sends its pairing token in
  `X-Hermes-Mobile-Device-Token`, so one pairing covers both. `GET .../devices/{device_id}/setup` tells the app which
  packages and SMS senders to forward, so nothing else leaves the phone. Body:
  `{"items": [{"package": "...", "title": "...", "text": "...", "posted_at": 1797000000000}]}`; an SMS item has
  `sms_from` instead of `package`.
- **adb (no app):** for a phone with debugging enabled and reachable from the Hermes box; see Collecting.

## Install

```bash
hermes plugins install https://github.com/aidford/hermes-phone-notify
hermes plugins doctor phone-notify
hermes plugins enable phone-notify      # restart the gateway afterwards
```

The phone needs USB debugging, or wireless `adb tcpip 5555` reachable from the Hermes box (Tailscale works well).

## Settings (`plugins.entries.phone-notify.settings` in `config.yaml`)

```yaml
devices:
  - {id: phone, label: "Galaxy A34", profiles: [me]}            # add adb: "host:5555" for the adb way
sources:
  - id: banks
    label: Banks
    device: "*"                    # any phone, or a phone id
    packages: [ua.privatbank.ap24, com.ftband.mono, com.fuib.android.spot.online]
    sms_senders: ["^PUMB$"]        # regexes on the SMS sender; leave out for no SMS
    parser: bank_ua                # raw | bank_ua
    notes_folder: Banks            # monthly notes under notes_dir/notes_folder; leave out for none
  - {id: parcels, label: Parcels, device: phone, packages: [ua.novaposhtaa], parser: raw}
notes_dir: ~/notes/Finance
keep_days: 400
timezone: Europe/Kyiv
```

`profiles` limits which people a phone's data is shown for when a tool gets `person`.

### Triage and rules

```yaml
rules:                             # decided before any model, first match wins
  - {packages: [com.anthropic.aibo, com.openai.chatgpt], bucket: log, why: own assistants}
  - {packages: [org.telegram.messenger], title: "^MyBot$", bucket: log}
  - {packages: ["com\\.ads\\..*"], bucket: drop}   # drop: not stored at all
triage:
  enabled: true
  who: Alex                        # whose phone, for the prompt
  quiet_hours: 23-7                # nothing is read at night; items wait for the morning
  provider: my-provider            # an OpenAI-style provider entry in config.yaml (or profile: NAME)
  model: fast
  inbox_board: inbox               # Hermes kanban board for "inbox" cards
  inbox_assignee: me               # cards get this assignee and the triage status, so no agent picks them up
  max_cards: 5                     # cards per run
  send: alerts                     # alerts (default) | meaning | off: which "now" lines also go out as a message
  digest_dir: ~/notes/Notifications  # optional: one markdown note a day with the important lines and to-dos
```

`run.py triage` sorts new notifications into three buckets: **now** (marked important; printed, so a cron job
delivers it, only for what is out of the ordinary: a login or a charge you probably didn't make, a declined payment,
an emergency. Your phone already shows every notification, so ordinary purchases and messages are never echoed;
`send: meaning` also sends lines that add something the notification doesn't say, and two lines about the same amount,
such as the bank and the wallet on one purchase, go as one message),
**inbox** (a card on the kanban board, no message), **log** (kept in the feed only). Notifications from one chat are
sent to the model as one group. The `phone_feed` tool and `GET /api/plugins/phone-notify/feed?bucket=` show each
bucket. With `digest_dir`, each run adds its now and inbox lines to that day's note, so the analysis is in your notes
rather than in your messages.

## Collecting

Collection is a separate step, so the agent never waits on the phone. Run it from a no-agent Hermes cron job:

```bash
cat > ~/.hermes/scripts/phone-notify-collect.sh <<'SH'
#!/bin/sh
exec python3 -I "$HOME/.hermes/plugins/phone-notify/run.py" collect
SH
chmod 700 ~/.hermes/scripts/phone-notify-collect.sh
hermes cron create '*/5 * * * *' --name "phone-notify collect" --script phone-notify-collect.sh --no-agent --catch-up off
```

`collect` prints nothing, so the job never messages anyone. Other commands: `run.py collect --dry`, `run.py show`,
`run.py test` (parser self-test), `run.py import-legacy ops.json --source banks`.

Notifications dismissed before a poll are missed, so totals are a lower bound; the tools say so.

## Parsers

`parsers/raw.py` keeps the text. `parsers/bank_ua.py` handles the usual Ukrainian bank wording
("amount currency, merchant, card, balance") and skips ads. Add your own: a module with `parse(title, text)` that
returns a dict or `None`, registered in `parsers/__init__.py`.

## Privacy

Data stays in `~/.hermes/plugin-data/phone-notify/` and your notes folder. One-time codes, passwords and card
numbers (Luhn-checked) are masked as `•••` before anything is stored; `run.py mask-stored` masks items stored by
an older version. `--noredact` shows full notification
text, so only list apps you want the agent to read.

## Ready-made assistant

This plugin comes from [Aidford](https://aidford.com/?utm_source=github&utm_medium=readme&utm_campaign=phone-notify), a ready-made assistant built on Hermes Agent that connects to your computer, phone, home and tasks. If you'd rather not assemble Hermes yourself, start there. It is a private pilot for now.

License: MIT.
