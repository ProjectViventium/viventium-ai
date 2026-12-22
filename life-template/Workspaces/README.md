# Workspaces

Every job the Workers do, on Codex, Claude or another AI, works inside one bounded folder created
by the Workers' runtime:

`Workspaces/<agent-type>/<YYYY-MM-DD>-<slug>/`

Use the `workspace_dir` returned by the worker runtime for this mission's files.
The rules at the Life root apply.
Temporary downloads, scratch files, tool evidence, partial deliverables, and logs stay inside the
mission. Only user-approved deliverables or governed proposals are promoted elsewhere.

The workspace may receive the full visible caller context, but only under the permission and privacy
scope recorded in its context manifest. Hidden reasoning, credentials, private platform prompts, and
unrelated Life data are never part of the handoff.

The first slice is host-native with `workspace_root` configured to this directory. A Docker or
sandbox worker sees only its mission mount and bootstrap bundle unless a narrow read-only Life
reference mount is explicitly added to the current runtime contract. This fixture does not claim
that folder placement alone changes the Workers' current mounts or callback behavior.

This is a logical contract, not a second store for the Workers' files. During implementation,
`MISSION.md` must compile to or alias the current `project-definition.md`; completion and evidence
must continue to use the current line-anchored `FINAL REPORT:` and `glasshive-run/evidence.json`
surfaces (`glasshive-run/` is the folder where the Workers' runtime keeps its own record of each run;
it writes the folder by that name). The receipt may index that evidence, but it must never become a competing source of truth.
