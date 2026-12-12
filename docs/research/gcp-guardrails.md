# Research Note: How the M2 GCP Guardrails Work

> **Superseded where it differs from the code.** This is the research as done on 2026-12-07, kept as written. What was built is in `infra/gcp/` (`up.sh`, `teardown.sh`, `setup-project.sh`) and [poc-plan.md § Milestone 2](../poc-plan.md#milestone-2-gcp-spot-vm--headless-omarchy-lite-desktop) deliverables 1 and 3.

> **Scope:** The four cost and access guardrails in [M2 deliverables 1 and 3](../poc-plan.md#milestone-2-gcp-spot-vm--headless-omarchy-lite-desktop): the NTD 100 billing budget alert, the nightly GCE Instance Schedule, the systemd 60-minute idle `poweroff`, and IAP-only SSH. It also covers what a stopped Spot VM still bills. Answers [#30](https://github.com/kuangche-james/uncharted-xo/issues/30). Researched 2026-12-07.

> **Source access:** `docs.cloud.google.com` was blocked from the research sandbox. Facts marked **[CLI]** come from the local `gcloud` 570.0.0 `--help` text. **[API]** marks the live Google API discovery documents (`billingbudgets` v1 revision 20261201, `cloudbilling` v1, `compute` v1 revision 20261130). **[Pricing]** marks the `cloud.google.com` pricing pages, fetched as HTML. **[Src]** marks upstream source or man pages. **[Docs]** marks a `docs.cloud.google.com` page read through search-engine excerpts only. Re-read the **[Docs]** facts on the live page before `up.sh` depends on them.

---

## 1. Billing Budget: Currency, Thresholds and Recipients

### 1.1 The budget amount must be in the billing account's currency

- **The rule.** `--budget-amount`: *"If a currency type is included, it must be the currency associated with the billing account. If excluded, the currency used will be the currency associated with the billing account."* **[CLI]** The API says the same: `currency_code` *"is optional. If specified when creating a budget, it must match the currency of the billing account."* On update it must match the budget's existing currency. **[API]**
- **The account currency is fixed.** `BillingAccount.currencyCode`: *"Billing account currency is determined at the time of billing account creation and cannot be updated subsequently."* **[API]** The account currency follows the country of the billing address, and you cannot pick another currency. To bill in a different currency you need a new Cloud Billing account. Taiwan is listed as billing in `TWD`. **[Docs: currency, modify-billing-account]**
- **Answer.** No: you cannot set a budget of `100TWD` on a USD billing account. The API rejects the mismatched currency, and Google does not convert it for you. There are two options:
  1. If the account currency is `TWD` (an account created with a Taiwan billing address), `--budget-amount=100TWD` works as written.
  2. If the account currency is `USD`, set the USD equivalent of NTD 100 (about US$3 at the rate on the day; round **down**, for example `--budget-amount=3USD`). Record the rate you used in the script.
- **Check before creating the budget.** Read the account currency first and choose the amount from it:
  ```bash
  gcloud billing accounts describe "$BILLING_ACCOUNT_ID" --format='value(currencyCode)'
  ```
  You can leave the currency off (`--budget-amount=100`), but then the number is read in the account's currency. On a USD account that means US$100, which is about 30 times the intended cap.

### 1.2 Thresholds (50%, 90%, 100%)

- `--threshold-rule=[basis=BASIS],[percent=PERCENT]` can be repeated. `percent` is between 0.0 and 1.0 (0.5 means 50%), and *"an alert is sent for anything above the value set."* `basis` is `current-spend` (the default) or `forecasted-spend`. **[CLI]**
- Threshold rules are *required* for email alerts. **[API]**
- `--calendar-period=month` resets the budget each calendar month. **[CLI]**
- `--filter-projects=projects/uncharted-xo` limits the budget to the PoC project. **[CLI]**

### 1.3 Who gets the email

- **Default recipients.** Alerts go to users with the **Billing Account Administrator** and **Billing Account User** roles on the billing account. `--disable-default-iam-recipients` turns this off. **[CLI]**
- **Extra recipients.** `--notifications-rule-monitoring-notification-channels` adds up to 5 Cloud Monitoring **email** channels. You must create the channels first. Slack, SMS and PagerDuty channels are not supported. **[CLI, API]**
- **Project Owners.** The API can also email project Owners (`enableProjectLevelRecipients`, single-project budgets only). GA `gcloud` 570 has no flag for this. **[API, CLI]** For a solo owner who already holds Billing Account Administrator, the default recipients are enough.

### 1.4 What a budget does not do

- **It does not cap spend.** Setting a budget *"does not cap Google Cloud … usage or spending."* Cost data usually arrives within a day but *"can sometimes take more than 24 hours"*. **[Docs: budgets]** Treat the alert as a lagging alarm, not a kill switch.
- **New spend-cap budgets don't apply here.** The v1 API now has a `spendCap` mode that *"pause[s] usage of the specified service"*. **[API]** It requires exactly one project, exactly one service from an eligible list, and fixed thresholds of 50/80/100% current spend, with no Pub/Sub topics and no custom channels. **[API]** The eligible list currently names Gemini API, Agent Platform (Vertex AI), Cloud Run and Cloud Run functions. It does **not** include Compute Engine, and enforcement leaves persistent compute running. **[Docs: budgets-spend-caps]** Spend caps cannot stop the PoC VM, so the alert-only budget plus the on-VM guardrails stay the plan.
- **Credits hide spend.** By default `--credit-types-treatment` is `include-all-credits`: credits are *subtracted* from cost before thresholds are checked. **[CLI, API]** On a free-trial or promo-credit account the net spend stays near zero, so **no alert would ever fire**. Pass `--credit-types-treatment=exclude-all-credits` so the alerts track gross spend.

### 1.5 Corrected command

```bash
CUR=$(gcloud billing accounts describe "$BILLING_ACCOUNT_ID" --format='value(currencyCode)')
case "$CUR" in
  TWD) AMOUNT=100TWD ;;
  USD) AMOUNT=3USD ;;            # NTD 100 rounded down; record the rate used
  *)   echo "Billing currency $CUR: set AMOUNT by hand" >&2; exit 1 ;;
esac
gcloud billing budgets create \
  --billing-account="$BILLING_ACCOUNT_ID" \
  --display-name="uncharted-xo-ntd-100" \
  --calendar-period=month \
  --filter-projects=projects/uncharted-xo \
  --budget-amount="$AMOUNT" \
  --credit-types-treatment=exclude-all-credits \
  --threshold-rule=percent=0.5 \
  --threshold-rule=percent=0.9 \
  --threshold-rule=percent=1.0
```

The API reference names the `billingbudgets.googleapis.com` API, which must be enabled. **[CLI]** M2 deliverable 1 lists only `compute`, `storage` and `iap`, so add `billingbudgets.googleapis.com` to that list.

---

## 2. GCE Instance Schedules on a Spot VM

- **What a schedule is.** It is a regional resource policy with an optional `--vm-start-schedule` and an optional `--vm-stop-schedule`, both in unix-cron format. The `--timezone` takes a tz-database name. **[CLI, API]** A stop-only schedule is allowed.
  ```bash
  gcloud compute resource-policies create instance-schedule uncharted-xo-nightly-stop \
    --region=us-central1 --timezone=Asia/Taipei \
    --vm-stop-schedule="0 1 * * *" \
    --description="Stop forgotten PoC sessions at 01:00 Taipei"
  gcloud compute instances add-resource-policies omarchy-exact-poc \
    --zone=us-central1-a --resource-policies=uncharted-xo-nightly-stop
  ```
- **Limits.** A schedule attaches only to VMs in its own region. A VM can have only one schedule. Operations can run **up to 15 minutes late**. Schedules cannot stop VMs with Local SSD. A scheduled start is not guaranteed when capacity is short. **[Docs: schedule-instance-start-stop]**
- **Spot VMs.** None of the sources reached list a Spot-specific restriction on instance schedules, so the general rules apply. A stopped (TERMINATED) Spot VM is not preempted, and restarting it resets preemption. **[Docs: spot, schedule-instance-start-stop]** A scheduled *start* of a Spot VM can fail when Spot capacity is short. Use a **stop-only** schedule as the backstop and start the VM by hand with `up.sh`.
- **IAM.** The schedule runs as the **Compute Engine Service Agent** (`service-PROJECT_NUMBER@compute-system.iam.gserviceaccount.com`). That agent needs `compute.instances.start` and `compute.instances.stop`. The schedule guide recommends granting it **Compute Instance Admin (v1)** on the project. Grant the role to the service agent, not to your user. If the permission is revoked later, the schedule fails silently. **[Docs: schedule-instance-start-stop]**
  ```bash
  PROJECT_NUMBER=$(gcloud projects describe uncharted-xo --format='value(projectNumber)')
  gcloud projects add-iam-policy-binding uncharted-xo \
    --member="serviceAccount:service-${PROJECT_NUMBER}@compute-system.iam.gserviceaccount.com" \
    --role=roles/compute.instanceAdmin.v1
  ```
- **Teardown order.** Delete the VM before the resource policy. The VM is what the policy is attached to.

---

## 3. What a Stopped Spot VM Still Bills

| Item | While RUNNING | While STOPPED (TERMINATED) | Source |
| :--- | :--- | :--- | :--- |
| vCPU / memory | Spot rate | **Not charged** | [Docs: instance-lifecycle] |
| `30 GB pd-standard` boot disk | Billed | **Still billed**, the same as an unattached disk. Rate $0.000054795/GiB-hour (about $0.04/GiB-month, so about $1.20/month for 30 GiB); see the free-tier note below | [Pricing: disks], [Docs: instance-lifecycle] |
| `arch-base-xo` custom image | Billed | **Still billed** until deleted. Image storage $0.000068493/GiB-hour (about $0.05/GiB-month) | [Pricing: disks] |
| Ephemeral external IPv4 | **$0.0025/hour** on Spot/preemptible VMs ($0.005 on standard VMs) | **Not charged.** *"When the instance is stopped … Google Cloud releases the ephemeral IP address."* | [Pricing: network] |
| Static external IPv4 (not used) | | A static IP *"is in use if it is associated with a VM instance whether the instance is running or stopped"*; unassigned static IPs cost $0.01/hour | [Pricing: network] |

- **The IP changes on every start.** A stopped VM **does not keep** its ephemeral IP, and gets a new one on restart. **[Pricing: network, Docs: instance-lifecycle]** Nothing in the PoC should pin the VM's public IP. IAP SSH addresses the VM by name, so it is unaffected.
- **Free IP hour.** The one free IP hour per month applies to *"standard VM instances"* only, not Spot. **[Pricing: network]**
- **Disk free tier.** The pricing page shows the Standard provisioned space SKU as *"0 gibibyte month to 30 gibibyte month: $0.00 (Free) … per 1 month / account"*. The page does not tie this tier to an `e2-micro`. **[Pricing: disks]** The Free Program page, which owns the rule, was not reachable. So the 30 GB disk *may* be free in `us-central1`. Keep the $1.20/month in the estimate as the conservative case, and check the first invoice.

---

## 4. Idle Detection for the 60-Minute `poweroff`

### 4.1 A guest `poweroff` counts as STOPPED

The stop guide lists `sudo shutdown -h now` and `sudo poweroff` inside the guest as supported ways to stop a VM. The VM goes through STOPPING to **TERMINATED** and stays there until something starts it. **[Docs: stop-start-instance, instance-lifecycle]** TERMINATED VMs are not charged for vCPU/memory (§3). Automatic restart does not apply after a manual shutdown from inside the guest. **[Docs: host-maintenance-overview]** A guest `poweroff` therefore stops compute and IP charges, the same as `stop.sh`.

### 4.2 Why `logind` `IdleAction=poweroff` is the wrong tool

`IdleAction=` acts *"after all sessions report that they are idle, no idle inhibitor lock is active, and subsequently, the time configured with `IdleActionSec=` … has expired."* **[Src: logind.conf(5)]** The systemd `main` source shows how each session reports idle (`session_get_idle_hint()` in `src/login/logind-session.c`, `manager_get_idle_hint()` in `logind-core.c`). **[Src]**

- **SSH with a terminal (TTY session).** Idle is based on the terminal's last-access time compared with `IdleActionSec`. A `gcloud compute ssh … -L 5900:… -L 2718:…` session whose shell sits untouched while the owner uses VNC or Marimo looks **idle**. logind would power the VM off **during an active VNC session**.
- **SSH without a terminal (`ssh -N`).** This is neither a terminal nor a graphical session, so it reports **never idle**. One forgotten tunnel blocks `IdleAction` forever.
- **Graphical sessions.** These report only the hint the compositor sets. If headless Hyprland runs inside a logind session and nothing sets the hint, it blocks `IdleAction` forever.
- **No sessions.** With no sessions and no idle inhibitor, the system counts as idle from logind's start.

### 4.3 Recommended signal: established SSH connections on port 22

All access goes through IAP to `sshd` on port 22. `wayvnc` (`:5900`), Marimo (`:2718`) and the API (`:8787`) are bound to loopback, so they are reachable only through `ssh -L`. That makes **"is any TCP connection to port 22 established?"** a complete signal for "a human is connected." IAP connections reach `sshd` from `35.235.240.0/20`. **[Docs: using-tcp-forwarding]**

Proposed design (still to be built; the parts below come from the sources above):

- A `poweroff-idle.timer` runs `OnBootSec=5min` and `OnUnitActiveSec=5min`. Its oneshot service does this:
  1. If `ss -Htn state established '( sport = :22 )'` returns any rows, it touches `/run/uncharted-xo/last-active`.
  2. If that file (or, when it is missing, boot time) is 60 minutes or more in the past, it runs `systemctl poweroff`.
- A finer VNC-only signal is also available. `wayvncctl client-list` lists connected VNC clients. `wayvncctl --json event-receive` streams `client-connected` and `client-disconnected` events that carry `connection_count`. **[Src: wayvnc(1), wayvncctl(1)]** VNC always rides inside SSH here, so this adds nothing for the stop decision. It may help log session length for the M4 report.
- **Limit.** A laptop that keeps an SSH session open (asleep, or a forgotten terminal) keeps the VM up. The nightly instance schedule (§2) is the backstop for that case, and the budget alert (§1) catches what both miss.

---

## 5. IAP-Only SSH

- **Firewall.** Allow TCP 22 only from IAP's range, `35.235.240.0/20`, and only to the PoC tag. **[Docs: using-tcp-forwarding]**
  ```bash
  gcloud compute firewall-rules create allow-iap-ssh-exact-poc \
    --network=default --direction=INGRESS --action=allow --rules=tcp:22 \
    --source-ranges=35.235.240.0/20 --target-tags=exact-poc
  ```
- **The default network already opens port 22.** It comes with pre-populated `default-allow-ssh` (`0.0.0.0/0`, `tcp:22`, priority 65534) and `default-allow-rdp` (`tcp:3389`). **[Docs: firewalls]** With an ephemeral public IPv4, adding the IAP rule alone does **not** give "zero public port 22". `up.sh` must delete those two rules (or add a higher-priority deny from `0.0.0.0/0` on 22):
  ```bash
  gcloud compute firewall-rules delete default-allow-ssh default-allow-rdp --quiet
  ```
- **IAM for the person connecting.** **[Docs: using-tcp-forwarding, set-up-oslogin]**
  - `roles/iap.tunnelResourceAccessor` (IAP-secured Tunnel User), on the project or on the single VM.
  - With OS Login: `roles/compute.osLogin`, or `roles/compute.osAdminLogin` for `sudo`, granted on the project. If the VM runs as a service account, also `roles/iam.serviceAccountUser` on that account.
  - Without OS Login (SSH keys in metadata): `compute.instances.setMetadata` and related permissions. The guide's task table suggests `roles/compute.instanceAdmin.v1`.
  - The single PoC owner, as project Owner, should already hold these. The explicit grants matter for any second principal.
- **`--tunnel-through-iap` forces IAP** even when the VM has an external IP. **[CLI, Docs]** `gcloud compute ssh … --troubleshoot --tunnel-through-iap` checks the IAP path, firewall and permissions. **[CLI]** `gcloud compute start-iap-tunnel INSTANCE PORT` is the lower-level tunnel. **[CLI]**
- **API.** `iap.googleapis.com` must be enabled. This is already in M2 deliverable 1.

---

## 6. Corrections Needed in Existing Docs

This note does not edit other docs. These lines need follow-up:

1. **`AGENTS.md` (GCP invariant), `docs/poc-plan.md` line 127 (M2 deliverable 1), `docs/adr/0001…`:** "NTD 100 (`100TWD`)" works only on a TWD billing account. Reword as "NTD 100, or its equivalent in the billing account's currency", and have the script check `currencyCode` first (§1.1). `gcp-runtime.md` §5 already notes this caveat; the plan and AGENTS do not.
2. **`docs/poc-plan.md` line 127:** add `billingbudgets.googleapis.com` to the APIs enabled in deliverable 1 (§1.5).
3. **`docs/research/gcp-runtime.md` lines 79–88 (budget command):** add `--credit-types-treatment=exclude-all-credits`, and use the currency-checked amount (§1.5).
4. **`docs/research/gcp-runtime.md` line 63 and line 100:** the ephemeral IPv4 rate on a Spot VM is **$0.0025/hour**, not `~$0.005/hr`. The free IP hour does not apply to Spot (§3).
5. **`docs/research/gcp-runtime.md` lines 15 and 18, and `docs/poc-plan.md` line 129** ("Always Free disk applies only to non-preemptible `e2-micro`"): the pricing page lists the first 30 GiB-month of standard PD as free per account, with no `e2-micro` condition. Change "does not apply" to "may apply; confirm on the first invoice" and keep $1.20/month as the worst case (§3).
6. **`docs/research/gcp-runtime.md` line 62** ("Block inbound TCP 22 from 0.0.0.0/0"): state the action. Delete the default network's `default-allow-ssh` and `default-allow-rdp` rules (§5).
7. **`docs/research/gcp-runtime.md` line 90 (Instance Schedule):** add the service-agent IAM grant. Note that operations can run up to 15 minutes late. Make the schedule stop-only. Delete the VM before the policy in `teardown.sh` (§2).
8. **`docs/research/gcp-runtime.md` line 91 and `docs/poc-plan.md` line 129 (idle timer):** define the signal as "no established TCP connection on port 22 for 60 minutes", not logind `IdleAction` (§4).
9. **`docs/research/gcp-runtime.md` §1 line 10:** `us-central1` may qualify for the Always Free disk tier as well as the `e2-micro` quota, depending on item 5.

---

## 7. Open Questions

- **Disk free tier:** does the per-account 30 GiB-month `pd-standard` free tier apply to a disk attached to a Spot `e2-standard-4` in `us-central1`? The Free Program page is the owner; the first invoice settles it.
- **Account currency:** is the owner's billing account TWD or USD? Run `gcloud billing accounts describe` once; it decides which branch `up.sh` uses.
- **Free-trial credits:** is the account on free-trial or promo credits? If so, `exclude-all-credits` is required, or the alerts will never fire.
- **IAP idle timeout:** does an idle IAP TCP-forwarding session drop on its own, which would make a forgotten laptop session less of a risk? The sources reached here do not say.
- **Hyprland and logind:** does headless Hyprland run inside a logind session on the VM? If it does, it must not hold an idle inhibitor. This matters only if logind `IdleAction` is ever revisited.

---

## Primary Sources

- `gcloud` 570.0.0 reference text (`--help`): `billing budgets create`, `billing accounts describe`, `compute resource-policies create instance-schedule`, `compute ssh`, `compute start-iap-tunnel`. Online copies: [budgets create](https://cloud.google.com/sdk/gcloud/reference/billing/budgets/create), [instance-schedule](https://cloud.google.com/sdk/gcloud/reference/compute/resource-policies/create/instance-schedule), [compute ssh](https://cloud.google.com/sdk/gcloud/reference/compute/ssh)
- [Cloud Billing Budget API v1 discovery document](https://billingbudgets.googleapis.com/$discovery/rest?version=v1) (`BudgetAmount`, `ThresholdRule`, `NotificationsRule`, `SpendCap`, `Filter`) and [REST reference](https://cloud.google.com/billing/docs/reference/budget/rest/v1/billingAccounts.budgets)
- [Cloud Billing API v1 discovery document](https://cloudbilling.googleapis.com/$discovery/rest?version=v1) (`BillingAccount.currencyCode`)
- [Compute Engine API v1 discovery document](https://compute.googleapis.com/$discovery/rest?version=v1) (`ResourcePolicyInstanceSchedulePolicy`)
- [Create, edit, or delete budgets and budget alerts](https://cloud.google.com/billing/docs/how-to/budgets)
- [Manage spend cap budgets](https://cloud.google.com/billing/docs/how-to/budgets-spend-caps)
- [Currencies available for Cloud Billing](https://cloud.google.com/billing/docs/resources/currency) · [Modify your Cloud Billing account](https://cloud.google.com/billing/docs/how-to/modify-billing-account)
- [Scheduling a VM instance to start and stop](https://cloud.google.com/compute/docs/instances/schedule-instance-start-stop)
- [Spot VMs](https://cloud.google.com/compute/docs/instances/spot) · [Create and use Spot VMs](https://cloud.google.com/compute/docs/instances/create-use-spot)
- [Compute Engine instance lifecycle](https://cloud.google.com/compute/docs/instances/instance-lifecycle) · [Stop or restart an instance](https://cloud.google.com/compute/docs/instances/stop-start-instance) · [About host events](https://cloud.google.com/compute/docs/instances/host-maintenance-overview)
- [VPC network pricing: external IP addresses](https://cloud.google.com/vpc/network-pricing)
- [Disk and image pricing](https://cloud.google.com/compute/disks-image-pricing)
- [Use IAP for TCP forwarding](https://cloud.google.com/iap/docs/using-tcp-forwarding) · [Set up OS Login](https://cloud.google.com/compute/docs/oslogin/set-up-oslogin)
- [VPC firewall rules: pre-populated rules in the default network](https://cloud.google.com/firewall/docs/firewalls)
- [systemd `logind.conf(5)` source](https://github.com/systemd/systemd/blob/main/man/logind.conf.xml) · [`logind-session.c`](https://github.com/systemd/systemd/blob/main/src/login/logind-session.c) · [`logind-core.c`](https://github.com/systemd/systemd/blob/main/src/login/logind-core.c) · [`org.freedesktop.login1(5)`](https://github.com/systemd/systemd/blob/main/man/org.freedesktop.login1.xml)
- [wayvnc `wayvnc(1)`](https://github.com/any1/wayvnc/blob/master/wayvnc.scd) · [`wayvncctl(1)`](https://github.com/any1/wayvnc/blob/master/wayvncctl.scd)
