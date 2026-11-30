# Local Chromium/CDP security and setup notes

## Security model

- The Chromium service binds CDP to `127.0.0.1` only. Do not change this to `0.0.0.0`.
- Use the dedicated `~/.config/flybrain-chromium` profile created by the service. Do not point automation at your personal browser profile.
- Treat the CDP endpoint as privileged: any process that can reach it can control the browser and read its active pages.
- Termux Chromium currently requires `--no-sandbox` in this environment. This reduces Chromium's renderer isolation. Keep the browser bound to loopback, use a separate profile, avoid opening untrusted files/downloads, and stop the service when it is not needed.
- Do not store passwords, session cookies, API keys, or 2FA codes in repository files, shell history, screenshots, or logs.
- Do not expose CDP through port forwarding, public tunnels, or a LAN bind address.

## Install Tier 1 (CDP only)

From the repository root in Termux:

```bash
pkg update
pkg install git
git clone -b flybrain-hermes-safe-cdp https://github.com/ramysaid721-sudo/termux-agent-browser.git
cd termux-agent-browser

# Read-only plan. Review the dependency transaction before installing.
bash scripts/setup-chromium.sh plan

# Explicitly request installation; the script shows an APT simulation and asks for INSTALL.
bash scripts/setup-chromium.sh install
```

The default script action is a read-only plan. If X11 is absent, the explicit install action first asks for `INSTALL_X11` before installing only the repository metadata package and refreshing APT. It then stops. Rerun the read-only plan to inspect the actual Chromium transaction, then rerun install and type `INSTALL` before Chromium and termux-services are installed. The service runs under a dedicated runsvdir root, so it does not start unrelated Termux services.

Verify:

```bash
curl --fail --silent http://127.0.0.1:9222/json/version | python -m json.tool
bash scripts/setup-chromium.sh status
```

Stop the browser when finished:

```bash
bash scripts/setup-chromium.sh stop
```

## Tier 2 (agent-browser CLI)

Only attempt this after Tier 1 works and the device has adequate free memory and storage:

```bash
pkg install rust git
bash scripts/build-agent-browser.sh
agent-browser --version
```

The build script checks whether the Android patch applies. It aborts on an unknown patch conflict instead of silently continuing.

## Hermes integration

If using Hermes Agent in the same Termux environment, configure:

```yaml
browser:
  cdp_url: http://127.0.0.1:9222
  cloud_provider: local
```

The CDP endpoint is local to the phone. A ChatGPT session or another cloud agent cannot reach the phone's `127.0.0.1` automatically; a separately designed, authenticated outbound bridge would be required. Do not expose the CDP port publicly as a workaround.

## Limitations

This setup provides a local browser automation backend, not a complete autonomous agent by itself. It does not guarantee compatibility with every site, bypass CAPTCHAs, or override website access controls. LinkedIn changes should be reviewed and confirmed by the account owner.
