# MeetingBrief Share Preview on Render

Deploy all files in this folder together using its Dockerfile. If Dockerfile is at the repository root, leave Render Root Directory empty. If it is inside share-preview, set Root Directory to share-preview.

Keep your existing SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, and PUBLIC_ORIGIN settings. Set GOOGLE_TASKS_CLIENT_ID to your Google Web OAuth Client ID. Add the Render HTTPS origin to the OAuth client's authorized JavaScript origins. Do not supply a client secret.

After the deploy becomes Live, open /healthz on the Render service. The google_tasks_oauth field reports configured, missing, or invalid without displaying the client ID. Configured verifies the format and presence of the setting. Open an active share link and click Add to Google Tasks to verify Google sign-in and permission.

There are no new Supabase migrations for this package.
