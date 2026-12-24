# An ask that is a click in a web console

The human should never have to work out whose settings, or which page. The Ask line and every step follow this order.

1. **The link first**, the deepest one you can construct: the installation, secret, repo setting or project page, never a site root or a settings home. For example `https://github.com/OWNER/REPO/settings/secrets/actions/new`, `https://github.com/settings/installations/<installation id>` (an organisation's is `https://github.com/organizations/<org>/settings/installations/<installation id>`), `https://pypi.org/manage/project/<project>/settings/publishing/`.
2. **Then the click path from a stable root, in parentheses**, in case the link fails, saying whose settings they are (the account, the organisation or the repo): `(github.com → avatar → Settings → Integrations: Applications → Installed GitHub Apps → Configure; the account's settings, not the repo's)`.
3. **Then the steps on that page**: the exact control, what to type or tick, which button to press.
4. **Look the IDs up before you write the recipe** (installation, project, secret names), in the docs, past issues and `gh api`. Hand over a page to search for only when the ID cannot be found, and say so.

A public vendor's console URL is not an "internal URL" in the sense of step 6; an internal host still is.

## The Browser prompt

**The rule, wherever the steps are written: steps a person does in a browser come with a Browser prompt**, a block they paste into a browsing agent (Claude in Chrome) that does the clicking while they watch. It holds for an issue of any kind, a comment, a pull request that asks its reader to do something, a chat reply, a published page and a note handed to another session. This section is the one place the rule is written; every other text points here.

`ol browser-prompt GOAL START STEP...` writes the block from the one template, so nobody drafts it by hand. It has, in this order:

1. **Goal**: the end state, not the clicks ("ada@example.org is a Viewer of example-app").
2. **Start at**: the deepest `https://` page, then the click path in case that page fails.
3. **The account** the page must show, checked before anything is changed.
4. **The steps**, one action each, with the exact values (never a secret).
5. **Done when**: what the page shows after a reload, read back to the person.
6. **The stop rules**: hand over for a password, a code, a security key, a payment or terms; wait for an OK before the button that cannot be undone or that gives access; never handle a token or key; change nothing else; say where it stopped.

A flow that produces a token keeps the value out of the browsing agent: the person copies it into their own secret store, and a tool moves it from there.

An invented example, as `ol browser-prompt` prints it:

````markdown
**Browser prompt:**

```text
Help me with one task in my own browser.
Goal: ada@example.org is a Viewer of the project example-app.
Start at: https://console.example.com/projects/example-app/members
(If that page fails: Projects → example-app → Members.)
First check that I am signed in as owner@example.org. If not, stop and tell me.
Do these steps in order, with exactly the values given:
1. Click "Add member".
2. Enter ada@example.org and choose the role Viewer.
3. Click "Save", after my OK.
Done when: ada@example.org is in the list of members, as Viewer, after a reload. Read me what the page shows.
Rules:
- Stop and hand over to me when the site asks for a password, a 2FA code, a security key, a payment, a CAPTCHA, or to accept terms. Wait until I say continue.
- Before a button that cannot be undone or that gives access (publish, delete, send, pay, authorize), read me what the page says and wait for my OK.
- Never type, paste, read out, copy or download a token, a key or a password. When a page shows one, stop: I copy it myself.
- Do only these steps. Do not create an account, buy anything, or change any other setting.
- When you finish or get stuck, say which step you reached and what the page shows.
```
````

**When no prompt is due, say so in one line**: `**Browser prompt:** none: <reason>` (one tap on a phone; a page the browsing agent may not open; a flow that is only signing in). A link to read, a quoted text, a table and documentation for other people need neither.

**Check a text before it goes out**: `ol browser-ask FILE --place reply|issue|comment|page|note|pr` (or on stdin) exits 1 when a prompt is owed. It is the detector the hooks and connectors call, and it asks only where it is sure; it misses some steps, so the rule stays yours to follow.
