# A/B testing guide (Windows, Antigravity PowerShell)

Compare the current **champion** (control) with a **challenger** (treatment) on separate groups of users.

**Where it runs:** locally. The AWS deployment in `AWS_DEPLOYMENT.md` serves the champion only: the
Terraform setup does not load a challenger on Lambda. The Streamlit shop does not do A/B either.

---

## 1. How it works

| Topic | Rule |
|---|---|
| Assignment | SHA-256 of `experiment_id:user_id`. Same user, same group, nothing stored |
| Settings | `configs/experiment.yaml`: id, dates, allocation, exclusions |
| Unit of analysis | The **user**, not the impression |
| Primary metric | Share of exposed users who purchase (two-proportion z-test) |
| Secondary | Share who click, share who add to cart (z-tests); revenue per user (bootstrap interval) |
| Descriptive only | CTR per impression, because one user's impressions are correlated |
| Exposed user | A user with at least one `impression` event tagged with the experiment |
| Stopping | Fixed horizon: planned sample size **and** minimum days. No early stop on a good p-value |

**Decision order** (the first rule that applies wins):

| Check | Decision printed |
|---|---|
| 1. Sample ratio mismatch (p < 0.001) | `invalid: sample ratio mismatch` |
| 2. Sample size or `min_days` not reached | `continue: planned sample size or duration not reached` |
| 3. A guardrail is breached | `do not promote: guardrail breach` |
| 4. Primary metric significantly better | `eligible for promotion, pending explicit business approval` |
| 5. Otherwise | `do not promote: no significant improvement` |

Secondary metrics are **not** corrected for multiple testing: do not declare a win from them.

---

## 2. Prepare the terminal
```powershell
cd "G:\git projects\deep-learning-recommender-aws-v2\recommender-aws"
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "src"
```
Save the new file `ab_report.py` into `scripts\`.

## 3. You need two models

### 3.1 Champion
```powershell
python -m recsys.cli status
```
`champion` must not be `null`. If it is, follow steps 5 and 6 of the deployment guide.

### 3.2 Challenger
Change one thing so the comparison means something. Example: in `configs\base.yaml`, under
`two_tower`, change `dim: 64` to `dim: 32`. Then:
```powershell
python -m recsys.cli train
$run = (Get-Content artifacts\latest.json | ConvertFrom-Json).run
$env:CHALLENGER_BUNDLE = Join-Path $run "bundle"
Test-Path "$env:CHALLENGER_BUNDLE\model.pt"      # must print True
```
Put `dim` back to `64` afterwards. Note the path: `$env:` variables disappear when the terminal closes.

Compare them offline first, in each run's `artifacts\runs\<run_id>\comparison.csv`. A challenger that is
clearly worse offline should not be shown to users.

## 4. Plan the experiment **before** starting

Edit `configs\experiment.yaml`:
```yaml
id: exp-002                      # a new id for every experiment
enabled: true
start: "2026-12-07T00:00:00+00:00"
end: "2027-01-18T00:00:00+00:00"
allocation: {control: 0.5, treatment: 0.5}
excluded_users: []
baseline_conversion: 0.05        # your real current share of users who purchase
mde_absolute: 0.01               # smallest lift worth acting on: 0.01 = 5% -> 6%
alpha: 0.05
power: 0.8
min_days: 14
guardrails: {max_p95_latency_ms: 150, max_error_rate: 0.01, max_revenue_drop: 0.02, max_coverage_drop: 0.10}
```
- Keep the group names `control` and `treatment`: the report expects them.
- The file you have now ends on **2027-01-01**. Move `end` far enough out, or users stop being assigned.
- For a test **today**, `start` must be in the past.
- Never change `id` or `allocation` while it runs.

Then compute the size:
```powershell
python scripts/ab_report.py --plan
```
With the settings above: `users per group: 8158`.

| Baseline | Lift 0.005 | Lift 0.01 | Lift 0.02 | Lift 0.05 |
|---|---|---|---|---|
| 5% | 31,234 | 8,158 | 2,213 | 435 |
| 13% | 72,174 | 18,330 | 4,724 | 822 |

Users per group, alpha 0.05, power 0.8. Halving the lift needs roughly four times the users. The
synthetic dataset has only **600 users**, so it cannot reach a realistic plan. For unequal splits such as
90/10 the formula is only a lower bound.

## 5. Dry run: an A/A-style simulation

`simulate_traffic.py` gives **both groups the same click probabilities**, whatever the model recommends.
So there is no true difference to find. It checks the plumbing, not your challenger.

Use a throwaway id such as `exp-002-aa`, with `enabled: true` and a `start` in the past:
```powershell
python scripts/simulate_traffic.py --users 600
python scripts/ab_report.py --p95-ms 20 --error-rate 0
```
(`20` and `0` are placeholder guardrail values for a dry run.)

Output from my run on a fresh copy (rounded; yours will differ):

| | Control | Treatment |
|---|---|---|
| Exposed users | 272 | 328 |
| User conversion | 13.6% | 13.4% |
| Users who clicked | 54.0% | 61.0% |
| Revenue per user | 5.71 | 6.20 |

| Field | Value | Reading |
|---|---|---|
| Conversion p-value | 0.95 | no evidence of a difference |
| Difference interval | -5.7 to +5.3 points | far too wide to decide anything |
| `mde_at_current_n` | 0.052 | with this few users only a lift of about 5 points is detectable (at a 5% baseline) |
| SRM p-value | 0.022 | uneven split, but above the 0.001 alarm threshold |
| `guardrail_breaches` | `revenue_degradation_not_ruled_out` | the interval is too wide to exclude a 2% drop |
| Decision | `continue` | correct: 8,158 per group were needed |

Click share differs by 7 points although nothing differs. That is chance, and why you do not pick winners
by looking at observed values.

## 6. Run it with the API

Terminal 1 (set `$env:CHALLENGER_BUNDLE` here, and restart after any config change):
```powershell
uvicorn recsys.serving.main:app --port 8000 --no-access-log
```
Terminal 2:
```powershell
Invoke-RestMethod "http://localhost:8000/experiments/exp-002"
$r = Invoke-RestMethod "http://localhost:8000/recommendations/7?k=5"
$r | Select-Object group, experiment_id, model_version, strategy
```
`group` must be `control` or `treatment`. If it is empty, see Troubleshooting. (If you set `API_KEY`,
add `-Headers @{ "x-api-key" = $env:API_KEY }` to each call.)

### Your application must send the events back, with the tags
```powershell
function Send-Event($type, $user, $item, $rec, $value) {
  $body = @{
    schema_version = 1
    event_id       = [guid]::NewGuid().ToString()
    event_type     = $type
    user_id        = $user
    item_id        = $item
    timestamp      = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    experiment_id  = $rec.experiment_id
    group          = $rec.group
    model_version  = $rec.model_version
  }
  if ($value) { $body.value = $value }
  Invoke-RestMethod -Method Post -Uri "http://localhost:8000/events" -ContentType "application/json" -Body ($body | ConvertTo-Json)
}

foreach ($i in $r.items) { Send-Event "impression" 7 $i.item_id $r }
Send-Event "click"    7 $r.items[0].item_id $r
Send-Event "purchase" 7 $r.items[0].item_id $r 19.90

python -c "from recsys import pipelines as p; print(p.consume_events())"
```
Events without `experiment_id` and `group` are ignored by the report. Events are only analysed after
they are consumed.

## 7. Monitor while it runs
Run the report to watch **health**, not to pick a winner:
- `srm.mismatch` is `true`: stop and find the bug (one model failing, events lost, filtering by group).
- Latency or errors high: stop the experiment for safety.
- Otherwise wait for the planned size and duration.

`/health` shows `errors`, `requests` and `p95_latency_ms` for the whole API since it started (latency
over the last 1000 requests), **not per group**.

## 8. Analyse at the end
```powershell
python scripts/ab_report.py --p95-ms <measured p95> --error-rate <errors / requests>
```
The report is saved to `artifacts\reports\<experiment id>.json`. Without the two options, latency and
error guardrails are **not checked**. Availability, diversity and abandonment are never measured.
`duration_days` is the time between the first and last event of the experiment.

The revenue guardrail requires the interval to exclude a drop larger than 2% of control revenue. With
noisy revenue and modest traffic this will often block. Decide the limit before starting, not after
seeing the result.

## 9. Act on the decision

**Eligible for promotion:** the registry still applies its offline gates.
```powershell
python -m recsys.cli register --bundle $env:CHALLENGER_BUNDLE
python -m recsys.cli approve --version <challenger_version> --by "your name"
python -m recsys.cli promote --version <challenger_version> --by "your name"
```
`register` **rejects** a challenger whose offline recall does not beat the champion's, even if it won
online. In my run the `dim: 32` challenger had validation recall 0.1934 against 0.1968, so it would be
rejected. Changing `configs\promotion.yaml` to let it through is a policy decision: record why.

**Any other decision:** keep the champion.

**In both cases**, close the experiment: set `enabled: false`, remove the variable, restart the API.
```powershell
Remove-Item Env:CHALLENGER_BUNDLE
```
If a promoted model misbehaves: `python -m recsys.cli rollback --by "your name"`.

## 10. Troubleshooting
| Symptom | Fix |
|---|---|
| `group` is empty | `enabled: true`; today between `start` and `end`; `CHALLENGER_BUNDLE` set in the **API's** terminal; user not excluded; restart the API |
| `/experiments/<id>` returns 404 | id differs from the file, or API not restarted |
| `cannot analyse: no events for this experiment` | events not consumed, or sent without tags, or wrong id |
| `cannot analyse: both groups need exposed users` | send impressions from users in each group |
| `invalid: sample ratio mismatch` | do not interpret results; find why exposure differs |
| Always `continue` | planned size or `min_days` not reached |
| Old data mixed in | use a new experiment id |