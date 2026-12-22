# Where to file, and the duplicate check (steps 2 and 3)

The full text of steps 2 and 3 of the openloops-needs-human skill.

## 2. Decide where you are allowed to file it

Filing a `manual-task` issue means **applying a label**, and anything below `TRIAGE`
cannot. Ask GitHub rather than guessing:

```bash
case "$(gh repo view OWNER/REPO --json viewerPermission -q .viewerPermission)" in
  ADMIN|MAINTAIN|WRITE|TRIAGE) echo "can label — file here" ;;
  *)                           echo "cannot label — use the fallback" ;;
esac
```

Four cases, and the rule is the same one each time: **the obligation must be recorded
somewhere the human will actually query, and never posted into a tracker that is
somebody else's channel.**

| The affected repo | What you do |
|---|---|
| it is **public**, and the ask is a chore for the owner as the project's operator (a token, an account, billing, a machine, a personal setup step) | **File in the fallback repo** (below), with the `**Affected repo:**` line and the repo at the start of the title. A chore never goes in a public tracker, even in a repo you may label. A design decision that public contributors should weigh in on is not a chore. |
| the human owns it, or you have `TRIAGE` or better | **File it there.** That is where someone working on this repo will find it. |
| you can only read it, or it has no GitHub remote at all | **File in the fallback repo** (below), with an `**Affected repo:**` line naming the real one, and the affected repo at the start of the title. |
| it belongs to a client, a customer, or another team | **Post nothing in their tracker** — create neither the issue nor the label. File in the fallback repo, then show the human the draft you *would* post in theirs, and post it only once they say so. |

**The fallback repo is one the human nominates, once.** It is where cross-cutting asks go
that have no home of their own: a repo they own, ideally private (so machine-level detail
is safe there), that already carries the `manual-task` label. If you do not know which
repo that is, **ask** — one question now beats an obligation filed where nobody looks.
When you file there, name the affected repo and the reason in the body, otherwise the ask
is untraceable:

```markdown
**Affected repo:** `OWNER/REPO` — filed here because this account has READ on it and
cannot apply `manual-task` there.
```

and start the title with the affected repo, so the fallback repo's issue list stays
readable: `OWNER/REPO: grant push so the CI fix can be merged`.

Apart from a chore on a public repo, the fallback is a fallback, not a default. A blocker with a repo you *can* write to,
filed in the fallback, is a blocker nobody finds when they are working on that repo.

**If the label does not exist yet**, create it — but only in a repo the check above said
you can label:

```bash
[ -n "$(gh label list --repo OWNER/REPO --search manual-task --json name -q '.[].name')" ] \
  || gh label create manual-task --repo OWNER/REPO --color d93f0b \
       --description "Requires the repo owner at the keyboard — agent cannot proceed on its own."
```

Keep the name exactly as above. The label is the query surface — it is what
`gh search issues --label manual-task` and `ol owed` both key on — and a variant spelling
is invisible to both.

## 3. Check you are not filing a duplicate

```bash
gh issue list --repo OWNER/REPO --label manual-task --state open --json number,title,url
# and when the ask goes to the fallback:
gh issue list --repo FALLBACK/REPO --state open --search 'in:title "OWNER/REPO"' --json number,title,url
```

Two asks are the same when **one action discharges both**. A near-miss in the same area is
not a duplicate — file a new issue.

**If one matches, you comment on it instead of opening a second issue.** A comment is
published in the same place as a body, so it takes the same fields, the same marker line
and the same egress check. Keep going through steps 4–6, then swap the last command in
step 7 for the comment form shown there. Say what is *newly* blocked rather than
restating the issue:

```markdown
**Ask:** <unchanged; if it changed, say so here in a line: the body now holds the new one>

**Blocks:** <now also blocks X, or: unchanged>.

<details>
<summary>What I found</summary>

<what changed since the issue was filed>
</details>

<!-- needs-human -->
```

**If the ask itself changed** (a new command, a new target), first edit the issue's title and
body to the current ask and `**Verify:**` line ("Refreshing an issue that is already filed"
in the skill), then comment. `ol runbook-issue`, `ol owed` and the board read the body, and a
predicate that passes while half the ask is outstanding is worse than none.

