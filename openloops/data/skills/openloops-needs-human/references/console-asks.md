# An ask that is a click in a web console

The human should never have to work out whose settings, or which page. The Ask line and every step follow this order.

1. **The link first**, the deepest one you can construct: the installation, secret, repo setting or project page, never a site root or a settings home. For example `https://github.com/OWNER/REPO/settings/secrets/actions/new`, `https://github.com/settings/installations/<installation id>` (an organisation's is `https://github.com/organizations/<org>/settings/installations/<installation id>`), `https://pypi.org/manage/project/<project>/settings/publishing/`.
2. **Then the click path from a stable root, in parentheses**, in case the link fails, saying whose settings they are (the account, the organisation or the repo): `(github.com → avatar → Settings → Integrations: Applications → Installed GitHub Apps → Configure; the account's settings, not the repo's)`.
3. **Then the steps on that page**: the exact control, what to type or tick, which button to press.
4. **Look the IDs up before you write the recipe** (installation, project, secret names), in the docs, past issues and `gh api`. Hand over a page to search for only when the ID cannot be found, and say so.

A public vendor's console URL is not an "internal URL" in the sense of step 6; an internal host still is.

## The Browser prompt

`**Browser prompt:**` is a fenced block the human pastes into a browsing agent. It gives the URL, the exact field values (never a secret) and the button to press, and says to stop and wait whenever the site asks for a password, a 2FA code, a security key or a payment. A browsing agent should not type secrets or create accounts, so a flow that produces a token keeps the value out of the browser: the human copies it into their own secret store, and a tool moves it from there.
