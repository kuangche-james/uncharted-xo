# Research Note: Which Builder Makes the `arch-base-xo` Image

> **Superseded where it differs from the code.** This is the research as done on 2026-12-07, kept as written. What was built is `infra/gcp/build-image.sh` (disk route, `DELETE` builder, no bucket; see `infra/gcp/README.md`) and [poc-plan.md § Milestone 2](../poc-plan.md#milestone-2-gcp-spot-vm--headless-omarchy-lite-desktop) deliverable 2.

> **Scope:** Choose the route `infra/gcp/build-image.sh` uses to produce the custom x86_64, unencrypted Arch Linux GCE image `arch-base-xo` (M2 deliverable 2, [#29](https://github.com/kuangche-james/uncharted-xo/issues/29)): converting the official Arch **`arch-boxes`** cloud image, or running **`GoogleCloudPlatform/compute-archlinux-image-builder`**. Constraints: `us-central1`, NTD 100 budget, an ephemeral ~10-minute Debian Spot builder VM, a temporary GCS bucket deleted afterwards, `gcloud` only, no third-party image trust.
>
> **Checked:** 2026-12-07. Sources were read from Git clones of the repositories, the GitHub web pages, and the `gcloud` 570.0.0 built-in reference. `gitlab.archlinux.org`, `aur.archlinux.org`, `archlinux.org`, the Arch mirrors, and `docs.cloud.google.com` were blocked from the research session; section 8 lists what that leaves unverified.

---

## 1. Verdict

**Use `arch-boxes`.** The Debian builder downloads the official, signed `Arch-Linux-x86_64-cloudimg` QCOW2, checks its signature against the pinned arch-boxes key, converts it to `disk.raw` with `qemu-img`, packs it as a `.tar.gz`, and uploads it to the temporary bucket. The workstation then runs `gcloud compute images create --source-uri=... --storage-location=us-central1`.

`compute-archlinux-image-builder` is not a viable route today:

- Its script fails at `pacstrap`, because the Google-hosted `[gce]` pacman repository it depends on now returns HTTP 403.
- It has had no functional change since September 2022.
- It assumes an Arch build host, not Debian.

**Cost of the choice.** Neither route gives a maintained `google-guest-agent` or OS Login on Arch today. With `arch-boxes`, **cloud-init** reads instance metadata instead (section 5). That changes how `up.sh` hands over SSH keys.

---

## 2. Route A: `archlinux/arch-boxes`

| Question | Finding |
| :--- | :--- |
| **Maintained?** | Yes. It is the official Arch project, canonical on `gitlab.archlinux.org/archlinux/arch-boxes`, with a read-only GitHub mirror at `github.com/archlinux/arch-boxes`. The mirror shows steady commits through **2025-12-14** ("Fix build with pacman-7.1"). Recent commits cover the move to the `fastly.mirror.pkgbuild.com` mirror, the removal of the mkinitcpio fallback image, and a Btrfs compression tweak. The README says images are "built daily and released fortnightly" by GitLab CI and synced to the mirrors under `images/`. Git tags stopped at `1.6.0` (2020); CI-dated builds replaced them. The canonical GitLab repo was not reachable, so its newest commit date is unconfirmed. |
| **Output** | `Arch-Linux-x86_64-cloudimg-<version>.qcow2` (`images/cloud-image.sh`): x86_64, **2 GiB** virtual disk, GPT. Partitions: 1 MiB BIOS boot, 300 MiB EFI system partition (FAT32), and the rest **Btrfs** root (`compress=zstd:1`) with a 512 MiB swapfile. **No LUKS.** |
| **Boot loader** | **GRUB, hybrid:** `grub-install --target=i386-pc` plus `--target=x86_64-efi --removable`. Kernel command line: `net.ifnames=0 console=tty0 console=ttyS0,115200`, with a serial GRUB terminal. The initramfs is built **without** the `autodetect` hook, so `virtio_scsi` and the other virtio modules are present. GCE can boot it with legacy BIOS (the default) or UEFI. |
| **Cloud agent** | Ships **`cloud-init`** with `cloud-guest-utils` (growpart) and `gptfdisk`. Also `qemu-guest-agent`, `openssh`, `sudo`, `systemd-networkd`/`resolved`/`timesyncd`, and a first-boot `pacman-init.service` that rebuilds the keyring. **No** `google-guest-agent` and **no** OS Login. |
| **Trust** | CI detach-signs every published file with the arch-boxes key `1B9A 1698 4A4E 8CB4 4871 2D2A E0B7 8BF4 326C 6F8F` (`arch-boxes@archlinux.org`). The key is printed in the README. Its signing subkey **expires 2027-05-28**. A `.SHA256` file is also published. This is first-party Arch, not a third-party image. |
| **Runs on a Debian builder?** | Yes, for **conversion**. Rebuilding with `build.sh` needs an Arch host (`pacstrap`, the host pacman cache), but converting needs only Debian packages: `qemu-utils` (`qemu-img`), `gpg`/`gpgv`, `curl`, and `tar`. The working set is the QCOW2, a sparse 2 GiB `disk.raw`, and the `.tar.gz`, which fits easily on a default 10 GB builder boot disk. |
| **Retention** | CI deletes GitLab package-registry builds older than **90 days** (the `cleanup` job). Pin a dated build in `build-image.sh`, and expect to bump the pin if a build is rebuilt after a long gap. |

---

## 3. Route B: `GoogleCloudPlatform/compute-archlinux-image-builder`

| Question | Finding |
| :--- | :--- |
| **Maintained?** | **Effectively no.** The repo is not archived and has no GitHub releases. The last functional commits date from **2022-09-10** (switch to systemd-boot, uppercase VFAT label). The only later commit, **2026-01-05**, migrated the docs from `gsutil` to `gcloud storage`. Google's last public image is `arch-v20220910` in project `arch-linux-gce` (`current-images.txt`). The README says "Google Inc. does not provide any support, guarantees, or warranty". |
| **Broken dependency** | `build-arch-gce` runs `pacstrap ... google-compute-engine` from a `[gce]` repo at `https://storage.googleapis.com/arch-linux-gce/repo`, with `SigLevel = Optional TrustAll` (unsigned packages). On 2026-12-07, `.../repo/gce.db` and `gce.db.tar.gz` returned **403 AccessDenied** to anonymous callers, while a known public GCS object returned 206 in the same check. Open issue **#54**, "Permission denied on GCE repository" (2025-12-20), reports the same 403 at `pacstrap`. A collaborator replied (2026-01-05) that he had left Google, no longer had access to the GCP project, and that the packages could "in theory" be built from the AUR. No fix has landed. |
| **Output (if repaired)** | `arch-vYYYYMMDD.tar.gz` containing a **10 GiB** sparse `disk.raw`: GPT, 300 MiB ESP plus ext4 root, **systemd-boot (UEFI only)**, no LUKS. It sets serial console logging, NTP from `metadata.google.internal`, `dhclient@eth0`, `systemd-repart`/`growfs` root growth, and SSH with password and root login disabled. The README's import command adds `--guest-os-features=GVNIC,UEFI_COMPATIBLE,VIRTIO_SCSI_MULTIQUEUE`. |
| **Runs on a Debian builder?** | **Not as written.** The script needs root, `pacstrap`/`arch-chroot`, the host's `/etc/pacman.conf` and keyring (it copies `/etc/pacman.conf`), plus `dosfstools`, `e2fsprogs`, and `gawk` with `-i inplace`. The README's dependency line is `pacman -S arch-install-scripts dosfstools e2fsprogs`. On Debian you would first have to set up an Arch bootstrap chroot, and then drop or replace the dead `[gce]` repo. That leaves a fork to maintain, not a builder to run. |

---

## 4. The GCE Side: `images create`, Not `images import`

- **`gcloud compute images import` is deprecated.** In `gcloud` 570, the reference marks it "(DEPRECATED)". It now **requires** a `--cmd-deprecated` flag whose text says the command "will be removed by December 31, 2025", and it points to `gcloud migration vms image-imports`. It runs through **Cloud Build**, which needs its own service account set-up. Its `--os` list has no Arch, so Arch could only go through as `--data-disk`, which skips the translation step anyway. **Do not use it.**
- **`gcloud compute images create --source-uri=gs://...`** takes "a gzip-compressed tarball whose name ends in `.tar.gz`" holding raw disk data. Google's own Arch builder packs it as `tar --sparse -czf <name>.tar.gz disk.raw`; the member must be named `disk.raw`. The flags that matter here:
  - `--storage-location=us-central1`: without it, "the multi-region location closest to the source is chosen automatically".
  - `--architecture=X86_64`.
  - `--guest-os-features=...`: allowed values include `UEFI_COMPATIBLE`, `VIRTIO_SCSI_MULTIQUEUE`, and `GVNIC`. For the hybrid arch-boxes image, `UEFI_COMPATIBLE` is optional. Leave Secure Boot off, because the image's GRUB is not signed for it.
- **No-bucket alternative (first-party, and simpler):** `images create` also accepts `--source-disk` and `--source-disk-zone`. The builder could `qemu-img convert -O raw` straight onto an attached blank `pd-standard` disk, and the workstation would then create the image from that disk. That removes both the bucket and the tarball. See section 8, question 1.

### What the temporary `us-central1` bucket holds

Exactly **one object**, `arch-base-xo-<build>.tar.gz`, which wraps a single sparse `disk.raw` (2 GiB virtual). Create the bucket with `--location=us-central1` and delete it with `gcloud storage rm --recursive gs://<bucket>` right after `images create` returns. The builder needs write access to the bucket: `--scopes=storage-rw` plus an IAM grant on that one bucket.

---

## 5. Guest Environment on Arch (Both Routes)

- **Google's guest environment is active upstream, but not packaged for Arch by Google.**
  - `GoogleCloudPlatform/guest-agent` (last commit 2026-12-01) and `GoogleCloudPlatform/guest-oslogin` (last commit 2026-12-04) ship only DEB, RPM, and Googet packaging.
  - The agent now comes with a second plugin-manager unit, `google-guest-agent-manager`, whose source lives in a separate repo, `GoogleCloudPlatform/google-guest-agent`.
  - On Arch, these components were only ever packaged in the AUR, which Google's dead `[gce]` repo used to mirror. Those AUR pages could not be opened from the research session.
  - Building the agent (Go 1.26, two repos) and OS Login (C++/Make, PAM/NSS) from source on the VM is possible, but it is maintenance this PoC does not need.
- **cloud-init covers what the PoC needs.**
  - `GCE` is in cloud-init's default datasource list.
  - Its GCE datasource reads instance and project `ssh-keys` (unless `block-project-ssh-keys` is set) and the instance `user-data` attribute.
  - It installs only keys whose user is `cloudinit` or the distro's default user, which is `arch` on Arch.
  - The `ssh` module runs **once per instance**. Keys added to metadata later are not picked up; that dynamic pickup is the guest agent's job.
- **Consequence for IAP SSH.** `up.sh` must place the key at create time, with `--metadata=ssh-keys=arch:$(cat ~/.ssh/google_compute_engine.pub)` or a `user-data` cloud-config. Connect with `gcloud compute ssh arch@<vm> --tunnel-through-iap`, reusing that same key. Do not enable OS Login: there is no OS Login module on the image to honor it.

---

## 6. Recommended `build-image.sh` Flow (sketch)

```bash
# Workstation (gcloud only)
gcloud storage buckets create gs://$BUCKET --project=uncharted-xo --location=us-central1 --uniform-bucket-level-access
gcloud compute instances create arch-builder --project=uncharted-xo --zone=us-central1-a \
  --machine-type=e2-standard-2 --image-family=debian-12 --image-project=debian-cloud \
  --provisioning-model=SPOT --instance-termination-action=STOP --max-run-duration=30m \
  --scopes=storage-rw --metadata=bucket=$BUCKET,build=$ARCH_BOXES_BUILD \
  --metadata-from-file=startup-script=infra/gcp/builder-startup.sh
# builder-startup.sh (runs as root on Debian):
#   apt-get install -y qemu-utils gpg curl
#   curl -fLO <mirror>/images/<build>/Arch-Linux-x86_64-cloudimg-<build>.qcow2{,.sig}
#   gpgv --keyring ./arch-boxes.gpg *.qcow2.sig *.qcow2   # key 1B9A...6F8F pinned in the repo
#   qemu-img convert -f qcow2 -O raw *.qcow2 disk.raw
#   tar --sparse -czf arch-base-xo.tar.gz disk.raw
#   gcloud storage cp arch-base-xo.tar.gz gs://$BUCKET/
# Workstation: wait for the object, then
gcloud compute images create arch-base-xo --project=uncharted-xo \
  --source-uri=gs://$BUCKET/arch-base-xo.tar.gz --storage-location=us-central1 \
  --architecture=X86_64 --guest-os-features=UEFI_COMPATIBLE,VIRTIO_SCSI_MULTIQUEUE
gcloud compute instances delete arch-builder --zone=us-central1-a --quiet
gcloud storage rm --recursive gs://$BUCKET
```

- **Time:** one apt install, one download of a few hundred MB from a CDN mirror, and a 2 GiB conversion. This should fit inside the ~10-minute window, but it has not been measured; the mirror was blocked.
- **No SSH to the builder:** the Debian image's metadata script runner runs the startup script.
- **Guardrail:** `--max-run-duration=30m` makes a forgotten builder stop itself.
- **No local QEMU:** `qemu-img` runs on the builder, not the Windows workstation.
- **Network:** the builder needs an ephemeral external IPv4 to reach the Arch mirror. It needs no inbound firewall rule.
- **Cost:** the builder costs a few cents at most for about 15 minutes of `e2-standard-2` Spot with a 10 GB disk. The bucket holds about 1 GB for minutes. Image storage follows `docs/research/gcp-runtime.md` §5.

---

## 7. What the Image Holds vs What `up.sh` Installs

- **Stock arch-boxes cloud image (no changes in `build-image.sh`):** `base`, `linux`, GRUB, Btrfs, `openssh`, `sudo`, `cloud-init` with growpart, systemd-networkd and resolved, first-boot keyring set-up, and serial console.
- **The image does not hold:** `google-guest-agent`, OS Login, systemd-boot. `docs/research/gcp-runtime.md` §3 says the image would have these, and it is wrong on all three for this route (section 8, question 3).
- **On the 30 GB boot disk, cloud-init grows the partition** (growpart) and then the filesystem (`resize_rootfs`, the default). The image itself stays 2 GiB, which keeps image storage small.
- **`up.sh` installs everything else at first boot,** through `user-data` (cloud-config: `arch` user and key, `pacman -Syu`, the Omarchy-Lite package list) or through the `omarchy/` set-up script run over IAP SSH. This includes the post-boot `archlinux-keyring` sync from `gcp-runtime.md` §3.

---

## 8. Open Questions & Unverified Points

1. **Bucket or disk?** `images create --source-disk` (section 4) removes the GCS bucket and the tarball entirely. Should `build-image.sh` use it instead of the bucket that `poc-plan.md` M2 deliverable 2 names?
2. **Run the builder Spot with `STOP` or `DELETE`?** The invariant says Spot VMs stop. A builder that is always deleted could use `--instance-termination-action=DELETE`.
3. **Fix the docs:** `gcp-runtime.md` §3 and `omarchy-headless-wayland.md` §1 assume `google-guest-agent`, OS Login, and systemd-boot. If this note is accepted, update them to cloud-init, `arch@` SSH keys, and GRUB.
4. **Unverified because the hosts were blocked:**
   - The exact mirror path and file size of the cloud image (`images/<build>/` vs `images/latest/`).
   - The newest arch-boxes commit on GitLab.
   - The AUR state of `google-guest-agent` and OS Login.
   - The Google Cloud manual-import page's wording on the tar format (`--format=oldgnu`), whole-GB disk sizes, and supported boot modes. Both candidate disks, 2 GiB and 10 GiB, are whole GiB.

   Recheck these on the builder's first run.

---

## Primary Sources

- [archlinux/arch-boxes (canonical, GitLab)](https://gitlab.archlinux.org/archlinux/arch-boxes): `README.md`, `build.sh`, `images/base.sh`, `images/cloud-image.sh`, `.gitlab-ci.yml`
- [archlinux/arch-boxes (read-only GitHub mirror)](https://github.com/archlinux/arch-boxes)
- [GoogleCloudPlatform/compute-archlinux-image-builder](https://github.com/GoogleCloudPlatform/compute-archlinux-image-builder): `README.md`, `build-arch-gce`, `maintaining.md`, `current-images.txt`
- [compute-archlinux-image-builder issue #54: "Permission denied on GCE repository"](https://github.com/GoogleCloudPlatform/compute-archlinux-image-builder/issues/54)
- [`[gce]` repo database (403 on 2026-12-07)](https://storage.googleapis.com/arch-linux-gce/repo/gce.db)
- [gcloud compute images create reference](https://cloud.google.com/sdk/gcloud/reference/compute/images/create), read from the `gcloud` 570.0.0 built-in `--help`
- [gcloud compute images import reference (deprecated)](https://cloud.google.com/sdk/gcloud/reference/compute/images/import)
- [gcloud compute instances create reference](https://cloud.google.com/sdk/gcloud/reference/compute/instances/create) (`--max-run-duration`, `--instance-termination-action`, `--scopes`)
- [Compute Engine: Import a boot disk image manually](https://cloud.google.com/compute/docs/import/import-existing-image)
- [GoogleCloudPlatform/guest-agent](https://github.com/GoogleCloudPlatform/guest-agent) and [GoogleCloudPlatform/guest-oslogin](https://github.com/GoogleCloudPlatform/guest-oslogin)
- [canonical/cloud-init: `DataSourceGCE.py`, `config/cloud.cfg.tmpl`, `settings.py`, `cc_ssh.py`](https://github.com/canonical/cloud-init)
