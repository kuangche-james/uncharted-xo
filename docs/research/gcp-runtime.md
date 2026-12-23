# Research Note: GCP Runtime (`uncharted-xo`)

> **Superseded where it differs from the code.** What was built is in `infra/gcp/`. When to run `teardown.sh`, and what stays until then, is in [infra/gcp/README.md § After M4](../../infra/gcp/README.md#after-m4-retention-access-and-teardown).

> **Scope:** Running an Arch Linux + Omarchy + `expo/exact` (Rust) + Polars/Marimo PoC on Google Cloud Compute Engine with minimal monthly spend.

---

## 1. Target Project, Region & Free Tier Reality

- **GCP Project:** `uncharted-xo`
- **Target Region / Zone:** `us-central1` (Iowa, e.g., `us-central1-a`) — tier-1 low pricing and eligible for Google Cloud Always Free Compute Engine quotas.

### Always Free vs. PoC Workload Requirements
Google Cloud's **Always Free** tier for Compute Engine includes:
- 1 **non-preemptible** `e2-micro` VM (2 shared vCPUs, 1 GB RAM) in `us-central1`, `us-west1`, or `us-east1`
- Up to 30 GiB-months of `pd-standard` persistent disk storage
- 1 GB/month of North America egress (excluding China/Australia)

> **Free disk, probably:** the disk pricing page lists the first 30 GiB-month of standard provisioned space as free **per account**, with no `e2-micro` condition, so the 30 GB `pd-standard` boot disk of a Spot `e2-standard-4` is probably free (pricing page, unconfirmed: the Free Program page was not reachable). Estimates keep `~$1.20/month` (`~$0.04/GiB-month`) as the worst case; confirm on the first invoice ([gcp-guardrails.md § 3](gcp-guardrails.md)).

**Why `e2-micro` is insufficient for this PoC:**
- Compiling `expo/exact`'s Rust workspace (`vello`, `wgpu`, `taffy`, `winit`) alongside running a Wayland compositor (Hyprland), software Vulkan (Lavapipe), and multi-dataset Polars transforms requires substantially more than 1 GB RAM and will OOM on `e2-micro`.

---

## 2. Optimal Machine Profile

| Dimension | Choice | Rationale |
| :--- | :--- | :--- |
| **Provisioning Model** | **Spot VM** (`--provisioning-model=SPOT`) | 60–91% discount vs. on-demand; 30-second preemption notice. |
| **Termination Action** | `--instance-termination-action=STOP` | Preserves the 30 GB boot disk and incremental Cargo/uv caches on preemption so builds resume cleanly. |
| **Architecture** | **x86_64** | Upstream Omarchy (`basecamp/omarchy`) is **x86_64-only**; ARM (`t2a`/`c4a`) requires maintaining manual ports. |
| **Machine Type (Build & Full Console)** | `e2-standard-4` (4 vCPU, 16 GB RAM) | Comfortably handles Rust/Cargo compilation, Lavapipe rendering, and Polars LazyFrames (`~$0.012–$0.04/hr` Spot in `us-central1` vs. `~$0.134/hr` on-demand). |
| **Optional Post-Build Downsize** | `e2-medium` (2 vCPU, 4 GB RAM) | Once binaries are built, stop the VM and resize for light demo sessions (`~$0.01/hr` Spot). |
| **GPU Attachment** | **None** | Avoids L4/T4 GPU charges (`$0.35–$0.70/hr`); use Mesa Lavapipe (`vulkan-swrast`) on CPU instead. |

---

## 3. Storage & Custom Arch Linux Image Strategy

- **Boot Disk:** **`30 GB pd-standard`** (probably free per account per the pricing page, unconfirmed; `~$1.20/month`, `~$0.04/day` worst case at the standard `~$0.04/GiB-month` rate — feasible because we use **Omarchy-Lite** rather than the full desktop suite; bumpable to 40 GB only if Cargo `target/` runs tight). Avoid `pd-ssd` and `pd-balanced`.
- **No First-Party Arch Public Image:** GCE does not ship an official public Arch Linux image.
- **Image Pipeline (Ephemeral Spot Builder, disk route):** `infra/gcp/build-image.sh` ([#42](https://github.com/kuangche-james/uncharted-xo/issues/42); design and sources in [arch-image-builder.md](arch-image-builder.md)):
  1. Spin up a throwaway Debian Spot builder in `uncharted-xo` (`--instance-termination-action=DELETE`, `--max-run-duration=30m`, no service account) with a blank disk attached.
  2. The builder downloads the exactly pinned official `arch-boxes` cloud image, checks its signature and SHA256, and writes it raw onto the blank disk. Zero local Linux/QEMU needed on Windows and zero third-party image trust.
  3. Register the GCE image from that disk, pinned to `us-central1` so it avoids multi-region image storage rates (no GCS bucket):
     ```bash
     gcloud compute images create arch-base-xo \
       --project=uncharted-xo \
       --source-disk=<image-disk> --source-disk-zone=us-central1-a \
       --storage-location=us-central1
     ```
  4. **Immediately delete** the builder and the disk once `arch-base-xo` is created.
- **What the image holds:** the stock arch-boxes cloud image boots with **GRUB** and ships **cloud-init**. It has **no** `google-guest-agent`, **no** OS Login and **no** systemd-boot. cloud-init's GCE datasource reads the `ssh-keys` metadata once per instance, so `up.sh` passes the owner's key for `arch` at create time and connects with `gcloud compute ssh arch@omarchy-exact-poc --tunnel-through-iap`. cloud-init also grows the root partition to the 30 GB disk. The image's first-boot `pacman-init.service` rebuilds the keyring, and `omarchy/setup.sh` runs the full `pacman -Syu`.

---

## 4. Networking, Provisioning Tooling & Cost Traps Avoided

- **IAP TCP Tunneling (Zero Public Port 22):** The default network ships `default-allow-ssh` (`0.0.0.0/0`, `tcp:22`) and `default-allow-rdp` (`tcp:3389`); **delete both**, or the ephemeral IPv4 leaves port 22 public. Then allow SSH strictly from Google's Identity-Aware Proxy range (`35.235.240.0/20`) on target tag `exact-poc` (enable `iap.googleapis.com`; zero extra cost for SSH/VNC tunneling).
- **Ephemeral External IPv4:** `$0.0025/hr` on a Spot VM (`$0.005/hr` is the standard-VM rate, and the free IP hour does not apply to Spot) *only while the VM is running* (`$0.00/hr` while stopped) so `pacman`, `git`, and live Taipei API fetches reach the internet without Cloud NAT.
- **Avoid Unattached Static External IPs:** Reserving a static external IP while unattached incurs `~$0.01/hr` (`~$7.30/mo`) idle penalty.
- **Avoid Cloud NAT:** Minimum hourly gateway charges (`~$32/mo`) exceed the entire PoC budget.
- **Zero Public App Ports:** Keep `wayvnc` (`127.0.0.1:5900`), the Polars micro-API (`127.0.0.1:8787`), and Marimo (`127.0.0.1:2718`) bound strictly to loopback. Forward both ports over a single IAP SSH tunnel:
  ```bash
  gcloud compute ssh arch@omarchy-exact-poc --project=uncharted-xo --zone=us-central1-a \
    --tunnel-through-iap -- -L 5900:127.0.0.1:5900 -L 2718:127.0.0.1:2718
  ```
- **Provisioning Tooling (`gcloud` CLI + `wizard` scripts, no Terraform):** Use idempotent bash scripts under `infra/gcp/` (`build-image.sh`, `up.sh`, `stop.sh`, `teardown.sh`) rather than Terraform, avoiding extra state-file overhead for a single temporary PoC VM with an imperative image build.

---

## 5. Cost Guardrails & Monthly PoC Estimate

1. **Billing Budget Alert (NTD 100):** Configure an **NTD 100 (`100TWD`)** monthly budget alert on `uncharted-xo` triggering at 50%, 90%, and 100% (reaching NTD 100). On a TWD billing account, `infra/gcp/setup-project.sh` runs this for the owner ([#41](https://github.com/kuangche-james/uncharted-xo/issues/41)):
   ```bash
   gcloud billing budgets create \
     --billing-account=<BILLING_ACCOUNT_ID> \
     --display-name="uncharted-xo-ntd-100" \
     --calendar-period=month \
     --filter-projects=projects/uncharted-xo \
     --budget-amount=100TWD \
     --threshold-rule=percent=0.5 \
     --threshold-rule=percent=0.9 \
     --threshold-rule=percent=1.0 \
     --credit-types-treatment=exclude-all-credits
   ```
   - **API:** enable `billingbudgets.googleapis.com` (with `compute.googleapis.com` and `iap.googleapis.com`) before creating the budget.
   - **Currency:** a budget must be in the billing account's currency, which is fixed when the account is created; Google doesn't convert it. Check `gcloud billing accounts describe <BILLING_ACCOUNT_ID> --format='value(currencyCode)'` first. On a TWD account use `100TWD`; on a non-TWD billing account, use the equivalent amount in that currency, rounded down (about `3USD` on a USD account) ([#30](https://github.com/kuangche-james/uncharted-xo/issues/30)).
   - **Credits:** `--credit-types-treatment=exclude-all-credits` is required. The billing account has an active one-time credit, so without it net spend stays at zero and no alert fires ([#32](https://github.com/kuangche-james/uncharted-xo/issues/32)).
   - **Rights:** creating a budget needs Billing Account Administrator or Billing Account Costs Manager on the **billing account**, not a project role ([#33](https://github.com/kuangche-james/uncharted-xo/issues/33)).
   - Budgets are **alerts-only**: they do not stop VMs.
2. **GCE Instance Schedule:** Attach a nightly **stop-only** schedule in `us-central1` so forgotten sessions never run overnight (a scheduled start of a Spot VM can fail when capacity is short, so `up.sh` starts it by hand). The schedule runs as the Compute Engine service agent, which needs `roles/compute.instanceAdmin.v1` on the project, and may act up to 15 minutes late. `teardown.sh` deletes the VM before the schedule ([gcp-guardrails.md § 2](gcp-guardrails.md)).
3. **VM Idle Auto-Shutdown:** A `systemd` timer inside Arch runs `poweroff` when there has been no ESTABLISHED TCP connection on port 22 for 60 minutes. VNC and Marimo ride inside SSH, so port 22 covers them; sshd `ClientAliveInterval 60` / `ClientAliveCountMax 3` closes a sleeping laptop's session so it stops counting ([gcp-guardrails.md § 4](gcp-guardrails.md)).

### Estimated Monthly Spend (~20 Active PoC Hours/Month)

| Resource | Configuration | Est. Monthly Cost |
| :--- | :--- | :--- |
| Compute (`e2-standard-4` Spot) | 20 hrs active (`~$0.012–$0.04/hr`), stopped otherwise | `~$0.25 – $0.80` |
| Boot Disk (`30 GB pd-standard`) | Persistent across stops; probably free per account per the pricing page, unconfirmed (`~$0.04/GiB-mo` standard rate worst case) | `$0.00 – ~$1.20` |
| Custom Image (`arch-base-xo`) | Stored in `us-central1` (`~2–4 GB` compressed); delete after PoC | `~$0.10 – $0.20` |
| Ephemeral External IPv4 | 20 hrs active (`$0.0025/hr` Spot) | `~$0.05` |
| Egress (VNC + Marimo IAP tunnel) | Moderate PoC usage in `us-central1` | `~$0.00 – $0.50` |
| **Total (Active PoC Month)** | **Stopped between sessions** | **`~$0.40 – $2.75 / mo`** (`~$1.60 – $2.75` if the disk is billed) |
| **Post-PoC Teardown** | Delete VM, boot disk, and custom image via `teardown.sh` | **`$0.00 / mo`** |

---

## Primary Sources

- [Compute Engine Spot VMs Documentation](https://cloud.google.com/compute/docs/instances/spot)
- [Google Cloud Free Program (Always Free Compute Engine)](https://cloud.google.com/free/docs/free-cloud-features#compute)
- [Scheduling a VM Instance to Start and Stop](https://cloud.google.com/compute/docs/instances/schedule-instance-start-stop)
- [Compute Engine Custom Images & Storage Location](https://cloud.google.com/compute/docs/images/create-delete-deprecate-private-images)
- [Compute Engine Pricing (Disks & External IP)](https://cloud.google.com/compute/all-pricing)
- [arch-boxes (official Arch cloud images)](https://gitlab.archlinux.org/archlinux/arch-boxes) · [arch-image-builder.md](arch-image-builder.md) · [gcp-guardrails.md](gcp-guardrails.md)
