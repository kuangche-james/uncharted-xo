# infra/gcp

`gcloud` wizard scripts for the uncharted-xo GCP project. The owner runs every script from their own machine; agents write them and test them offline only ([#33](https://github.com/kuangche-james/uncharted-xo/issues/33)). Background: [docs/research/gcp-runtime.md](../../docs/research/gcp-runtime.md).

| Script | What it does | When |
| --- | --- | --- |
| `setup-project.sh` | Enables `compute`, `iap` and `billingbudgets`, then creates the NTD 100 budget alert (`uncharted-xo-ntd-100`). Safe to rerun. | Once, first step of the M2 bring-up |
| `build-image.sh [--replace]` | Builds the `arch-base-xo` image from the arch-boxes build pinned in `arch-boxes.pin`, on a throwaway Spot builder. Refuses if the image exists, unless `--replace`. | After `setup-project.sh`; again only to move to a newer pin |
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
3. The script polls that attribute for up to 30 minutes. On `ok`, it detaches the disk, deletes the builder, deletes the old image if `--replace` was given, runs `gcloud compute images create arch-base-xo --source-disk=… --storage-location=us-central1 --architecture=X86_64` with the build and SHA256 in its labels and description, and deletes the disk. It never uses `images import` or a bucket.
4. On any failure or Ctrl-C, a `trap` deletes the builder and the disk. Once the verified disk is detached, a later failure before `images create` succeeds (deleting the builder or the old image, or `images create` itself) keeps the disk and prints the commands to retry, starting with deleting the old image if it is still there. If only the final disk delete fails, the image is ready and the script prints the delete command.

The builder reports, then idles until the script deletes it. It doesn't power off, because guest attributes may not be readable once a VM has stopped.

### The pin

`arch-boxes.pin` holds the mirror, `ARCH_BOXES_BUILD`, `ARCH_BOXES_SHA256` and the key's primary fingerprint (`1B9A 1698 4A4E 8CB4 4871 2D2A E0B7 8BF4 326C 6F8F`). `arch-boxes.asc` is that key, copied from the [arch-boxes README](https://gitlab.archlinux.org/archlinux/arch-boxes). New builds appear on the 1st and 15th of each month, and Arch deletes them after about 90 days. When the pinned build is gone, `build-image.sh` stops and says to bump `ARCH_BOXES_BUILD`. `check-pin.sh` warns about two weeks earlier.

To bump: pick a build under <https://geo.mirror.pkgbuild.com/images/>, download its cloudimg `.qcow2` and `.qcow2.sig`, verify with `gpg --verify` against `arch-boxes.asc`, then write the build and `sha256sum` into `arch-boxes.pin`.

**The arch-boxes signing subkey expires on 2027-05-28.** After that date, new builds are signed with a renewed or new key. Re-copy `arch-boxes.asc` from the arch-boxes README, and update `ARCH_BOXES_FINGERPRINT` if the primary key changed.

## Tests (offline)

```bash
shellcheck infra/gcp/*.sh
infra/gcp/test/run.sh   # needs bats-core and qemu-img (apt install bats qemu-utils)
```

CI runs both on changes under `infra/` (`.github/workflows/infra-ci.yml`).

No test reaches GCP or the network. Tests of `gcloud` scripts run with the fake `gcloud` in `test/bin/` first on `PATH`. To test a new one, load `test/helpers.bash` in a `.bats` file and:

- declare each command the script may run, with its exact arguments: `expect_gcloud [--exit N] [--stdout TEXT] [--stderr TEXT] -- ARG...`;
- run the script, then check `gcloud_calls` (every command received, one per line);
- any command no test declared exits 97 and fails the test in teardown; declaring the same command twice is refused.

See `test/setup-project.bats` for a worked example.

`builder-startup.sh` and `check-pin.sh` talk to the mirror and the metadata server through `curl`, so their tests put the fake `curl` in `test/curl-bin/` first on `PATH` instead (`test/curl-helpers.bash`: `serve URL FILE`, `go_offline`, `put_body URL`). The builder tests use real `gpg`, `sha256sum` and `qemu-img` (apt `qemu-utils`) on a tiny image signed by a throwaway key.
