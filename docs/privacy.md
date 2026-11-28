# Privacy Notice

This free, English-language Telegram bot is for people aged 13 or older. It provides Big Five self-reflection for entertainment and education, not diagnosis or clinical, career, or relationship advice.

## Data collected

After consent, the service stores the Telegram numeric user ID and optional Telegram language code, consent time, assessment type and version, answers, computed scores, and assessment timestamps. Required operational analytics store a keyed pseudonymous user reference, event name, time, and limited non-answer properties such as questionnaire ID. Sanitized error logs must never contain raw Telegram updates, answers, scores, exports, bot tokens, or webhook secrets.

## Purposes and retention

Data is used to operate and debug the bot and to improve it in aggregate. Unfinished assessments expire after 30 days without activity. Expiry closes the session and leaves any saved answers in storage. Cancelled assessments also retain saved answers. Use `/delete_me` to erase those records. Completed assessments remain until you delete the individual result or use `/delete_me`.

The retention job removes raw analytics older than 90 days. Operators must configure their platform to keep sanitized error logs for at most 30 days. Anonymous counters may be retained indefinitely.

## Access and deletion

`/export` downloads your stored account, assessments, and linkable analytics. If storage is unavailable or account deletion is pending, the bot asks you to retry the export. `/results` provides individual result deletion. `/delete_me` erases the account, answers, results, and linkable analytics in the bot's active storage. Anonymous counters, earlier Telegram messages, and downloaded copies remain. Operators who take database backups follow a rolling 30-day retention policy.

Declining a consent prompt applies to that prompt. If you already accepted the notice, you can inspect your existing data with `/export` or remove it with `/delete_me`.

## Processors and contact

Telegram processes messages under its own terms. Hosting and database providers vary by deployment. In remote mode, the bot stores data in the configured database without a local SQLite mirror. In shadow mode, that database is primary and the bot mirrors data to local SQLite. In authoritative mode, the bot saves new assessment data in local SQLite and synchronizes to the configured database. History and export may require both stores, and deletion covers both.

The live bot's `/privacy` response describes the configured storage mode and names the privacy contact for deployment-specific details, including providers and data region.

Before public launch, confirm the hosting and database providers and the database region for the deployment and publish those details in this notice.
