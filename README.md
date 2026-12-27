# UPI Payments Pipeline

[![Test and deploy](https://github.com/Jathin-shreyas/upi-payments-pipeline/actions/workflows/deploy.yml/badge.svg)](https://github.com/Jathin-shreyas/upi-payments-pipeline/actions/workflows/deploy.yml)

A Databricks pipeline for UPI-style payments. It handles payments that arrive twice, late or broken, flags suspicious accounts, and explains every rupee of difference with the bank's report.

> **The data is simulated.** Real payment data is private, so a generator creates fake payments with known problems planted in them. That also makes it possible to check the pipeline against the right answers.

**Built with:** Python, PySpark, Structured Streaming, Auto Loader, Delta Lake, SQL, Databricks (serverless), GitHub Actions

## How it works

```mermaid
flowchart LR
    G[Payment<br/>generator] --> B[(Bronze<br/>raw messages)]
    B --> S[(Silver<br/>one row per payment)]
    B --> Q[(Quarantine<br/>broken messages<br/>with the reason)]
    S --> F[(Fraud alerts)]
    S --> R[(Reconciliation)]
    K[Bank report] --> R
    F --> C{Check against<br/>the answer key}
    R --> C
```

| Step | What happens |
|---|---|
| **Generate** | Creates one day of fake payments as small files, in the order they arrive. |
| **Bronze** | Auto Loader reads only the new files and saves every message unchanged. |
| **Silver** | Keeps the first copy of each payment, marks late ones, and moves broken ones to quarantine with a reason. |
| **Fraud** | Flags an account that makes more than 5 payments within 60 seconds, with one alert per attack. |
| **Reconciliation** | Compares every payment with the bank's report and lists each mismatch. |
| **Check** | Fails the job if anything differs from the planted problems. |

## Results

One simulated day: 50,000 payments, sent as 50,981 messages.

| Problem | Planted | Handled | Missed | False alarms |
|---|---|---|---|---|
| Sent twice | 981 | 981 | 0 | 0 |
| Arrived late | 1,521 | 1,521 | 0 | 0 |
| Broken | 485 | 485 | 0 | 0 |
| Fraud payments | 160 | 160 | 0 | 0 |
| Missing in the bank report | 41 | 41 | 0 | 0 |
| Different amount in the bank report | 43 | 43 | 0 | 0 |
| Only in the bank report | 5 | 5 | 0 | 0 |

The difference with the bank was Rs 28,634.72, fully explained by 89 payments.

**What this does and doesn't show:** a perfect score means the pipeline handles these known problems correctly. It does not mean it would catch all real fraud. A thief making 4 payments a minute would get past this rule.

## Design decisions

- **Why is money stored in paise as whole numbers?** Decimal numbers can pick up tiny rounding errors. Whole numbers can't.
- **Why keep late payments?** They are real payments. They are marked, not removed.
- **Why use the time a payment happened, not when it arrived?** So a payment that arrives 40 minutes late is still counted in the right minute for fraud.
- **Why quarantine instead of delete?** If someone asks where a payment went, there is an answer.
- **What if the job crashes halfway?** Auto Loader and the stream remember where they stopped, and `MERGE` on the payment ID adds a payment only if it isn't there yet. Processing the same messages again changes nothing.
- **Why a full outer join for reconciliation?** An inner join would hide the payments that exist on only one side, which are the ones that matter.
- **Why does it run on a schedule and not non-stop?** The streaming code loads everything new and then stops (`availableNow`), which costs far less. Changing the trigger would make it run continuously.

## What I would improve

- Use more fraud rules, such as unusual amounts or a new payee
- Recalculate fraud only for accounts with new payments, instead of all of them
- Read from Kafka instead of files
- Send an alert when the job fails

## Testing and deployment

- **Pull request to `main`:** GitHub Actions runs the unit tests for the payment generator.
- **Merge to `main`:** the tests run again. If they pass, the job is deployed to Databricks from [`databricks.yml`](databricks.yml).
- **Every job run:** the last step compares the results with the answer key.

The daily schedule is paused by default.

## Run it yourself

1. Create a free [Databricks Free Edition](https://docs.databricks.com/aws/en/getting-started/free-edition) account and fork this repo.
2. Add two repository secrets in GitHub: `DATABRICKS_HOST` (your workspace URL) and `DATABRICKS_TOKEN` (a personal access token).
3. Enable Actions on your fork, open **Test and deploy** and click **Run workflow**.
4. In Databricks, open **Jobs & Pipelines → upi_payments_job** and click **Run now**.

To run the tests on your computer:

```bash
pip install -r requirements-dev.txt
python -m pytest -v
```
