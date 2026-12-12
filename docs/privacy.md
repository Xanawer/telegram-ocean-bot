# Privacy Notice

## Browser assessments

The Big Five and Interpersonal Style tests are for people aged 13 or older.
The browser requests the page, fonts, artwork, scripts and public questionnaires
from the host. Railway serves the pilot from Amsterdam, Netherlands.
The page computes scores in the browser.
It sends no questionnaire answers, scores or assessment analytics to the server.

After consent, answers and timestamps are stored in the current browser profile for
this site. Anyone with access to that profile can view the results. The page
removes an unfinished test on the first visit after 30 days of inactivity. Under
**My results**, discard an unfinished test, download a completed result with its
answers as JSON, or delete a completed result. Clearing the site's data removes
all local records. When the original test version is unavailable, you can still
download or remove its saved answers. Downloads remain on the device. Browser privacy settings
can limit storage or clear it sooner.

The webpage has no Telegram sign-in. Browser and Telegram records are separate.
Deleting data in one leaves the other unchanged.

## Telegram assessments

This free, English-language Telegram bot is for people aged 13 or older. It offers Big Five and Interpersonal Style questionnaires for self-reflection. The results are unsuitable for diagnosis or clinical, career or relationship decisions.

### Data collected

After consent, the service stores the Telegram numeric user ID and optional Telegram language code, consent time, assessment type and version, answers, computed scores, and assessment timestamps. Required operational analytics store a keyed pseudonymous user reference, event name, time, and limited non-answer properties such as questionnaire ID. Sanitized error logs must never contain raw Telegram updates, answers, scores, exports, bot tokens, or webhook secrets.

### Purposes and retention

Data is used to operate and debug the bot and to improve it in aggregate. Unfinished assessments expire after 30 days without activity. Expiry closes the session and leaves any saved answers in storage. Cancelled assessments also retain saved answers. After ending a test, select **Delete this cancelled test** and confirm to remove that test and its answers. Use `/delete_me` to erase all records, including expired tests. Completed assessments remain until you delete the individual result or use `/delete_me`.

The retention job removes raw analytics older than 90 days. Operators must configure their platform to keep sanitized error logs for at most 30 days. Anonymous counters may be retained indefinitely.

### Access and deletion

`/export` downloads your stored account, assessments, and linkable analytics. If storage is unavailable or account deletion is pending, the bot asks you to retry the export. `/results` provides individual result deletion. `/delete_me` erases the account, answers, results, and linkable analytics in the bot's active storage. Anonymous counters, earlier Telegram messages, and downloaded copies remain. Operators who take database backups follow a rolling 30-day retention policy.

Declining a consent prompt applies to that prompt. If you already accepted the notice, you can inspect your existing data with `/export` or remove it with `/delete_me`.

### Processors and contact

Telegram processes messages under its own terms. The
[OCEAN bot](https://t.me/ocean_trident_personality_bot) stores records in a
SQLite database on Railway in Amsterdam, Netherlands. Exports and deletions
cover this active database. The previous Supabase database in Mumbai, India
is offline. No new answers are sent to it. Older records stored only there
cannot be retrieved or deleted through the bot while it remains offline.

Use `/privacy` in Telegram for the contact who handles privacy questions and
requests about historical records.
