# Running the team pilot

This is the second phase in the plan: a small team sharing approved summaries through folders they already have, before any hosted service exists. The rules live in `core/sharing.py` and are tested in `tests/test_sharing.py`.

## Folder layout

Give each person a private folder that only they can open. Their profile, records and workspace live there, exactly as the single-user skill sets them up.

Give the team one shared folder per group:

```
<shared root>/<group>/
  contributions/<person>/<record>@<version>.json
  index.json
```

Set the storage permissions on `<group>/` so that the people who can read it are exactly the group's members. The code refuses to treat a folder as a group's folder when those two lists differ. That check only works if you tell it the truth about who can read the folder, so confirm it in your storage settings rather than assuming.

## How something gets shared

1. Someone picks one of their records and writes a summary for the group. The preview shows the exact words, the exact list of people, and any links that will be left out because not everyone in the group can see them.
2. The group's publisher reads the preview and approves it, or doesn't. Nothing is written before that.
3. The approved summary lands in the author's own subfolder as a new versioned file. Nobody edits another person's files.
4. The publisher refreshes the index. That's the only file that says what the group's current records are.
5. Members refresh their workspaces whenever they like. Refresh is manual in the pilot.

If approving or publishing stops halfway, the publisher approves the same item again. It finishes the rest and never publishes the summary twice.

If two people edit the same shared record from the same version, the first one applied wins and the second is flagged with a question for the publisher. Neither is silently lost.

A record marked `no_redistribute` in its source can't be proposed at all.

## What this pilot does not promise

- A shared folder is only appropriate when everyone with access may read all of it. There's no per-record access inside a folder.
- Anyone who can read the folder can copy a file out of it. Nothing here can recall or reliably delete a downloaded copy.
- Storage permissions do the real access control. This code checks the rules it can see; it isn't a security boundary.

Those limits are why the organization rollout moves to an authenticated service with policy checks on every read and write.

## Pilot checklist

- One launch team spanning engineering, product, project delivery and sponsorship.
- One designated publisher per group, usually the project manager.
- Everyone builds a personal workspace first with the single-user skill.
- Run one normal reporting cycle without workspaces, then two with them.
- Before each status meeting, have each person write down their next action on their own, then compare.
- Stop the pilot on any unauthorized disclosure or any write to a system outside these folders.
