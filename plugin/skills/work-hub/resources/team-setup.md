# Setting up a team folder

Read this when the person is the team's publisher (usually the project manager) and wants their team's workspaces connected. Walk them through it one step at a time and check each step before the next. Menu names below are SharePoint's in Microsoft 365 and can differ slightly between organizations. If an option is missing, an admin may have turned it off; suggest asking them.

## What gets built

```
<team site or folder>/
  personal/
    <person>/            only that person: their profile, records and workspace
  <group>/               everyone in the group, and nobody else
    members.json         who is in the group, and who publishes
    organization.json    optional: reporting lines, approvers, contributors
    proposals/<person>/  summaries waiting for the publisher
    contributions/<person>/  approved summaries, one file per version
    index.json           written only by the publisher
```

| | Publisher | Each member | Everyone else |
|---|---|---|---|
| Their own personal folder | Can edit | Can edit (their own only) | No access |
| The group folder | Full control | Can edit | No access |

Say plainly what this does and doesn't protect. Members can't open each other's personal folders. Everyone in the group can read everything in the group folder, so only approved summaries ever go there. The publisher can technically open what the storage lets them open, and storage admins can open everything.

## Steps

1. **Roster.** Ask who is in the group, agree on a short lowercase name for each person (such as `dana`), and ask what each person should never have shared (topics, customers, anything sensitive). Agree on one publisher and one backup.
2. **A private place.** In SharePoint choose **+ Create site**, then **Team site**, set **Privacy settings** to **Private - only members can access this site**, and add nobody else yet. If they can't create sites, ask an admin for one; as a last resort a folder in the publisher's OneDrive works but is tied to their account.
3. **Folders.** Create `personal/` with one folder per person, and one folder for the group. The person can create them, or you can through the connector once they say yes.
4. **Lock each folder.** The person does this step themselves in SharePoint. Don't change who can open a folder for them, even if a connector lets you. For every folder, open **Manage access** and look at who's listed. If anyone shouldn't be there, open **Advanced settings**, choose **Stop Inheriting Permissions**, then remove them. Remove any "Anyone" or "People in your organization" links. Give each person edit access to their own personal folder, and give the group edit access to the group folder.
5. **Read the access lists back.** List who can open each folder and confirm it matches the table above. Better still, have someone check from a second account that a member can't open another member's personal folder.
6. **Set up the group.** The publisher's workspace has to go by their name in the member list. If it doesn't yet, run `identify --identity <their name>` first. Then run `team-init --team <path> --group <name> --members a,b,c --publisher <them>`, then save `members.json` into the group folder.
7. **Practice first.** Share one fictional record, approve it and refresh, before anyone adds real work.
8. **Each member** says "Set up my workspace" in their own Claude, points it at their personal folder, sets their name from the roster with `identify --identity <their name>`, then runs `join` for the group.
