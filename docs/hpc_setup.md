# Imperial CX3 setup and operation (remote-first workflow)

Raw and processed data live on persistent Imperial storage. The laptop holds only code, docs, tiny test fixtures and small final figures.

## Verified state (2026-11-18)

| Item | Status | Evidence |
|---|---|---|
| Authentication | password (+MFA if prompted) only | Server offers `password`, `gssapi-*`, `hostbased`; no public-key login. Campus Kerberos does not cover the login host. |
| Scheduler | PBS Pro; jobs routed automatically (do not name a queue) | jobs 3021325, 3021406, 3021413, 3021496 |
| Compute-node outbound HTTPS | **works** (Elexon, NESO, PyPI: HTTP 200) | `00_connectivity.pbs`, job 3021325 |
| Python | `Python/3.12.3` module + venv; pandas, pyarrow, matplotlib | `02_create_env.sh`; `pip install -e ".[dev,examples]"` |
| Offline tests on a compute node | pass | `05_tests.pbs`; the Python 3.10 to 3.13 matrix is `60_python_matrix.pbs` |
| Pilot fetch + build + promote | passed | `10_pilot.pbs` |
| Storage | RDS individual space (`$HOME`), 1 TB allocation | `quota` |

The login node's `curl` reports a libcurl version mismatch. The pipeline uses Python's HTTP stack and is unaffected.

## Operating CX3 from the laptop

CX3 accepts only interactive password logins. The laptop opens **one shared SSH connection** that you authenticate yourself. Later commands reuse it, so they need no further prompts and nothing is stored. `hpc/laptop/cx3.sh` wraps this:

```bash
export GBGRID_SSH_TARGET=<college-username>@login.cx3.hpc.imperial.ac.uk
bash hpc/laptop/cx3.sh connect          # type password/MFA; keep this terminal open
bash hpc/laptop/cx3.sh run 'qstat -u $USER'
bash hpc/laptop/cx3.sh run < some_script.sh
bash hpc/laptop/cx3.sh disconnect       # or Ctrl-C in the connect terminal
```

- Use Git Bash's `ssh` (`C:\Program Files\Git\usr\bin\ssh.exe`), not Windows' built-in OpenSSH. The built-in client cannot share connections.
- Git-for-Windows OpenSSH cannot pass file handles over the control socket, so the helper uses OpenSSH's `-O proxy` mode. This works on every platform.
- If no terminal is convenient, `SSH_ASKPASS=/ucrt64/bin/git-askpass.exe SSH_ASKPASS_REQUIRE=force` makes ssh show Git's password dialog instead. The password goes straight to ssh.
- No coding agent runs on CX3. All AI-assisted work happens on the laptop.

## Code synchronisation (laptop is authoritative)

- The laptop repository is the source of truth.
- `~/gb-grid-risk-data` on CX3 is a git checkout that receives pushes over the shared connection.
- It is configured with `receive.denyCurrentBranch=updateInstead`. A push updates the files on CX3 only if they have no uncommitted changes there; otherwise git refuses rather than overwriting them.
- Data directories live outside the repository, so synchronisation can never touch them.

Setup (already done; recorded for reproducibility):

```bash
# on CX3, once, in the existing checkout
git init -b main && git config receive.denyCurrentBranch updateInstead
# on the laptop
git remote add cx3 <college-username>@login.cx3.hpc.imperial.ac.uk:gb-grid-risk-data
```

If the CX3 checkout uses a different branch name from the laptop, map it once with `git config remote.cx3.push refs/heads/main:refs/heads/<branch>`.

Normal update cycle:

```bash
python -m pytest -q                     # laptop
git commit -am "..."                    # laptop
bash hpc/laptop/cx3.sh push             # = git push cx3 (uses the configured refspec) over the shared connection
```

- Every job records `git rev-parse HEAD` in its log line and in `jobs.jsonl`. A `-dirty` suffix marks uncommitted changes to tracked files.
- Every build manifest records the same revision under `code.git_commit`.
- Do not push while a job that imports the code is running.
- `.gitignore` excludes virtual environments, data, PBS output files and `hpc/env.sh`. Credentials never enter the repository.

## Storage plan

| Location | Use here | Policy |
|---|---|---|
| `$GBGRID_DATA_ROOT` = `$HOME/gbgrid-data` (RDS individual space, 1 TB) | `raw/` immutable snapshots, `processed/<label>/` promoted builds, `releases/`, `analysis/`, `logs/` | persistent; snapshots plus a second copy at a second site (RCS RDS page) |
| `$TMPDIR` (compute-node local disk) | staging raw copies and building before validation | deleted when the job ends |
| `$EPHEMERAL` | not used for anything retained | not backed up; files deleted after 30 days |

### RDS retirement and RDF-Active (reviewed 2026-11-18)

**What RCS states:**
- "Write access will be turned off at Easter 2027", and "the RDS will reach end of life in July 2027" (<https://icl-rcs-user-guide.readthedocs.io/en/latest/rdfactive/rds-rdfactive-migration/>).
- The migration guidance covers RDS **project** spaces. "The RDF-Active replaces RDS Project spaces."
- The pages do **not** say what happens to RDS individual space (`/rds/general/user/<user>/home`), where this project's data lives.
- RDF-Active "is not directly accessible from HPC in the same way as the RDS". Globus is the transfer method.
- RDF-Active is "only intended for data classified as Public or Unrestricted". This project's data is public open data, so it qualifies.
- RDF-Active storage is requested through ReCAP and "must be paid for in advance for a 12-month period" with RCS credits.

**Plan (nothing is moved or deleted until destination, retention and transfer method are confirmed):**
1. Ask RCS (rcs-manager@imperial.ac.uk) what happens to HPC home directories on RDS after July 2027, and whether HPC jobs will keep a persistent writable area. *(Maintainer action.)*
2. Protect the raw archive first. It is the only record of what the sources returned in November 2026, and they may revise or withdraw values later. Processed builds can be rebuilt from it with `gbgrid build --asof`.
3. Public releases, once deposited on Zenodo, will be the long-term archival copy of each released build and its raw-snapshot checksums. They do not replace the raw archive.
4. If an Imperial archive copy is wanted, request a small RDF-Active allocation through ReCAP. This costs RCS credits, so it needs approval. Copy with Globus, verify SHA-256 checksums against the manifests, and only then retire the RDS copy.
5. Revisit before **February 2027**, leaving a margin before the Easter write freeze.

## Measured resources

| Step | Job | Requested | Used |
|---|---|---|---|
| Pilot fetch + build (7 days, 44 requests) | 3021413 | 1 CPU, 4 GB, 1 h | 87 MB, 1 min 25 s |
| Tests | 3021496 | 1 CPU, 2 GB, 20 min | 104 MB, 42 s |
| 2025 fetch (1,833 requests) | 3021514 | 1 CPU, 2 GB, 4 h | 44 MB, 16 min 25 s |
| 2025 build (1.3M rows) | 3021592, 3021818, 3021989 | 1 CPU, 8 GB, 1 h | 0.4–1.0 GB, 1 min 46 s – 3 min 48 s |
| Research examples | 3021593, 3021820, 3021990 | 1 CPU, 4 GB, 30 min | 43–556 MB, under 40 s |
| Release packaging | 3021822, 3021991 | 1 CPU, 2 GB, 30 min | 115 MB, under 2 min |

The workload is network-bound and single-threaded. Never request GPUs, and lower memory requests after measuring `resources_used`.

## Jobs

Always submit from the repository root on CX3.

```bash
qsub hpc/jobs/00_connectivity.pbs                                   # compute-node HTTPS check
qsub hpc/jobs/05_tests.pbs                                          # offline unit tests
qsub hpc/jobs/10_pilot.pbs                                          # 22-28 Oct 2026 pilot
F=$(qsub -v START=2025-01-01,END=2025-12-31 hpc/jobs/20_fetch.pbs)  # resumable backfill
qsub -W depend=afterok:$F -v START=2025-01-01,END=2025-12-31,LABEL=calendar-2025,FULL_RANGE=boundary_limits \
     hpc/jobs/30_build.pbs                                          # build only if the fetch succeeded
qsub -v LABEL=calendar-2025 hpc/jobs/40_analysis.pbs                # research examples A-C
```

- `30_build.pbs` copies raw snapshots to `$TMPDIR`, then builds and validates there.
- It promotes to `$GBGRID_PROCESSED_DIR/<LABEL>` only if validation passes and the manifest verifies. Promoted builds are immutable.
- `FULL_RANGE=boundary_limits` builds the rolling-window boundary source over every archived data date.
- Validation reports go to `$GBGRID_LOG_DIR/validation/`. Structured job logs go to `$GBGRID_LOG_DIR/*.jsonl`, and one line per job is appended to `$GBGRID_LOG_DIR/jobs.jsonl`.

Monitoring:

```bash
qstat -u $USER                                           # queued (Q), held (H), running (R)
qstat -fx <jobid> | grep -E 'job_state|Exit_status|resources_used'   # finished jobs (F) too
qdel <jobid>
```

Resubmitting a fetch with the same arguments skips completed partitions. A failed build leaves persistent storage untouched.

## First-time setup for a new account

1. **Authorisation:** confirm HPC registration and that the work is research use (RCS "Get Access").
2. **Code:** push to a new checkout as above, or `tar` it over once and then `git init` there.
3. **Configure:** `mkdir -p ~/.config/gbgrid && cp hpc/env.example.sh ~/.config/gbgrid/env.sh`, then edit the paths.
4. **Discovery:** `bash hpc/setup/01_discover.sh`. It is read-only and takes seconds.
5. **Environment:** `bash hpc/setup/02_create_env.sh`, then `pip install -e ".[dev,examples]"` in the venv.
6. **Small jobs:** submit `00_connectivity.pbs` and `05_tests.pbs`, then the pilot.

If compute nodes ever lose internet access, do not work around it. Either fetch from the laptop straight onto a mapped RDS share, so nothing is stored locally, and build on CX3; or ask RCS about a sanctioned transfer route.

## Rules followed

- No heavy work on login nodes. Anything longer than a few minutes or using more than a few GB runs as a job.
- No queue names, no GPUs, small requests scaled from measured use, and no large arrays. Fetches run sequentially to stay polite to the APIs.
- Publications using CX3 outputs cite the RCS DOI (`docs/licensing.md`).
