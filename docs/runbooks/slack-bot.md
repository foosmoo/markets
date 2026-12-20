# Slack bot service runbook

Part of [the runbooks](README.md).

Run the Slack bot and OpenCode as systemd system services on boxmine. The
services start at boot without a user session, restart after failure and write
logs to journald. Secrets come from systemd encrypted credentials.

The unit files live in src/clients/slack_bot/deploy/:

- markets-bot.service
- opencode.service
- opencode-service.sh
- gh-with-credentials.sh

## Prerequisites

- The repository is at /home/foo/devel/markets and make install has run there.
- OpenCode is installed at /home/foo/.opencode/bin/opencode.
- /home/foo/.config/markets-bot/config.toml exists for the bot.
- The GitHub SSH key and ~/.ssh/config are configured for user foo.
- The OpenRouter credential is stored in OpenCode.
- systemd encrypted credentials exist under /etc/markets-bot.

## Sync encrypted credentials

Run this from the workstation repository root. It reads tokens from the
workstation keyring and encrypts them directly on boxmine. The plaintext stays
in memory.

```bash
set -euo pipefail
cd /home/foo/devel/markets

ssh boxmine 'sudo install -d -m 0700 -o root -g root /etc/markets-bot'

for name in slack-bot-token slack-app-token github-token; do
  .venv/bin/python - "$name" <<'PY' \
    | ssh boxmine "sudo systemd-creds encrypt --name=$name - /etc/markets-bot/$name.cred"
import keyring, sys
value = keyring.get_password("markets-slack-bot", sys.argv[1])
if not value:
    raise SystemExit(f"missing keyring entry {sys.argv[1]}")
sys.stdout.write(value)
PY
done

ssh boxmine 'sudo sh -c "chown root:root /etc/markets-bot/*.cred && chmod 0400 /etc/markets-bot/*.cred"'
```

Create the fixed OpenCode service password once:

```bash
ssh boxmine 'openssl rand -hex 24 | sudo systemd-creds encrypt --name=opencode-password - /etc/markets-bot/opencode-password.cred'
ssh boxmine 'sudo sh -c "chown root:root /etc/markets-bot/opencode-password.cred && chmod 0400 /etc/markets-bot/opencode-password.cred"'
```

Rotate one token by rotating it at the provider, updating the workstation
keyring entry, repeating the single-name sync loop, restarting the affected
unit and revoking the old token.

## Install and enable

Run on boxmine.

```bash
sudo ln -sf /home/foo/devel/markets/src/clients/slack_bot/deploy/opencode.service /etc/systemd/system/opencode.service
sudo ln -sf /home/foo/devel/markets/src/clients/slack_bot/deploy/markets-bot.service /etc/systemd/system/markets-bot.service
sudo ln -sf /home/foo/devel/markets/src/clients/slack_bot/deploy/gh-with-credentials.sh /usr/local/bin/gh
sudo systemctl daemon-reload
sudo systemctl enable --now opencode.service markets-bot.service
```

The gh wrapper reads the GitHub token from the OpenCode service credential file
so agent shell commands can create pull requests without a plaintext gh config.

No linger is required because these are system services, not user services.

## Status and logs

```bash
systemctl status opencode.service markets-bot.service --no-pager
journalctl -u opencode.service -n 50 --no-pager
journalctl -u markets-bot.service -n 50 --no-pager
journalctl -u markets-bot.service -f
```

Job progress lines appear in the markets-bot journal. Tokens are redacted.

## Restart and recovery

Restart the bot after a config or code change:

```bash
sudo systemctl restart markets-bot.service
```

On start, the runner recovers queued, running and waiting jobs from the SQLite
job store. An active OpenCode session is reattached when the adapter reference
is still valid. A missing or unknown session is marked orphaned and the Slack
thread is updated.

To check a job after restart, run /markets job in #markets-bot and inspect the
job thread. Restarting opencode.service interrupts active OpenCode sessions.

## Failure recovery

Both units use Restart=on-failure with RestartSec=5. Check service state and
logs after a failure:

```bash
systemctl is-active opencode.service markets-bot.service
journalctl -u markets-bot.service -n 100 --no-pager
journalctl -u opencode.service -n 100 --no-pager
```

If repeated failures hit StartLimitBurst, fix the error and run:

```bash
sudo systemctl reset-failed markets-bot.service opencode.service
sudo systemctl start opencode.service markets-bot.service
```

## Upgrade

Run from the repository root on boxmine:

```bash
cd /home/foo/devel/markets
git switch develop
git pull --ff-only origin develop
make install
sudo systemctl restart markets-bot.service
journalctl -u markets-bot.service -n 30 --no-pager
```

Restart opencode.service only when the OpenCode CLI or its configuration
changed. The SQLite job store at
/home/foo/.local/state/markets-bot/jobs.sqlite3 survives restarts. Back it up
before an upgrade when active jobs matter.

## Uninstall

```bash
sudo systemctl disable --now markets-bot.service opencode.service
sudo rm /etc/systemd/system/markets-bot.service /etc/systemd/system/opencode.service
sudo rm /usr/local/bin/gh
sudo systemctl daemon-reload
sudo rm -rf /etc/markets-bot
```

## Verification

```bash
systemctl is-enabled markets-bot.service opencode.service
systemctl is-active markets-bot.service opencode.service
journalctl -u markets-bot.service -n 20 --no-pager
```

Expected: both enabled and active; the bot log shows the Slack Bolt app running.

To test failure recovery, read the main PID and terminate it, then check that
systemd restarts the service:

```bash
systemctl show markets-bot.service -p MainPID
sudo kill -9 <MainPID>
systemctl is-active markets-bot.service
systemctl show markets-bot.service -p NRestarts
```
