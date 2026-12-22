# Ondatrace Org Agents

Org Agents builds you a workspace around what you're responsible for, whatever your job title is. You describe your week, Claude asks about the gaps, and you get one page with your next step, what changed and what you're waiting on. If your team wants to, you can share approved summaries through a folder you already control, so a change in one person's work shows up for the people who depend on it.

This is an early release. It works from what you paste or point Claude to. It doesn't connect to a ticket system by itself.

## Try it

1. **Set up your workspace.** "Set up my workspace. I'm a customer success manager. I own renewals for 12 accounts, handle escalations, and send my manager a renewal forecast every Friday."
2. **Get a morning brief.** "Give me my morning brief." You see your next step, what needs your action, what changed and anything worth checking.
3. **Keep it current.** "Add a promise to my workspace: send Fabrikam the call recap by January 8. And mark the Contoso billing issue done." If a promise moves, Claude asks whether the other person agreed to the new date. If they didn't, your workspace keeps the original date and warns you.
4. **Draft a status update.** "Draft my weekly status for the launch group." You get what's at risk, which decisions are needed, what's finished and what's coming up, taken from your workspace. You check it and send it yourself.
5. **Share with your team.** "Share my API work item with the launch group, including its finish date." You see the exact words and who can read them before anything is saved.

## What it runs, reads and writes

The plugin is one skill: written instructions plus a Python script that Claude runs for you. The script uses only Python's standard library (3.10 or newer). It installs nothing and makes no network connections. The plugin has no hooks and no server.

- **Reads** what you paste, the sources you name, your workspace folder and any team folder you join.
- **Writes** your workspace to the folder you choose: `profile.json`, `records.json`, `history.json`, `state.json` and `hub.md`. `history.json` keeps the earlier versions of items you change, so you can see what a date or status used to be. `profile.json` describes your work as you confirmed it, so the workspace knows what to show.
- **Remembers your corrections, only when you say yes.** Claude can save a short working rule, such as "don't raise a review until it has waited two days", in `rules.md` in your workspace folder and follow it next time. Ask "What have you learned?" to see, change or retire your rules. They stay out of team folders, and the plugin never changes its own instructions.
- **Uploads, if you keep your workspace in SharePoint, OneDrive or Google Drive.** Claude uses the connector you've already set up to download your workspace files and save the changed ones back, replacing the older copies. It asks before the first upload.
- **Shares with your team, only when you say yes.** Your proposed summary is saved in the team's group folder. Everyone who can open that folder can read it right away. It appears in teammates' workspaces after the group's publisher approves it.
- **Drafts status updates** and shows them to you. Drafts aren't saved. A draft for a team uses only what everyone in that team's group can already read. A draft for anyone else uses your whole workspace, so read it before you send it.
- **Creates folders and a member list** if you're the publisher and ask it to set up a team folder.

It works only when you ask. It doesn't schedule anything, send messages or email, edit tickets, delete files, make payments or change who can open a folder. You set folder permissions yourself.

## Before you use real work information

Your folder's permissions are the only lock. Anyone who can open a folder can read everything in it. The skill's rules about asking first guide Claude, but they aren't a security boundary. Check your organization's AI and data policies before you start.

Nothing goes to Ondatrace. See [PRIVACY.md](PRIVACY.md) for what is stored, where, and how to delete it.

## If something goes wrong

- **The workspace forgot everything.** On claude.ai, files disappear after a chat unless your workspace lives in SharePoint, OneDrive or Google Drive. Connect one, or keep the files and attach them next time.
- **Changes aren't saved back.** The connector needs permission to write files. An administrator may have to turn that on.
- **"Confirm the profile before building the workspace."** Answer yes or no to each suggested responsibility, then ask Claude to confirm your profile.
- **Python isn't found.** The script needs Python 3.10 or newer. On claude.ai it's already there.

For help or to report a security problem, email ondatrace@ondatrace.com. You can also [open an issue](https://github.com/jsconu/ondatrace-work-agents/issues) for anything that isn't sensitive. Please leave out real names, customers and work data.

## License

Free and open source under the [GNU Affero General Public License v3.0](LICENSE). Source code and tests are in the [Org Agents repository](https://github.com/jsconu/ondatrace-work-agents).
