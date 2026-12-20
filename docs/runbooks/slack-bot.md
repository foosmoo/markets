# Slack bot service runbook

Part of [the runbooks](README.md).

Run the Slack bot as a systemd user service on the local workstation. The
service starts at boot with user lingering enabled, restarts after failure and
writes logs to journald.

The unit file lives at src/clients/slack_bot/deploy/markets-bot.service.

## Prerequisites

- The repository is at ~/devel/markets and make install has run there.
- The markets-bot config file exists at ~/.config/markets-bot/config.toml.
- The Slack and GitHub tokens exist in the OS keyring.
- The OpenCode service file exists at ~/.local/state/opencode/service.json.
- The user has an unlocked login keyring. If the host reboots without a desktop
  login, the keyring may stay locked and the bot cannot read its tokens.

## Install and enable

```bash
mkdir -p ~/.config/systemd/user
ln -sf ~/devel/markets/src/clients/slack_bot/deploy/markets-bot.service ~/.config/systemd/user/markets-bot.service
systemctl --user daemon-reload
loginctl enable-linger "$USER"
systemctl --user enable --now markets-bot.service
```

Check that lingering is enabled:

```bash
loginctl show-user "$USER" -p Linger
# Linger=yes
```

## Status and logs

```bash
systemctl --user status markets-bot.service --no-pager
journalctl --user -u markets-bot.service -n 50 --no-pager
journalctl --user -u markets-bot.service -f
```

The stdout job progress lines appear in the journal. Tokens are redacted.

## Restart and recovery

Restart after a config or code change:

```bash
systemctl --user restart markets-bot.service
```

On start, the runner recovers queued, running and waiting jobs from the SQLite
job store. An active OpenCode session is reattached when the adapter reference
is still valid. A missing or unknown session is marked orphaned and the Slack
thread is updated.

To check a job after a restart, run /markets job in #markets-bot and inspect the
job thread.

## Failure recovery

The unit uses Restart=on-failure with RestartSec=5. If the process exits with an
error, systemd starts it again. Check the service and journal after a failure:

```bash
systemctl --user is-active markets-bot.service
journalctl --user -u markets-bot.service -n 100 --no-pager
```

If repeated failures hit StartLimitBurst, fix the error and run:

```bash
systemctl --user reset-failed markets-bot.service
systemctl --user start markets-bot.service
```

## Upgrade

Run the upgrade from the repository root:

```bash
cd ~/devel/markets
git switch develop
git pull --ff-only origin develop
make install
systemctl --user restart markets-bot.service
journalctl --user -u markets-bot.service -n 30 --no-pager
```

The SQLite job store at ~/.local/state/markets-bot/jobs.sqlite3 survives the
restart. Back up that file before an upgrade when active jobs matter.

## Uninstall

```bash
systemctl --user disable --now markets-bot.service
rm ~/.config/systemd/user/markets-bot.service
systemctl --user daemon-reload
loginctl disable-linger "$USER"
```

## Verification

```bash
systemctl --user is-enabled markets-bot.service
systemctl --user is-active markets-bot.service
loginctl show-user "$USER" -p Linger
```

Expected: enabled, active and Linger=yes.

To test failure recovery, read the main PID and terminate it, then check that
systemd restarts the service:

```bash
systemctl --user show markets-bot.service -p MainPID
kill -9 <MainPID>
systemctl --user is-active markets-bot.service
systemctl --user show markets-bot.service -p NRestarts
```
