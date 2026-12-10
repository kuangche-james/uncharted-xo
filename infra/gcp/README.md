# infra/gcp

`gcloud` wizard scripts for the uncharted-xo GCP project. The owner runs every script from their own machine; agents write them and test them offline only ([#33](https://github.com/kuangche-james/uncharted-xo/issues/33)). Background: [docs/research/gcp-runtime.md](../../docs/research/gcp-runtime.md).

| Script | What it does | When |
| --- | --- | --- |
| `setup-project.sh` | Enables `compute`, `iap` and `billingbudgets`, then creates the NTD 100 budget alert (`uncharted-xo-ntd-100`). Safe to rerun. | Once, first step of the M2 bring-up |

## Running a script (owner)

```bash
gcloud auth login
infra/gcp/setup-project.sh
```

Creating the budget needs Billing Account Administrator or Billing Account Costs Manager on the billing account.

## Tests (offline)

```bash
shellcheck infra/gcp/*.sh
infra/gcp/test/run.sh   # needs bats-core (apt install bats)
```

CI runs both on changes under `infra/` (`.github/workflows/infra-ci.yml`).

Every test runs with the fake `gcloud` in `test/bin/` first on `PATH`, so no test reaches real GCP. To test a new script, load `test/helpers.bash` in a `.bats` file and:

- declare each command the script may run, with its exact arguments: `expect_gcloud [--exit N] [--stdout TEXT] [--stderr TEXT] -- ARG...`;
- run the script, then check `gcloud_calls` (every command received, one per line);
- any command no test declared exits 97 and fails the test in teardown; declaring the same command twice is refused.

See `test/setup-project.bats` for a worked example.
