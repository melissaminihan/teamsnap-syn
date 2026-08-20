# TeamSnap → Google Calendar Sync

Pulls games from a TeamSnap team schedule and keeps them in sync on a Google
Calendar — creates new games, updates ones that change time/location, and
removes ones that get cancelled. Runs automatically every 30 minutes via
GitHub Actions, for free.

## One-time setup (about 15 minutes)

### 1. Create the GitHub repo
1. Go to https://github.com/new, create a repo (private is fine, e.g. `teamsnap-sync`).
2. Upload all the files in this folder, preserving the `.github/workflows/sync.yml` path.
   Easiest way: on the repo page, click **Add file → Upload files**, drag in
   everything (make sure the `.github` folder comes along — you may need to
   drag the whole unzipped folder in Finder/Explorer, or use `git push` if
   you're comfortable with git).

### 2. Create a Google service account
This lets the script write to your calendar without you having to log in
each time.

1. Go to https://console.cloud.google.com/ and create a new project (or use
   an existing one) — name doesn't matter, e.g. "teamsnap-sync".
2. In the search bar, search **Google Calendar API** → click **Enable**.
3. Go to **APIs & Services → Credentials → Create Credentials → Service account**.
4. Give it any name (e.g. `teamsnap-sync-bot`), click through the defaults, **Done**.
5. Click into the new service account → **Keys** tab → **Add Key → Create new key → JSON**.
   This downloads a `.json` file — keep it safe, you'll paste its contents
   into GitHub in step 4 below.
6. Copy the service account's **email address** (looks like
   `teamsnap-sync-bot@your-project.iam.gserviceaccount.com`) — you'll need it next.

### 3. Share your Google Calendar with the service account
1. Open Google Calendar → find **Minihan Family Calendar** in the left sidebar →
   click the **⋮** → **Settings and sharing**.
2. Under **Share with specific people**, click **Add people**.
3. Paste the service account email from step 2.6.
4. Set permission to **Make changes to events**.
5. Save.

### 4. Add secrets to your GitHub repo
In your new repo: **Settings → Secrets and variables → Actions → New repository secret**.
Add these three:

| Secret name | Value |
|---|---|
| `TEAMSNAP_ICS_URL` | `https://ical-cdn.teamsnap.com/team_schedule/b43f049a-78f5-4aab-a5ea-3af67c0d9c5c.ics` |
| `GOOGLE_CALENDAR_ID` | `c_f65e1aee4f365f300369b145108e974ce1efc0db0b24653dfc0e0f17bf9c0bdb@group.calendar.google.com` |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Paste the **entire contents** of the `.json` key file from step 2.5 |

### 5. Turn it on
Go to the **Actions** tab in your repo → you should see "Sync TeamSnap to
Google Calendar" → click **Enable workflow** if prompted → click **Run
workflow** to test it manually the first time.

If it succeeds, check your Minihan Family Calendar — the games should appear
within a minute. From then on, it runs automatically every 30 minutes.

## How it works
- Each TeamSnap event gets tagged on the Google Calendar side with a hidden
  "teamsnap_uid" so the script always knows which calendar event corresponds
  to which TeamSnap game, even across renames.
- If a game's time, location, or title changes in TeamSnap, the matching
  calendar event is updated in place (not duplicated).
- If a game is cancelled or removed in TeamSnap, the matching calendar event
  is deleted.
- Only events created by this script are ever touched — nothing else on your
  family calendar is affected.

## Adjusting the sync frequency
Edit the `cron` line in `.github/workflows/sync.yml`. `*/30 * * * *` means
every 30 minutes. `*/15 * * * *` for every 15 minutes, `0 * * * *` for once
an hour, etc. GitHub Actions free tier easily covers running this every 15–30
minutes for a personal calendar.

## Running it locally to test (optional)
```bash
pip install -r requirements.txt
export TEAMSNAP_ICS_URL="https://ical-cdn.teamsnap.com/team_schedule/b43f049a-78f5-4aab-a5ea-3af67c0d9c5c.ics"
export GOOGLE_CALENDAR_ID="c_f65e1aee4f365f300369b145108e974ce1efc0db0b24653dfc0e0f17bf9c0bdb@group.calendar.google.com"
export GOOGLE_SERVICE_ACCOUNT_JSON="$(cat /path/to/your-key.json)"
python sync_teamsnap.py
```
