# Where the workspace files live

The workspace is a handful of small files: `profile.json`, `records.json`, `state.json` and `hub.md`, `history.json` once something has been changed, `rules.md` once the person has saved a working rule, plus a shared group folder if the person works with a team. Pick the place once, at setup, and use it every time.

## 1. A folder on their computer

Use this when the session can reach a folder on the person's computer, for example Claude Code or the Claude desktop app with a folder connected. Run every command with `--dir` pointing at that folder. Nothing else to do: the files are saved as they change.

## 2. SharePoint, OneDrive or Google Drive

Use this on claude.ai or anywhere the session's own files disappear after the chat. It needs a connector that can read and write files in their storage (the Microsoft 365 connector for SharePoint and OneDrive, or Google Drive). Saving needs the connector's write tools turned on, which may be an admin setting.

Every time:

1. Download the files from their workspace folder into a local working folder, for example `work-hub/`. For a team, also download the group folder (`members.json`, `organization.json` if there is one, `index.json`, and the `contributions/` and `proposals/` folders) into a matching local path.
2. Run the commands with `--dir work-hub`.
3. Each command that changes something ends with `CHANGED_FILES_JSON: [...]`. Tell the person which files those are, then upload exactly those back to the same place, replacing the older copies, and nothing else. The first time, get their yes before uploading. Never upload a file the command didn't list, except `rules.md` after the person approves a change to it (see `learning.md`).
4. If the connector can't write, give the person the changed files to save themselves, and say which folder each goes in.

Files whose names end in something like `-LAPTOP`, ` (1)` or `(conflicted copy)` are sync conflict copies. The workspace reports them and ignores them. Ask the person which version to keep under the original name; don't merge them yourself. A shared item with a copy can't be approved until that's done.

`history.json` holds the earlier versions of the person's own records. It's private like the rest of their folder, so never put it in a team folder. The workspace still works if they delete it; only the old versions are gone.

## 3. No storage yet

If neither is available, build the workspace anyway and give the person the files at the end. Next time, ask them to attach the files at the start. Tell them plainly that the workspace won't remember anything between chats until it has a place to live.

## What storage does and doesn't protect

The folder's own permissions are the only lock. The skill reads only what the person points it at and never shares anything without their yes, but that's a rule, not a lock. Anyone who can open a folder can read everything in it, and storage admins can open everything. Deleted text can linger in version history and recycle bins.
