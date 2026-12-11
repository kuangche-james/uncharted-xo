# Research Note: GCP Runtime (`uncharted-xo`)

> **Scope:** Running an Arch Linux + Omarchy + `expo/exact` (Rust) + Polars/Marimo PoC on Google Cloud Compute Engine with minimal monthly spend.

---

## 1. Target Project, Region & Free Tier Reality

- **GCP Project:** `uncharted-xo`
- **Target Region / Zone:** `us-central1` (Iowa, e.g., `us-central1-a`) — tier-1 low pricing and eligible for Google Cloud Always Free Compute Engine quotas.

### Always Free vs. PoC Workload Requirements
Google Cloud's **Always Free** tier for Compute Engine includes:
- 1 **non-preemptible** `e2-micro` VM (2 shared vCPUs, 1 GB RAM) in `us-central1`, `us-west1`, or `us-east1`
- Up to 30 GB-months of `pd-standard` persistent disk storage (**bundled strictly with that non-preemptible `e2-micro` instance**)
- 1 GB/month of North America egress (excluding China/Australia)

> **Important Free Tier rule:** Attaching a `pd-standard` disk to an `e2-standard-4` or any **Spot/preemptible VM** is **not** covered by the Always Free disk allowance — it bills at standard `pd-standard` rates (`~$0.04/GiB-month`).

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

- **Boot Disk:** **`30 GB pd-standard`** (`~$1.20/month`, `~$0.04/day` at standard `~$0.04/GiB-month` rate — feasible because we use **Omarchy-Lite** rather than the full desktop suite; bumpable to 40 GB only if Cargo `target/` runs tight). Avoid `pd-ssd` and `pd-balanced`.
- **No First-Party Arch Public Image:** GCE does not ship an official public Arch Linux image.
- **Recommended Image Pipeline (Ephemeral Spot Builder):**
  1. Spin up an ephemeral ~10-minute Debian Spot builder VM in `uncharted-xo` to convert official Arch `arch-boxes` (or run [`GoogleCloudPlatform/compute-archlinux-image-builder`](https://github.com/GoogleCloudPlatform/compute-archlinux-image-builder)) into `disk.raw.tar.gz` with `google-guest-agent`, `google-compute-engine-oslogin`, and `systemd-boot` enabled. Zero local Linux/QEMU needed on Windows and zero third-party image trust.
  2. Upload the archive to a temporary regional GCS bucket in `us-central1`.
  3. Register the GCE image pinned to `us-central1` so it avoids multi-region image storage rates:
     ```bash
     gcloud compute images create arch-base-xo \
       --project=uncharted-xo \
       --source-uri=gs://<temp-bucket>/arch-disk.tar.gz \
       --storage-location=us-central1
     ```
  4. **Immediately delete** both the ephemeral builder VM and the temporary GCS tarball/bucket once `arch-base-xo` is created.
  5. Post-boot, immediately sync keys and packages:
     ```bash
     sudo pacman -Syy archlinux-keyring && sudo pacman -Syyuu
     ```

---

## 4. Networking, Provisioning Tooling & Cost Traps Avoided

- **IAP TCP Tunneling (Zero Public Port 22):** Block inbound TCP `22` from `0.0.0.0/0` and allow SSH strictly from Google's Identity-Aware Proxy range (`35.235.240.0/20`) on target tag `exact-poc` (enable `iap.googleapis.com`; zero extra cost for SSH/VNC tunneling).
- **Ephemeral External IPv4:** `~$0.005/hr` *only while the VM is running* (`$0.00/hr` while stopped) so `pacman`, `git`, and live Taipei API fetches reach the internet without Cloud NAT.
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
   - **Currency:** a budget must be in the billing account's currency, which is fixed when the account is created; Google doesn't convert it. Check `gcloud billing accounts describe <BILLING_ACCOUNT_ID> --format='value(currencyCode)'` first. On a TWD account use `100TWD`; on any other account use the equivalent of NTD 100 in that currency, rounded down (about `3USD` on a USD account) ([#30](https://github.com/kuangche-james/uncharted-xo/issues/30)).
   - **Credits:** `--credit-types-treatment=exclude-all-credits` is required. The billing account has an active one-time credit, so without it net spend stays at zero and no alert fires ([#32](https://github.com/kuangche-james/uncharted-xo/issues/32)).
   - **Rights:** creating a budget needs Billing Account Administrator or Billing Account Costs Manager on the **billing account**, not a project role ([#33](https://github.com/kuangche-james/uncharted-xo/issues/33)).
   - Budgets are **alerts-only**: they do not stop VMs.
2. **GCE Instance Schedule:** Attach a nightly stop schedule in `us-central1` so forgotten sessions never run overnight.
3. **VM Idle Auto-Shutdown:** Add a lightweight `systemd` timer inside Arch to `poweroff` after 60 minutes with no active SSH or VNC session.

### Estimated Monthly Spend (~20 Active PoC Hours/Month)

| Resource | Configuration | Est. Monthly Cost |
| :--- | :--- | :--- |
| Compute (`e2-standard-4` Spot) | 20 hrs active (`~$0.012–$0.04/hr`), stopped otherwise | `~$0.25 – $0.80` |
| Boot Disk (`30 GB pd-standard`) | Persistent across stops (`~$0.04/GiB-mo` standard rate; `~$0.04/day`) | `~$1.20` |
| Custom Image (`arch-base-xo`) | Stored in `us-central1` (`~2–4 GB` compressed); delete after PoC | `~$0.10 – $0.20` |
| Ephemeral External IPv4 | 20 hrs active (`~$0.005/hr`) | `~$0.10` |
| Egress (VNC + Marimo IAP tunnel) | Moderate PoC usage in `us-central1` | `~$0.00 – $0.50` |
| **Total (Active PoC Month)** | **Stopped between sessions** | **`~$1.70 – $3.00 / mo`** |
| **Post-PoC Teardown** | Delete VM, boot disk, and custom image via `teardown.sh` | **`$0.00 / mo`** |

---

## Primary Sources

- [Compute Engine Spot VMs Documentation](https://cloud.google.com/compute/docs/instances/spot)
- [Google Cloud Free Program (Always Free Compute Engine)](https://cloud.google.com/free/docs/free-cloud-features#compute)
- [Scheduling a VM Instance to Start and Stop](https://cloud.google.com/compute/docs/instances/schedule-instance-start-stop)
- [Compute Engine Custom Images & Storage Location](https://cloud.google.com/compute/docs/images/create-delete-deprecate-private-images)
- [Compute Engine Pricing (Disks & External IP)](https://cloud.google.com/compute/all-pricing)
- [GoogleCloudPlatform/compute-archlinux-image-builder](https://github.com/GoogleCloudPlatform/compute-archlinux-image-builder)
