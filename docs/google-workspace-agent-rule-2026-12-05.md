# Google's rule for AI agents and MyAgent's Gmail access (read 2026-12-05)

No code changed. This records what Google announced, how it bears on MyAgent, and what to re-read
before 1 February 2027.

## Where this comes from

Google's pages and two news articles were read on 2026-12-05 through a fetch agent's reports, not
directly, and part of Google's setup guide came through as a summary. Treat the figures as
indicative and re-read the sources before acting on them.

## The rule

Announced 24 November 2026; enforcement from 1 February 2027; billing from 1 April 2027.

- A tool that "is or is driven by an AI Agent" must reach Google Workspace data through Google's
  own Workspace MCP servers or its CLI, not the REST APIs. An AI agent is defined as a
  goal-oriented AI system or workflow that performs "actions or tasks on your behalf in a
  supervised or autonomous manner".
- The stated consequence for an external agent that still calls REST directly: it is "limited to
  Standard Tier quotas, regardless of the tier selected". The one Standard figure found is 5,000
  requests per day per project per product, given for the MCP servers; the Gmail REST number was
  not on the pages read.
- Billing applies to projects that enrol in the paid Scaled tier. Staying on Standard costs
  nothing.
- Data rules (the AI Tools Addendum): no model training on user data; derived data such as
  embeddings or memory indexes is not kept more than 30 days; nothing is kept after the tool is
  disconnected. Sending mail text to a model provider for the task in hand is not prohibited.
- Google's Gmail MCP server offers search, read, labels, trash / untrash, spam, drafts, filters,
  send, reply and forward. No attachment download is listed. Sending can require the user's
  confirmation.

## How it bears on MyAgent

MyAgent calls the Gmail REST API directly with its own OAuth client and the `gmail.modify` scope
(`myagent/gmail_mixin.py`). A MyAgent run fits the definition of an AI agent.

- By what is published, Gmail access keeps working after 1 February with a quota cap, not a
  block. The usual volume (mail summaries, a few hundred calls a run) is far below 5,000 a day, if
  that figure applies to REST as well.
- `UnreadSummary.py` uses no model, so it probably sits outside the definition. That is a reading,
  not Google's wording.
- Moving to Google's MCP server would lose `gmail_get_attachment` (no attachment tool is listed)
  and could add a second confirmation on a send, beside MyAgent's own.
- Proton (IMAP through Bridge) and Outlook (Microsoft Graph) are not affected by a Google rule.
- MyAgent already has an MCP client (`myagent/mcp_mixin.py`), so Google's Gmail server could be
  added beside the REST path, which would stay for attachments.

## Not settled

- Whether the rule reaches consumer `@gmail.com` accounts. The terms are written around Workspace
  and say neither way. Google documents a "Quick setup for personal use" for its MCP servers, so
  personal accounts are at least supported there.
- What "technical enforcement" does beyond the quota cap, and how an agent behind an ordinary
  OAuth client is detected, other than a self-declared "Use this client for an AI-powered agent"
  setting on the client.
- Whether a self-built personal tool counts as "external". An internal-use exception exists, but
  it needs a Workspace organisation and is for non-agentic use.

## To do

Nothing was changed. Re-read Google's pages in January 2027, before the enforcement date.

## Sources

- https://workspaceupdates.googleblog.com/2026/11/mcp-servers-cli-standardized-usage-tiers-now-available.html
- https://workspace.google.com/terms/ai-tools
- https://developers.google.com/workspace/tools-safety
- https://developers.google.com/workspace/guides/configure-mcp-servers
- https://developers.google.com/workspace/guides/quota-pricing
- https://developers.google.com/workspace/gmail/api/reference/mcp.md.txt
- https://thenextweb.com/news/google-workspace-ai-agents-mcp-servers-rules
- https://dev.to/tariq_osmani/google-workspace-mcp-for-ai-agents-what-to-check-before-feb-1-2027-68g
