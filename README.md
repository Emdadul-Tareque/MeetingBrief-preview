# MeetingBrief Share Preview on Render

Deploy all files in this folder together using its Dockerfile. If Dockerfile is at the repository root, leave Render Root Directory empty. If it is inside share-preview, set Root Directory to share-preview.

Keep your existing SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, and PUBLIC_ORIGIN settings. Set GOOGLE_TASKS_CLIENT_ID to your Google Web OAuth Client ID. Add the Render HTTPS origin to the OAuth client's authorized JavaScript origins. Do not supply a client secret.

After the deploy becomes Live, open /healthz on the Render service. The google_tasks_oauth field reports configured, missing, or invalid without displaying the client ID. Configured verifies the format and presence of the setting. Open an active share link and click Add to Google Tasks to verify Google sign-in and permission.

There are no new Supabase migrations for this package.

## Reuse the recipient's Google Tasks connection

1. Run the ZIP's google-tasks-sessions.sql in the same Supabase project.
2. In your existing Web OAuth client add this Authorized redirect URI, replacing the hostname with your Render service:
   https://meetingbrief-preview.onrender.com/google-tasks/callback
3. Keep GOOGLE_TASKS_CLIENT_ID and add three private Render environment variables:
   - GOOGLE_TASKS_CLIENT_SECRET: the Web OAuth client's secret.
   - TASKS_SUPABASE_SERVICE_ROLE_KEY: your Supabase project's legacy service_role key. It is server-only.
   - TASKS_SESSION_ENCRYPTION_KEY: generate a Fernet key locally with the commands below.
4. Deploy the updated share-preview directory. Open /healthz and check that google_tasks_session is configured. This checks config presence and key format; verify an actual grant with a test user.

```sh
python -m pip install cryptography
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

A recipient clicks Add to Google Tasks to connect, then clicks it again after returning to save the first task. Following tasks and other Render share links reuse the same browser connection. Disconnect removes the stored connection and clears the browser cookie. Testing-mode refresh tokens generally expire after 7 days. No OAuth values should be committed to GitHub.

## Open Editorial links in GitHub Pages

Set Render's VIEWER_URL to the full GitHub Pages viewer address, for example
https://emdadul-tareque.github.io/MeetingBrief-viewer/share-viewer.html.
Keep viewer-config.json alongside that page. Deploy the updated share-preview
files. Existing Editorial URLs keep their WhatsApp covers and open the GitHub
viewer, which fetches the notes using the share code in the fragment.

If VIEWER_URL is omitted, the Render reader opens directly. Append ?view=render
to an Editorial link to use the Render reader and its saved Google Tasks
connection. Google Tasks connections are scoped to their original host.
A sleeping Render instance must still respond before the handoff can start.

## Google Tasks from GitHub Pages

With persistent Google Tasks already configured on Render, deploy the updated
share-preview files. Keep Render's VIEWER_URL set to the full GitHub Pages
share-viewer.html address. Deploy the updated viewer/ files to GitHub Pages and
add the following field to its existing viewer-config.json:

```json
"googleTasksBridgeOrigin": "https://meetingbrief-preview.onrender.com"
```

Keep the other settings and use your own Render origin if different. A recipient
clicks Add to Google Tasks on GitHub Pages, confirms the task on Render and
returns to the notes after the save. The first confirmation opens Google consent
if needed; later saves reuse the existing first-party Render session. No new SQL
or OAuth settings are needed if the 2.10.23 Render connection is already working.
