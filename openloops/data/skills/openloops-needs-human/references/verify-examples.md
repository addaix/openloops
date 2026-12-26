# Worked verify predicates (step 5)

One example per ask shape, from the openloops-needs-human skill. Run yours before you write it down.

```bash
# A secret now exists on the repo
gh secret list --repo OWNER/REPO --json name -q '.[].name' | grep -qx PYPI_PASSWORD

# A pull request is merged
[ "$(gh pr view 42 --repo OWNER/REPO --json state -q .state)" = MERGED ]

# A version is published to PyPI
curl -fsS https://pypi.org/pypi/PACKAGE/json \
  | python3 -c 'import json,sys; sys.exit(0 if "1.2.3" in json.load(sys.stdin)["releases"] else 1)'

# A DNS record resolves
[ -n "$(dig +short sub.example.com)" ]

# An access grant landed — a deploy key on the repo
[ "$(gh api repos/OWNER/REPO/keys --jq length)" -gt 0 ]
```

**When no predicate is possible, say so in the field.** Some asks leave no observable
artifact: a decision between two designs, a purchase with no public receipt, an approval
given in conversation. Write it out.

```markdown
**Verify:** none possible — a judgement call with no observable artifact. Close by hand once decided.
```

A comment is not such an artifact: agents comment under the owner's login, so a check that looks for the owner's answer in the comments passes on an agent's.

**A predicate must be a pure read.** `ol owed` runs it every time anyone asks what is
owed, so a predicate that deploys, merges, posts or pushes (`gh workflow run`,
`gh pr merge`, `curl -X POST`, `git push`...) turns a question into an action: five
`ol owed` calls once started five deploys. `ol owed` refuses to run commands that look
like that and shows `unverified: predicate not read-only`; write the check as a
read that tests a value (`gh pr view 7 -R o/r --json state -q .state | grep -qx MERGED`) or say none is possible.

**Never invent one.** A predicate that passes trivially is worse than an absent one: it
closes a live obligation silently, and the count is the whole product.

**Prose is not a predicate.** Only the command in the `**Verify:**` field is ever run.
A code span anywhere else in the body — in `**Ask:**`, in the `What I found` block, in a
comment — is illustration, and running it would execute a command nobody meant as a
check. Whatever reads this issue back must take the `**Verify:**` field and nothing else;
so must you, if you are ever the one reading it.

