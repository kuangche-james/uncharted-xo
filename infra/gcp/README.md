# infra/gcp

`gcloud` wizard scripts for the uncharted-xo GCP project. The owner runs every script from their own machine; agents write them and test them offline only ([#33](https://github.com/kuangche-james/uncharted-xo/issues/33)). Background: [docs/research/gcp-runtime.md](../../docs/research/gcp-runtime.md).

| Script | What it does | When |
| --- | --- | --- |
| `setup-project.sh` | Enables `compute`, `iap` and `billingbudgets`, then creates the NTD 100 budget alert (`uncharted-xo-ntd-100`). Safe to rerun. | Once, first step of the M2 bring-up |
| `build-image.sh [--replace]` | Builds the `arch-base-xo` image from the arch-boxes build pinned in `arch-boxes.pin`, on a throwaway Spot builder. Refuses if the image exists, unless `--replace`. | After `setup-project.sh`; again only to move to a newer pin |
| `up.sh [--commit <ref>]` | Sets up the IAP-only firewall and the nightly stop schedule, then creates the Spot VM `omarchy-exact-poc` and hands it a commit, or starts it if it is stopped. Safe to rerun. | Every session, after `build-image.sh` |
| `vnc.sh [--workbench]` | Opens an IAP tunnel to the VM's VNC server (`127.0.0.1:5900`), plus the Workbench (`localhost:2718`) with `--workbench`, until Ctrl-C. Offers to grant `roles/iap.tunnelResourceAccessor` if IAP refuses. | Every session, after `up.sh` |
| `cloudshell-vnc.sh [--workbench]` | In Cloud Shell, which has no VNC client: serves a noVNC viewer on port 6080 for Web Preview, then runs `vnc.sh`'s tunnel until Ctrl-C. | Every session run from Cloud Shell, instead of `vnc.sh` |
| `stop.sh` | Stops `omarchy-exact-poc`, then checks that it is `TERMINATED` with no external IP and that the project has no reserved external static addresses. Its disk and the `arch-base-xo` image still bill. Safe to rerun. | After every session |
| `teardown.sh` | After you type `uncharted-xo`, deletes the VM and its disk, then the schedule, the firewall rule and `arch-base-xo`. Keeps the budget. Safe to rerun. | Only with the owner's explicit approval, after a clean restore is proven |
| `check-pin.sh` | Warns when the pin is over 75 days old or gone from the mirror. Never fails. | Weekly in Infra CI; any time by hand |

## Running a script (owner)

```bash
gcloud auth login
infra/gcp/setup-project.sh
```

Creating the budget needs Billing Account Administrator or Billing Account Costs Manager on the billing account.

## build-image.sh

```bash
infra/gcp/build-image.sh            # first build
infra/gcp/build-image.sh --replace  # rebuild after bumping the pin
```

What it does ([#36](https://github.com/kuangche-james/uncharted-xo/issues/36)):

1. Refuses if a disk from an earlier run is left over (the target, or the builder's boot disk), so the run owns both names. Then it creates a blank 10 GB `pd-balanced` target disk (`pd-standard` at 10 GB is too slow to finish inside the 30-minute cap) and a Debian Spot builder, `arch-base-xo-builder`, in `us-central1-a`. The builder has no service account and no scopes, blocks project-wide SSH keys, `--instance-termination-action=DELETE` and `--max-run-duration=30m`, and both its disks (10 GB `pd-balanced` boot disk too) auto-delete, so a preempted or forgotten builder deletes itself. If it vanishes before reporting, the script stops waiting at once.
2. The builder runs `builder-startup.sh`. It downloads the pinned `Arch-Linux-x86_64-cloudimg-<build>.qcow2` and its `.sig`, checks that the signature is good *and* made by the pinned primary key, checks the SHA256, writes the image with `qemu-img convert -O raw --target-is-zero` onto the target disk (skipping zero areas: about 0.7 GB of the 2 GiB), and compares the image's 2 GiB with the start of the disk. It reports one line in its `xo/result` guest attribute: `ok <sha256>`, `pin-gone`, `bad-signature`, `bad-checksum`, `bad-disk` or `failed`.
3. The script polls that attribute until 30 minutes have passed, and stops if `gcloud` fails twice in a row for any other reason than "not reported yet". On `ok`, it detaches the disk, deletes the builder, deletes the old image if `--replace` was given, runs `gcloud compute images create arch-base-xo --source-disk=… --storage-location=us-central1 --architecture=X86_64` with the build and SHA256 in its labels and description, and deletes the disk. It never uses `images import` or a bucket.
4. On any failure, Ctrl-C, dropped session or closed output pipe (`| tee log` stopped by the same Ctrl-C), `cleanup_on_exit` (`tools/shell/cleanup.sh`) deletes the builder and the disk. Once the verified disk is detached, a later failure before `images create` succeeds (deleting the builder or the old image, or `images create` itself) keeps the disk and prints the commands to retry, starting with deleting the old image if it is still there; if its output is closed, so nobody would read them, it deletes the disk instead, even if the old image is already gone (a rerun builds a new one, as long as the pinned build is still on the mirror). A detach that fails or is cut short deletes the disk too, so none is left billing unnoticed; the old image is still there, and a rerun rebuilds the disk. If only the final disk delete fails, the image is ready and the script prints the delete command; it exits 0, or 141 if nobody could read that.

The builder reports, then idles until the script deletes it. It doesn't power off, because guest attributes may not be readable once a VM has stopped.

### The pin

`arch-boxes.pin` holds the mirror, `ARCH_BOXES_BUILD`, `ARCH_BOXES_SHA256` and the key's primary fingerprint (`1B9A 1698 4A4E 8CB4 4871 2D2A E0B7 8BF4 326C 6F8F`). `arch-boxes.asc` is that key, copied from the [arch-boxes README](https://gitlab.archlinux.org/archlinux/arch-boxes). New builds appear on the 1st and 15th of each month, and Arch deletes them after about 90 days. When the pinned build is gone, `build-image.sh` stops and says to bump `ARCH_BOXES_BUILD`. `check-pin.sh` warns about two weeks earlier.

To bump: pick a build under <https://geo.mirror.pkgbuild.com/images/>, download its cloudimg `.qcow2` and `.qcow2.sig`, verify with `gpg --verify` against `arch-boxes.asc`, then write the build and `sha256sum` into `arch-boxes.pin`.

**The arch-boxes signing subkey expires on 2027-05-28.** After that date, new builds are signed with a renewed or new key. Re-copy `arch-boxes.asc` from the arch-boxes README, and update `ARCH_BOXES_FINGERPRINT` if the primary key changed.

## up.sh

```bash
infra/gcp/up.sh                  # your local HEAD, which must be pushed
infra/gcp/up.sh --commit <ref>   # any pushed branch, tag or SHA, e.g. an agent's fix PR
```

What it does ([#43](https://github.com/kuangche-james/uncharted-xo/issues/43); background [#29](https://github.com/kuangche-james/uncharted-xo/issues/29), [#30](https://github.com/kuangche-james/uncharted-xo/issues/30), [#38](https://github.com/kuangche-james/uncharted-xo/issues/38)):

1. Needs your gcloud SSH key, `~/.ssh/google_compute_engine.pub` (the key `gcloud compute ssh` offers). If it is missing, it says how to make one and stops.
2. Reads the VM's status. `SUSPENDED` stops it with the `resume` command; any other status than none, `TERMINATED` or `RUNNING` (say `STOPPING`) stops it: wait and rerun.
3. Only when it will create the VM: refuses unless `origin` is `kuangche-james/uncharted-xo` on GitHub (HTTPS or SSH), the repo the VM clones; runs `git fetch --prune origin`, resolves the commit (default `HEAD`; `--commit` also takes an origin branch you have never checked out), and refuses unless a branch on origin contains it and it has `omarchy/setup.sh` (#45). The VM clones from GitHub, and a plain clone fetches branches only.
4. Guardrails, each checked first: the firewall rule `exact-poc-allow-iap-ssh` (`tcp:22` from `35.235.240.0/20` to tag `exact-poc`; on the `default` network, enabled, with no source tags or service accounts; an existing rule of that name with anything else stops the run with the delete command); deletes `default-allow-ssh` and `default-allow-rdp` if they exist; grants the Compute Engine service agent `roles/compute.instanceAdmin.v1` (idempotent); and the stop-only instance schedule `exact-poc-nightly-stop`, `0 2 * * *` in `Asia/Taipei`. Scheduled stops can run up to 15 minutes late. Port 22 is closed to the internet as long as no other ingress rule you add yourself matches the VM; `up.sh` checks only the rules it names. The default network's own `default-allow-internal` (from `10.128.0.0/9`) stays: only VMs inside this project's VPC can use it, and there are none besides this one.
5. No VM: creates `omarchy-exact-poc` in `us-central1-a`, a Spot `e2-standard-4` (`--instance-termination-action=STOP`) from `arch-base-xo`, with a 30 GB `pd-standard` boot disk, an ephemeral IPv4, tag `exact-poc`, the schedule, no service account, and `block-project-ssh-keys=TRUE`. Its metadata holds `ssh-keys` (`arch:<your key>`) and a `#cloud-config` `user-data`: `pacman -Syu` plus `git`, then, once, clone the repo to `/home/arch/uncharted-xo` as `arch`, `git checkout --detach <commit>`, and run `omarchy/setup.sh` as root. A failed clone or checkout, or a missing `setup.sh`, prints `OMARCHY-LITE FAILED <step>`; after that, `setup.sh` prints its own `READY` or `FAILED` line. If the `pacman -Syu` installed a new kernel, `setup.sh` reboots once right after `READY` (`omarchy/README.md`).
   If the create fails because the service agent lacks permissions, the grant from step 4 hasn't spread yet: wait a minute and rerun.
   After `OMARCHY-LITE FAILED clone` or `checkout` there is no usable checkout: delete the VM (`gcloud compute instances delete omarchy-exact-poc --project=uncharted-xo --zone=us-central1-a`) and rerun `up.sh`, which hands the new VM the commit again. `setup-missing` is a backstop: step 3 already refuses a commit without `omarchy/setup.sh`.
   `TERMINATED`: starts it. It keeps its own checkout, and `--commit` is not applied: to move it to new code, over SSH run `cd ~/uncharted-xo && git fetch && git checkout --detach <commit> && sudo bash omarchy/setup.sh`.
   `RUNNING`: changes nothing.
6. Prints a command that polls the serial console every 30 s until `OMARCHY-LITE READY` or `FAILED` appears, and the IAP SSH command (`gcloud compute ssh arch@omarchy-exact-poc … --tunnel-through-iap`).

## vnc.sh

```bash
infra/gcp/vnc.sh               # VNC only
infra/gcp/vnc.sh --workbench   # also the Workbench at http://localhost:2718
```

Refuses unless `omarchy-exact-poc` is `RUNNING`: a missing or `TERMINATED` VM points to `up.sh`, a `SUSPENDED` one gets the `resume` command, and one still starting or stopping asks for a rerun. Then it prints where to point the VNC client (`127.0.0.1:5900`) and runs `gcloud compute ssh arch@omarchy-exact-poc … --tunnel-through-iap -- -N -o ExitOnForwardFailure=yes -L 127.0.0.1:5900:127.0.0.1:5900` (plus `-L 127.0.0.1:2718:127.0.0.1:2718`; both bound to loopback, whatever `GatewayPorts` says) in the foreground. Ctrl-C closes the tunnel and exits 0. If a local port is already taken, ssh exits rather than leaving a half-open tunnel.

If IAP refuses the tunnel with `4033 'not authorized'`, your account (from `gcloud config get-value account`) lacks `roles/iap.tunnelResourceAccessor`, which `roles/owner` may not include ([#33](https://github.com/kuangche-james/uncharted-xo/issues/33)). `vnc.sh` offers to grant it on the project, then waits for Enter (IAM can take a minute to spread) and retries once. Answering no (only a whole line counts) grants nothing and prints the grant command; with no signed-in account it says to run `gcloud auth login`. The `4033` text is from a third-party write-up, not Google's docs, and is still unverified: at the M2 bring-up (#49) the role was already granted, so the prompt never fired.

## Running from Cloud Shell

[Cloud Shell](https://shell.cloud.google.com) is already signed in to `gcloud`, so every script runs there as it does on your machine, after one setup:

```bash
git clone https://github.com/kuangche-james/uncharted-xo && cd uncharted-xo
ssh-keygen -t ed25519 -f ~/.ssh/google_compute_engine -C arch   # the key up.sh hands the VM; skip if it exists
```

Your Cloud Shell home folder keeps the clone and the key between sessions. Two steps differ:

- **VNC:** use `cloudshell-vnc.sh` (below) instead of `vnc.sh`.
- **The hour-long IAP idle check** (skipped at the M2 bring-up): run it from your own machine. Cloud Shell ends a session that has been idle for a while, which would close the tunnel before IAP does.

## cloudshell-vnc.sh

```bash
infra/gcp/cloudshell-vnc.sh               # desktop on Web Preview port 6080
infra/gcp/cloudshell-vnc.sh --workbench   # also the Workbench on Web Preview port 2718
```

Refuses outside Cloud Shell (no `WEB_HOST`), while another run holds its lock (`~/.cache/uncharted-xo/run.lock`), and when something in Cloud Shell already listens on `127.0.0.1:5900` (likely a tunnel from an earlier run), on `127.0.0.1:6080` (for a websockify an earlier run left behind, it gives the `pkill` command), or, with `--workbench`, on `127.0.0.1:2718`. That way the viewer and the Workbench address can only reach this run's websockify and tunnel. Then:

1. Downloads, the first time only, noVNC's library from npm and websockify's wheel from PyPI, as pinned with their SHA256 in `novnc.pin`, into `~/.cache/uncharted-xo/`. A download whose SHA256 differs from the pin is not kept and nothing starts. Each is unpacked next to the cache and renamed into place, so an interrupted run leaves nothing a later run would trust. The npm package has no page of its own, so `cloudshell-vnc.html` is the viewer.
2. Starts websockify on `127.0.0.1:6080`, serving the viewer and carrying its WebSocket to `127.0.0.1:5900`, and waits up to 10 seconds for it to listen. If it exits or doesn't listen, it shows websockify's output and opens no tunnel.
3. Prints the Web Preview addresses (`https://6080-$WEB_HOST/`, plus `https://2718-$WEB_HOST/` with `--workbench`, where Marimo shows `kernel not found`; see below), then runs `vnc.sh` with the same option in the foreground: the same `RUNNING` check, tunnel and IAP role offer. Open the desktop with **Web Preview → Change port → 6080**. Web Preview serves ports 2000–65000 over HTTPS to your Google account only ([Preview web apps](https://docs.cloud.google.com/shell/docs/using-web-preview)).
4. Ctrl-C closes the tunnel, and websockify stops with the script, however it ends.

Checked at the M2 bring-up ([#49](https://github.com/kuangche-james/uncharted-xo/issues/49)): Web Preview reaches a server bound to `127.0.0.1` and passes its WebSocket, so the viewer shows the desktop. The Workbench opened directly through Web Preview port 2718 loads its page, but Marimo then shows `kernel not found`; open it in Chromium inside the VM desktop instead. Over IAP SSH as `arch`: `WAYLAND_DISPLAY=wayland-1 XDG_RUNTIME_DIR=/run/user/1000 chromium --ozone-platform=wayland --app=http://127.0.0.1:2718` (libva, UPower and one transient GPU error in its log are harmless).

## stop.sh

Stops the VM if it is `RUNNING` or `SUSPENDED`. It sends no stop to a VM already `TERMINATED`, to a missing one (reported, not an error), or to one still starting or stopping. Then it prints three checks, each `✓` or `✗`, the first two only when the VM exists ([#39](https://github.com/kuangche-james/uncharted-xo/issues/39)):

- the VM is `TERMINATED` (a stop still settling shows `STOPPING`: rerun in a minute);
- it has no external IP (`natIP`): a `TERMINATED` VM keeps one only if it is a reserved static address, while a `STOPPING` one may not have released its ephemeral IP yet;
- the project has no reserved external static addresses, which bill even unused (internal ones are free). Each one found is printed with its `gcloud compute addresses delete` command.

Any `✗` makes it exit non-zero. It looks everything up before printing any check, so a `gcloud` call that fails stops it before it prints a proof.

## teardown.sh

Asks you to type `uncharted-xo`; anything else, or no answer, deletes nothing. Then, in order, it checks each of these first and reports it as `already gone` if it is (except a leftover disk, whose absence is the normal case and isn't reported):

1. the VM `omarchy-exact-poc`, whose boot disk auto-deletes with it, then any disk of that name left behind. The VM goes first: the schedule can't be deleted while a VM uses it ([#30](https://github.com/kuangche-james/uncharted-xo/issues/30));
2. the instance schedule `exact-poc-nightly-stop`;
3. the firewall rule `exact-poc-allow-iap-ssh`;
4. the image `arch-base-xo`.

It keeps the NTD 100 budget, and leaves the service agent's `roles/compute.instanceAdmin.v1` grant and the deleted `default-allow-ssh`/`-rdp` rules as they are: neither costs anything. It doesn't look for a builder VM or disk a failed `build-image.sh` left behind; that script names them itself. A failed `gcloud` call stops the run; rerun it to finish.

## After M4: retention, access, and teardown

M4's bring-up ended on 2026-12-23 with the VM stopped and its storage kept, not torn down ([#114](https://github.com/kuangche-james/uncharted-xo/issues/114); what is kept and what it costs: [`docs/poc-report.md` § 7](../../docs/poc-report.md#7-gcp-cost-shutdown-proof--retained-storage)). M4 acceptance uses only the remote Omarchy desktop over IAP + noVNC (`cloudshell-vnc.sh`, HUD left tile + Chromium Workbench right tile), not the `--workbench` `:2718` browser mirror (`vnc.sh --workbench` or Web Preview port `2718`).

- **`up.sh`:** start the retained `TERMINATED` `omarchy-exact-poc` VM (reusing its existing 30 GB disk and checkout) when resuming work for later milestones; creating a fresh VM from `arch-base-xo` (when no `omarchy-exact-poc` exists) is the fresh-provision path.
- **`stop.sh`:** run after every session and at M4 close; keep its proof (`TERMINATED`, no external IP, no reserved external static address) while retaining the stopped VM, its 30 GB disk, and `arch-base-xo`.
- **`teardown.sh`:** run only with the owner's explicit approval, never automatically at M4 close.

Two owner-scheduled read-only retention reviews (outside GCP automation and repo CI) are set for **2026-12-29** and **2027-01-29** at **09:00 Asia/Taipei** to inspect retained storage and billing without modifying resources. Before any removal with `teardown.sh`, confirm:

1. a clean restore is proven (no documented way yet, [#187](https://github.com/kuangche-james/uncharted-xo/issues/187): `up.sh` starts the kept VM on its old disk, which proves nothing);
2. recovery instructions and preserved artifacts are available; and
3. the owner gives explicit approval.

After running `teardown.sh`, verify that no residual resources remain and check billing.

## Tests (offline)

```bash
shellcheck infra/gcp/*.sh
infra/gcp/test/run.sh   # needs bats-core, qemu-img and PyYAML (apt install bats qemu-utils python3-yaml)
```

CI runs both on changes under `infra/` or `tools/shell/` (`.github/workflows/infra-ci.yml`), with shellcheck pinned to 0.12; locally, `uvx --from shellcheck-py==0.12.0.1 shellcheck` gives the same results.

No test reaches GCP or the network. Tests of `gcloud` scripts run with the fake `gcloud` in `test/bin/` first on `PATH`. To test a new one, load `test/helpers.bash` in a `.bats` file and:

- declare each command the script may run, with its exact arguments: `expect_gcloud [--once] [--exit N] [--stdout TEXT] [--stderr TEXT] -- ARG...`;
- run the script, then check `gcloud_calls` (every command received, one per line) or `calls_in_order ARRAY_NAME...`;
- any command no test declared exits 97 and fails the test in teardown; declaring the same command twice is refused, unless the earlier declarations are `--once`: each `--once` answers one call, then the next declaration of that command answers (a failure, then a retry; see `test/vnc.bats`);
- for a script that passes `--metadata-from-file=KEY=PATH,...` with temp files, declare each path as `@` (`--metadata-from-file=ssh-keys=@,user-data=@`) and read the copy the fake kept of a declared call with `metadata_file KEY`.

See `test/setup-project.bats` for a worked example. A `.bats` file that needs both the fake `gcloud` and the fake `curl` (`test/cloudshell-vnc.bats`) loads both helpers and defines its own `setup` and `teardown`, calling `setup_fake_gcloud`/`setup_fake_curl` and `teardown_fake_curl`/`teardown_fake_gcloud`. Its websockify is faked through `CLOUDSHELL_VNC_PYTHON`, the interpreter the script runs `-m websockify` with. `test/up.bats` also runs real `git` on a throwaway checkout whose `origin` is the GitHub URL, rewritten by `url.<bare repo>.insteadOf` in a temp `HOME` to a local bare repo.

`builder-startup.sh` and `check-pin.sh` talk to the mirror and the metadata server through `curl`, so their tests put the fake `curl` in `test/curl-bin/` first on `PATH` instead (`test/curl-helpers.bash`: `serve URL FILE`, `go_offline`, `put_body URL`). The builder tests use real `gpg`, `sha256sum` and `qemu-img` (apt `qemu-utils`) on a tiny image signed by a throwaway key.
