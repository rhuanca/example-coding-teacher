# Deploy

Runs the Coding Teacher (web app and Telegram bot, one process) as a
**systemd user service** named `rr-coding-teacher`, on `127.0.0.1:8001` only.
A Cloudflare Tunnel publishes it at your hostname, and Cloudflare Access lets
only your family's email addresses in. A timer backs the database up every night.

Real values (hostname, team domain, AUD tag) go in a private `DEPLOY.local.md`
(git ignores `*.local.md`). Secrets go only in `.env` on the server.

## First time on the server

Needs Linux with systemd, git and [uv](https://docs.astral.sh/uv/).

```bash
cd ~/src && git clone <repo> example-coding-teacher && cd example-coding-teacher
uv sync
uv run teacher init-db                      # creates teacher.db here
uv run teacher add-user dad --role parent   # asks for a password
uv run teacher add-user sam --role kid
cp env.example .env && chmod 600 .env && $EDITOR .env
```

`.env` is read by systemd: plain `KEY=value` lines, no `export`. Keep the
database at the default `teacher.db` in the project folder (do not set
`TEACHER_DB`): the deploy script and the backups use that path.

To move an existing database instead: stop the old app, copy its `teacher.db`
here (no `-wal`/`-shm` files needed after a clean stop), then deploy. The app
upgrades the schema on start, after `deploy.sh` has backed it up.

## Deploy

```bash
./deploy.sh
```

Idempotent: re-run it any time. It runs `uv sync`, backs up the database,
writes the units in `~/.config/systemd/user/`, enables boot-start (linger),
starts the app and the nightly backup timer. `TEACHER_PORT=8002 ./deploy.sh`
picks another port (then change the tunnel too).

Check that it listens on this machine only:

```bash
ss -tlnp | grep 8001     # must show 127.0.0.1:8001, never 0.0.0.0
```

## Manage

```bash
systemctl --user status  rr-coding-teacher      # running?
systemctl --user restart rr-coding-teacher
systemctl --user stop    rr-coding-teacher
journalctl  --user -u    rr-coding-teacher -f   # live logs
```

Change a password (in the project folder; no restart needed):

```bash
uv run teacher set-password sam
```

The first log lines say whether the Telegram bot and the Cloudflare Access
check are on.

## Update after code changes

```bash
git pull && ./deploy.sh
```

## Backups

Every night at 03:30 (or at the next boot, if the machine was off) a copy goes
to `~/backups/coding-teacher/teacher-YYYY-MM-DD.db`; the newest 14 are kept.
`deploy.sh` also makes one before each restart.

```bash
ls ~/backups/coding-teacher
systemctl --user list-timers rr-coding-teacher-backup.timer
uv run teacher backup --dir ~/backups/coding-teacher     # one now
```

The copies are on the same disk. Copying the folder somewhere else now and then
protects against losing the disk.

**Restore** a copy, in the project folder (pick the date from `ls`):

```bash
cd ~/src/example-coding-teacher
systemctl --user stop rr-coding-teacher
cp teacher.db teacher.db.before-restore
cp ~/backups/coding-teacher/teacher-2026-12-01.db teacher.db
rm -f teacher.db-wal teacher.db-shm
systemctl --user start rr-coding-teacher
```

## Start his progress again

`teacher reset` deletes every exercise, send, review, message from you and
mark on his path. The users and your settings stay. It copies the database
to `teacher-before-reset-<date-time>.db` first; the nightly pruning never
removes that copy.

```bash
cd ~/src/example-coding-teacher
systemctl --user stop rr-coding-teacher
uv run teacher reset --backup-dir ~/backups/coding-teacher          # shows what would go
uv run teacher reset --backup-dir ~/backups/coding-teacher --yes    # deletes
systemctl --user start rr-coding-teacher
```

To undo it, restore the `teacher-before-reset-…` copy as above.

## Uninstall

```bash
systemctl --user disable --now rr-coding-teacher rr-coding-teacher-backup.timer
rm ~/.config/systemd/user/rr-coding-teacher*.service ~/.config/systemd/user/rr-coding-teacher-backup.timer
systemctl --user daemon-reload
```

Left in place, remove by hand if wanted: the backups in `~/backups/coding-teacher`,
`.env` and `teacher.db` in the project folder, the journald cap
(`sudo rm /etc/systemd/journald.conf.d/rr-coding-teacher.conf`), and lingering
(`sudo loginctl disable-linger $USER`, only if no other service needs it).

## Reach it from outside (Cloudflare Tunnel + Access)

The app listens on `127.0.0.1:8001` only. An **outbound** Cloudflare Tunnel
publishes it at `https://<subdomain>.<your domain>`, so no port is open on the
router and a changing home IP never matters, and **Cloudflare Access**
authenticates at the edge. Cost: the domain. Tunnel and Access are free on the
Zero Trust Free plan.

Cloudflare terminates TLS, so it can see the traffic in plaintext (your son's
code, your messages). Tailscale is the alternative if that matters more than
browser sign-in.

There are no machine endpoints: the Telegram bot polls Telegram (outbound), so
nothing on the internet needs to call the app except your browsers. No service
token is needed.

Dashboard menu names shift; look for the equivalent. Do **Access first, tunnel
second**: the moment the tunnel has a public hostname, that hostname answers
from the internet, and Access is what keeps it yours.

### 1. Domain and Zero Trust

1. The domain is on Cloudflare (**Domains → Overview → Add a domain**) and
   *Active*. Pick the subdomain, such as `teacher`.
2. **Zero Trust** → first time, pick a team name and the **Free** plan, giving
   `<team>.cloudflareaccess.com`. Already set up if the menu lists Access
   controls / Networks; the team domain is under **Settings**.

### 2. Access application (before the tunnel)

1. **Access controls → Applications → Add an application → Self-hosted**.
2. **Destinations → Public hostnames:** the subdomain + your domain, path empty.
3. **Policies → Create new policy:** `family`, action **Allow**,
   *Include → Emails →* your address and your son's (whichever he signs in
   with). Everything else is denied.
4. **Login methods:** One-time PIN needs no setup (Cloudflare emails a code).
   For your son, a long session saves him typing codes: **Additional settings
   → Session duration** (for example 1 month).
5. Save (**Create**), reopen the application → **Additional settings → AUD
   tag** and copy the **Application Audience (AUD) Tag**. That chip is in the
   filter row; the "Tags" *section* is something else (App Launcher tags).

### 3. Tunnel

1. **Networks → Tunnels → Create a tunnel → Cloudflared**, name
   `coding-teacher`.
2. Run the install command it shows **on this server** (it installs
   `cloudflared` as a system service holding the tunnel token). Running it on
   the wrong machine is easy; see Troubleshooting for the clean removal.
3. Add a **public hostname**: your hostname → service `HTTP` →
   `127.0.0.1:8001`.
4. The tunnel page should show *Healthy* with one connector. If `cloudflared`
   is ever removed, the tunnel goes *Down* with no connectors — **Add a
   connector** re-issues the install command for the right host.

Treat the tunnel token like a password: it is enough to serve that hostname
from anywhere.

### 4. Tell the app

In `.env`, then `systemctl --user restart rr-coding-teacher`:

```bash
TEACHER_PUBLIC_URL=https://<your hostname>
# The team domain is bare: no https://, no leading dot, no slash.
TEACHER_ACCESS_TEAM_DOMAIN=<team>.cloudflareaccess.com
TEACHER_ACCESS_AUD=<the AUD tag>
```

Comments go on their own lines: systemd keeps a `# ...` after a value as part
of the value.

- `TEACHER_PUBLIC_URL` — the app answers only to this host name (and to
  127.0.0.1/localhost). It also adds "Open in web" buttons in Telegram.
- The Access pair (both lines; `TEACHER_PUBLIC_URL` alone does not turn the
  check on) — every page then requires the signed assertion Access adds
  after sign-in, so a request that somehow bypasses the edge is refused. The
  app downloads only Cloudflare's public keys; nothing secret leaves it.
- `TEACHER_INSECURE_COOKIES` must **not** be set on the server.

The app keeps its own password login behind Access: three locks in all
(Access, the Access check in the app, the password).

### 5. Verify (once)

1. From **off the home network** (phone on cellular): the hostname asks you to
   sign in, an address not in the policy is refused, and after signing in you
   see the app's login page.
2. On the server: `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8001/login`
   prints `403` — even from the machine itself, no page without Access.
3. The log shows `Cloudflare Access check: on`.
4. Restart the router (or `sudo systemctl restart cloudflared`) and confirm the
   hostname works with nothing edited — no DNS change, no port-forward.
5. `ss -tlnp | grep 8001` shows `127.0.0.1:8001` only.

### Troubleshooting

**Read the error's *shape* first — it says which layer refused you:**

| What you see | Who refused | Usual cause |
|---|---|---|
| Cloudflare login page | Cloudflare Access | Normal: sign in |
| *"That account does not have access"* | Access, identity | The signed-in email is not in the `family` policy; sign out at `https://<team>.cloudflareaccess.com/cdn-cgi/access/logout` |
| Plain text "Sign in through Cloudflare Access to use this site." | **the app** | Access let you through but the app could not verify the assertion: `TEACHER_ACCESS_TEAM_DOMAIN` or `TEACHER_ACCESS_AUD` is wrong |
| `Invalid host header` (400) | the app | `TEACHER_PUBLIC_URL` does not match the hostname in the browser |
| Cloudflare error 1033 | the tunnel | `cloudflared` is not running or not connected on this server |
| Cloudflare 502 | the tunnel → app | The app is not running, or not on port 8001 |

**The app log names the exact failure:**

```bash
journalctl --user -u rr-coding-teacher -n 30 --no-pager | grep -i "access token rejected"
```

`InvalidAudienceError` → AUD tag. `InvalidIssuerError` or
`PyJWKClientConnectionError` → team domain (wrong, or the keys could not be
downloaded; for 15 seconds after that every page is refused at once).
`UnicodeEncodeError` → a malformed team domain (a **leading dot** makes an empty
DNS label) or an invisible character from a copy-paste.

**`cloudflared` installed on the wrong machine** — remove it completely:

```bash
sudo cloudflared service uninstall
sudo apt-get purge -y cloudflared
sudo rm -f /usr/local/bin/cloudflared
sudo rm -rf /etc/cloudflared ~/.cloudflared
sudo rm -f /etc/apt/sources.list.d/cloudflared.list /usr/share/keyrings/cloudflare-public-v2.gpg
```

## No AI on his computer (checklist)

The app has no AI for him: his editor offers only the words he was taught
(Ctrl+Space, and you can switch it off on the Plan page), Run uses Python in
his browser, and "Words I know" is his documentation, so he needs no search
engine for Python. This checklist covers what the app cannot: the browser
and the computer around it.

Every policy name and value below was checked on 2026-12-09 against the
vendor's own list (sources at the end). Browsers add AI features often:
check the lists again every few months.

### 1. His own account

- [ ] He has his **own login** on the computer, a **standard account, not an
  administrator**. Then he cannot install another editor (VS Code and others
  come with AI), change browser policies, or remove them.
- [ ] Only the browser you set up below is on his account. Browser policies
  apply to one browser: a second browser would have its own AI.
- [ ] If the computer has a built-in assistant (Copilot on Windows, Apple
  Intelligence on a Mac), switch it off in the system settings for his account.

### 2. Google Chrome

Create `/etc/opt/chrome/policies/managed/no-ai.json` (Linux; needs sudo, and
he must not be able to write to that folder). On Windows the same names go as
values under `HKEY_LOCAL_MACHINE\SOFTWARE\Policies\Google\Chrome`.

```json
{
  "GenAiDefaultSettings": 2,
  "AIModeSettings": 1,
  "ThirdPartyAiChatSettings": 1,
  "SearchContentSharingSettings": 1,
  "SmartTabSharingSettings": 1,
  "GeminiSettings": 1,
  "GeminiActOnWebSettings": 1,
  "HelpMeWriteSettings": 2,
  "TabCompareSettings": 2,
  "DevToolsGenAiSettings": 2,
  "CreateThemesSettings": 2,
  "AutofillGenAiSettings": 2,
  "VoiceTypingSettings": 2,
  "TryOnYouSettings": 2,
  "GenAILocalFoundationalModelSettings": 1,
  "ExtensionInstallBlocklist": ["*"],
  "URLBlocklist": ["chatgpt.com", "openai.com", "gemini.google.com", "claude.ai",
                   "copilot.microsoft.com", "perplexity.ai", "chat.deepseek.com",
                   "poe.com", "character.ai"]
}
```

What the numbers mean (from Google's list):
- `GenAiDefaultSettings` 2 = "Do not allow GenAI features": the default for
  every covered generative AI feature. The other lines switch the main
  features off by name as well, in case a new feature is not covered.
- The `…Settings` policies with values 0/1/2 use **2 = do not allow**; those
  with only 0/1 (`AIModeSettings`, `ThirdPartyAiChatSettings`,
  `SearchContentSharingSettings`, `SmartTabSharingSettings`, `GeminiSettings`,
  `GeminiActOnWebSettings`) use **1 = do not allow**.
  `GenAILocalFoundationalModelSettings` 1 = "Do not download model".
- `ExtensionInstallBlocklist` `["*"]` blocks all extensions (AI helpers
  often come as extensions). `URLBlocklist` blocks AI chat sites: a start,
  not a complete list. Add sites when you meet them.

Check:
- [ ] Restart Chrome, open `chrome://policy`, press **Reload policies**, and
  see each policy with Status **OK**. On Linux, `GeminiSettings` shows as not
  supported (Google lists it for Windows, Mac and ChromeOS only); a policy
  newer than his Chrome shows as unknown. Both are harmless.
- [ ] Logged in as him: no Gemini button, no AI Mode in the address bar,
  and `chatgpt.com` is blocked.

### 3. Firefox

Create `/etc/firefox/policies/policies.json` (Linux; needs sudo). On Windows
it goes in a `distribution` folder next to `firefox.exe`; on a Mac Mozilla
asks for a configuration profile instead. A **Flatpak** Firefox cannot read
`/etc/firefox/policies`: it needs the folder described in Mozilla's guide
(link below). Whatever the install, `about:policies` shows whether the file
was read.

```json
{
  "policies": {
    "AIControls": {
      "Default": { "Value": "blocked", "Locked": true }
    },
    "GenerativeAI": {
      "Enabled": false, "Chatbot": false, "LinkPreviews": false,
      "TabGroups": false, "Locked": true
    },
    "ExtensionSettings": {
      "*": { "installation_mode": "blocked" }
    },
    "WebsiteFilter": {
      "Block": ["*://*.chatgpt.com/*", "*://*.openai.com/*",
                "*://gemini.google.com/*", "*://*.claude.ai/*",
                "*://copilot.microsoft.com/*", "*://*.perplexity.ai/*",
                "*://chat.deepseek.com/*", "*://*.poe.com/*",
                "*://*.character.ai/*"]
    }
  }
}
```

- `AIControls` (Firefox 149.0.2 and later): `Default` blocked switches off
  every AI feature it lists (sidebar chatbot, Smart Window, link preview key
  points, smart tab groups, PDF alt text, speech recognition, translations)
  and removes on-device models already downloaded. `Locked` stops him from
  switching them back on. Translations are blocked too; to allow them, add
  `"Translations": { "Value": "available", "Locked": true }`.
- `GenerativeAI` does the same on older Firefox (144 and later, ESR 140.4).
  Keeping both covers either version.
- `ExtensionSettings` `"*"` blocked: no extensions. `WebsiteFilter`: the same
  starter list of AI sites.

Check:
- [ ] Restart Firefox, open `about:policies`: each policy listed as active,
  no errors.
- [ ] Logged in as him: no chatbot in the sidebar, and `chatgpt.com` is
  blocked.

### 4. Microsoft Edge

Use Chrome or Firefox for his practice instead. Microsoft's list says most
Copilot policies (`CopilotPageContext`, `EdgeEntraCopilotPageContext`,
`ComposeInlineEnabled`) do **not** apply to a profile signed in with a
personal Microsoft account, so this checklist cannot promise an Edge without
AI. If Edge stays on his account, at least set, under
`SOFTWARE\Policies\Microsoft\Edge` (REG_DWORD):
`GenAILocalFoundationalModelSettings` = 1 (no local AI model; this one does
apply to personal accounts), `HubsSidebarEnabled` = 0, `AIGenThemesEnabled` = 0,
and check them at `edge://policy`.

### 5. What this does not cover

- Search engines show AI answers on their own pages (for example AI
  Overviews on google.com); no browser policy above turns those off. For
  Python he needs no search: "Words I know", your messages, and
  [docs.python.org](https://docs.python.org/3/) if you allow it.
- A phone or tablet, another computer, or a friend's account.
- A blocked site list is never complete. The account and the policies keep
  AI out of reach; your conversations with him do the rest.

Sources (read 2026-12-09):
- Chrome: Google's policy list,
  `https://chromeenterprise.google/static/json/policy_templates_en-US.json`
  (group "GenerativeAI"); file locations,
  `https://support.google.com/chrome/a/answer/9027408` (Linux) and
  `https://support.google.com/chrome/a/answer/9131254` (Windows).
- Firefox: `https://firefox-admin-docs.mozilla.org/reference/policies/`
  (`aicontrols`, `generativeai`, `extensionsettings`, `websitefilter`) and
  `https://firefox-admin-docs.mozilla.org/guides/policies-configuration/`
  (where policies.json goes, and `about:policies`).
- Edge: `https://learn.microsoft.com/en-us/deployedge/microsoft-edge-policies`
  and the pages of the policies named above.
