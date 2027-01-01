# Slack bot service runbook

Part of [the runbooks](README.md).

Run the Slack bot and OpenCode as systemd system services under an unprivileged
Linux user account. The services start at boot without a user session, restart
after failure and write logs to journald. Secrets come from systemd encrypted
credentials.

The deployment files live in src/clients/slack_bot/deploy/:

- markets-bot.service.in: systemd unit template for the bot.
- opencode.service.in: systemd unit template for OpenCode.
- service.example.toml: example deployment config.
- install_units.py: renders the templates and installs the units.
- opencode-service.sh: wrapper that exports credentials for OpenCode.
- gh-with-credentials.sh: gh wrapper that reads the GitHub token at call time.

## Configure

Copy the example config and fill in the target host values:

```bash
install -d -m 0700 ~/.config/markets-bot
install -m 0600 src/clients/slack_bot/deploy/service.example.toml ~/.config/markets-bot/service.toml
```

| Key | Example | Meaning |
| --- | --- | --- |
| user | your-user | Linux user that runs both services |
| group | your-user | primary group for that user |
| home | /home/your-user | home directory for that user |
| repo_path | /home/your-user/devel/markets | absolute path to the repository clone |
| opencode_bin | /home/your-user/.opencode/bin/opencode | absolute path to the OpenCode binary |
| credential_dir | /etc/markets-bot | root-owned directory for encrypted credentials |

All paths must be absolute. The user account must exist on the target host.

## Prerequisites

- The repository is cloned at repo_path and make install has run there.
- OpenCode is installed at opencode_bin.
- The bot config exists at /home/your-user/.config/markets-bot/config.toml.
- The GitHub SSH key and ~/.ssh/config are configured for user.
- The OpenRouter credential is stored in OpenCode.
- The fine-grained GitHub token has Issues read and write, plus Contents and
  Pull requests read and write, Actions read and Commit statuses read.
- systemd encrypted credentials exist under credential_dir.
- The gh CLI is installed at /usr/bin/gh.

## Sync encrypted credentials

Run this from a workstation that holds the tokens in keyring service
markets-slack-bot. It reads each token from the keyring and encrypts it directly
on the target host. The plaintext stays in memory.

```bash
set -euo pipefail
cd /home/your-user/devel/markets

HOST=your-host
CREDENTIAL_DIR=/etc/markets-bot

ssh "$HOST" "sudo install -d -m 0700 -o root -g root $CREDENTIAL_DIR"

for name in slack-bot-token slack-app-token github-token; do
  .venv/bin/python - "$name" <<'PY' \
    | ssh "$HOST" "sudo systemd-creds encrypt --name=$name - $CREDENTIAL_DIR/$name.cred"
import keyring, sys
value = keyring.get_password("markets-slack-bot", sys.argv[1])
if not value:
    raise SystemExit(f"missing keyring entry {sys.argv[1]}")
sys.stdout.write(value)
PY
done

ssh "$HOST" "sudo sh -c 'chown root:root $CREDENTIAL_DIR/*.cred && chmod 0400 $CREDENTIAL_DIR/*.cred'"
```

If the tokens are not in a keyring, encrypt them directly on the target host
from a secret manager or interactive input:

```bash
ssh "$HOST" 'sudo systemd-creds encrypt --name=slack-bot-token - /etc/markets-bot/slack-bot-token.cred'
```

Create the fixed OpenCode service password once:

```bash
ssh "$HOST" 'openssl rand -hex 24 | sudo systemd-creds encrypt --name=opencode-password - /etc/markets-bot/opencode-password.cred'
ssh "$HOST" 'sudo sh -c "chown root:root /etc/markets-bot/opencode-password.cred && chmod 0400 /etc/markets-bot/opencode-password.cred"'
```

Rotate one token by rotating it at the provider, updating the keyring entry,
repeating the single-name sync loop, restarting the affected unit and revoking
the old token.

## Install and enable

Run on the target host. Pass the full config path because sudo resets HOME.

```bash
cd /home/your-user/devel/markets
sudo .venv/bin/python src/clients/slack_bot/deploy/install_units.py \
  --config /home/your-user/.config/markets-bot/service.toml --dry-run
sudo .venv/bin/python src/clients/slack_bot/deploy/install_units.py \
  --config /home/your-user/.config/markets-bot/service.toml
sudo systemctl daemon-reload
sudo systemctl enable --now opencode.service markets-bot.service
```

The installer writes markets-bot.service and opencode.service under
/etc/systemd/system. It also links /usr/local/bin/gh to the repository
gh-with-credentials.sh wrapper. That wrapper reads the GitHub token from
/run/credentials/opencode.service/github-token at call time, so agent shell
commands can use gh without a plaintext gh config. Pass --no-gh-wrapper to skip
the symlink.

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

On start, the runner recovers the active job, one that is running or waiting,
from the SQLite job store. Its OpenCode session is reattached when the adapter
reference is still valid. A missing or unknown session is marked orphaned and
the Slack thread is updated. Queued jobs stay in the store. The worker starts
the oldest one on its next pass when no job is active.

To check a job after restart, run /markets job in #markets-bot and inspect the
job thread. Restarting opencode.service interrupts active OpenCode sessions.

## Worktree cleanup

Successful jobs remove their worktrees. Failed, cancelled and orphaned
worktrees stay on disk for inspection. Set `worktree_retention_days` in
config.toml to change the default retention of 7 days.

An allowlisted user can run `/markets cleanup` in Slack to remove worktrees for
failed, cancelled or orphaned jobs finished at least the retention period ago.
The worker also runs the same cleanup on startup and hourly. The command
returns an ephemeral summary with removed, skipped and failed job ids.

Cleanup removes the worktree directory, the local git branch and the recorded
OpenCode session for each eligible job. It keeps job records, remote branches,
error diagnostics and Slack history. Active, queued, succeeded, recent and
unmanaged worktrees are skipped. A failed removal is logged in the markets-bot
journal and cleanup continues for other eligible jobs.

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

Run from the repository root on the target host:

```bash
cd /home/your-user/devel/markets
git switch develop
git pull --ff-only origin develop
make install
sudo systemctl restart markets-bot.service
journalctl -u markets-bot.service -n 30 --no-pager
```

Restart opencode.service only when the OpenCode CLI or its configuration
changed. The SQLite job store at
/home/your-user/.local/state/markets-bot/jobs.sqlite3 survives restarts. Back it
up before an upgrade when active jobs matter.

Re-run install_units.py after changing service.toml, then run
systemctl daemon-reload and restart the services.

## Uninstall

```bash
sudo systemctl disable --now markets-bot.service opencode.service
sudo rm -f /etc/systemd/system/markets-bot.service /etc/systemd/system/opencode.service
sudo rm -f /usr/local/bin/gh
sudo systemctl daemon-reload
sudo rm -rf /etc/markets-bot
```

Use the configured credential_dir if it differs from /etc/markets-bot.

## Verification

```bash
systemctl is-enabled markets-bot.service opencode.service
systemctl is-active markets-bot.service opencode.service
journalctl -u markets-bot.service -n 20 --no-pager
```

Expected: both enabled and active; the bot log shows the Slack Bolt app running.

Send `/markets health` in Slack. Expected: an ephemeral report with
*Markets bot health: ok* and ok lines for Bot, Worker, Job store, OpenCode and
Credentials. The check is read-only and does not create an OpenCode session.

To test failure recovery, read the main PID and terminate it, then check that
systemd restarts the service:

```bash
systemctl show markets-bot.service -p MainPID
sudo kill -9 <MainPID>
systemctl is-active markets-bot.service
systemctl show markets-bot.service -p NRestarts
```
