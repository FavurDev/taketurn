# Wheels for Favur

For the maintainers of TakeTurn. Favur runs TakeTurn inside a Selkies desktop, and takes only a wheel that was tested there. This page says how such a wheel is made, chosen, withdrawn and rolled back.

| Where | What it does |
|---|---|
| [`selkies.yml`](../../../.github/workflows/selkies.yml) | Builds one wheel, tests it on a real Selkies desktop and uploads it with its record, `qualification.json`. A second job downloads both again and has their checksums in its name: `Favur bytes <record> <wheel>` |
| [`qualify.py`](../qualification/qualify.py) | All checks of the above |
| [`favur-archive.yml`](../../../.github/workflows/favur-archive.yml) and [`publish.py`](publish.py) | Keep a chosen wheel and its record on the branch `favur-qualified`, because the uploads of a run expire |

An **entry** is one attempt of a run, `<run>-<attempt>`, for example `52400000000-1`. `catalog.json` on the branch lists the `active` entries and the `preferred` one, which Favur takes for new work. Favur asks GitHub about the run each time, so never delete a run that is active.

## Make one

Each push to `main` makes an export. To make one without a push:

```powershell
gh workflow run selkies.yml --repo FavurDev/taketurn --ref main
```

- Pull requests and other branches run the same live test and export nothing.
- To repeat a run choose **Re-run all jobs**. After **Re-run failed jobs** the second job can fail, because GitHub then keeps old jobs. That attempt never counts.
- An export needs a protected `main`. Without that the run fails at "Write the record", and says so.

## Choose, roll back, withdraw

All three are the same workflow, started by hand. Its first job only checks and says what would change. The second one waits for your yes, then makes one commit.

| To | Run |
|---|---|
| Take a new wheel for new work, and keep the old one | `gh workflow run favur-archive.yml --repo FavurDev/taketurn --ref main -f add=RUN-ATTEMPT -f prefer=RUN-ATTEMPT` |
| Go back to an older active one | `… -f prefer=RUN-ATTEMPT` |
| Withdraw one for good, and prefer another | `… -f withdraw=RUN-ATTEMPT -f prefer=RUN-ATTEMPT` |
| Withdraw all, so that Favur takes nothing | `… -f withdraw="RUN-ATTEMPT RUN-ATTEMPT"` |

- Choose a new one only when the wheel, the tested desktop or its overlay changed on purpose, or when a run is about to expire. Changes to the host alone or to a browser are no reason.
- A withdrawn entry never comes back. Its files stay on the branch for audit.
- The workflow writes with GitHub's own token, so there is no key to keep. Another workflow here with the right to write could write to the branch too. Favur would still refuse another wheel, because it compares it with the run. Look at this again before more people may write to this repository.
- Withdraw without `prefer` first when time matters. It works also when the branch is damaged or a run is gone.
- For a wheel, commit or check that somebody has tampered with, tell Favur too: Favur has a list of its own. Then add the wheel's checksum to `DENIED` in `qualify.py`.

## After a change to the checks

Favur pins the checksums of `selkies.yml` and `qualify.py`, and `favur-archive.yml` pins these two and `publish.py`. A test fails until the new ones are in `favur-archive.yml`. Review the change, put them there, and tell Favur. Favur refuses new entries until it has reviewed them too.

## Which 1.0.0 is it?

Wheels for Favur and the public release both say 1.0.0, so the version tells nothing. The checksum does:

```powershell
(Get-FileHash taketurn-1.0.0-py3-none-any.whl).Hash.ToLower()
```

Compare it with `wheel` in a `qualification.json`, or with the SHA256 that PyPI shows for the file. `source` in the record names the commit. If both are equal it is one and the same file. On GitHub the qualification and the release build the same source into the same file. A build on your own machine has another checksum, also from the same source. pip refuses the wrong one when it is given `--require-hashes`.

## Set it up, once

Only an admin can do this, in this order, from the root of a checkout. A run keeps the retention that was set when it started, so begin with that.

1. **Keep runs longer.** GitHub deletes a run with its jobs after the retention period, 90 days now, and Favur then refuses its wheel. In the organization open Settings > Actions > General and raise the retention to 400 days, the most there is. If it allows no more than 90, the enterprise has a lower limit, and only its owner can raise it. Then the same for this repository:

   ```powershell
   gh api -X PUT repos/FavurDev/taketurn/actions/permissions/artifact-and-log-retention -F days=400
   ```

2. **Protect `main`.** Changes then need a pull request and the check `green`:

   ```powershell
   gh api repos/FavurDev/taketurn/rulesets --input ci/selkies/archive/rules/main.json
   ```

3. **Make the branch**, with an empty catalog. Then forbid force pushes and deletion, for everybody:

   ```powershell
   python ci/selkies/archive/publish.py begin ../favur-qualified.git
   ```

   ```powershell
   git --git-dir ../favur-qualified.git push https://github.com/FavurDev/taketurn.git favur-qualified
   ```

   ```powershell
   gh api repos/FavurDev/taketurn/rulesets --input ci/selkies/archive/rules/archive-keep.json
   ```

4. **Make the environment** that a change waits in. It is open to `main` alone, and asks you:

   ```powershell
   "{`"reviewers`": [{`"type`": `"User`", `"id`": $(gh api user --jq .id)}], `"can_admins_bypass`": false, `"deployment_branch_policy`": {`"protected_branches`": false, `"custom_branch_policies`": true}}" | gh api -X PUT repos/FavurDev/taketurn/environments/favur-archive --input -
   ```

   ```powershell
   gh api repos/FavurDev/taketurn/environments/favur-archive/deployment-branch-policies -f name=main -f type=branch
   ```

5. **Look.** Both have to say `true`:

   ```powershell
   gh api repos/FavurDev/taketurn/branches/main --jq .protected
   ```

   ```powershell
   gh api repos/FavurDev/taketurn/branches/favur-qualified --jq .protected
   ```

## When the repository gets another name

The archive belongs to the repository with the ID 1374642496. Its runs, commits and ID stay when it is renamed, and a new repository named `FavurDev/taketurn` has none of them. It exports nothing either, because the workflow asks for the ID.

After a rename put the new name into `REPOSITORY` in `qualify.py`, and the new checksums into `favur-archive.yml`. Favur has to change the name it asks for, and the checksums. The ID stays the same. Then make a new entry.

A branch is as visible as its repository. So keep this repository private, or the archive is public.
