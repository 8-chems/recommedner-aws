# Online validation

Compare a challenger with the champion on live-like traffic. **Local only for now**: the cloud API serves
one bundle and `/experiments/exp-001` returns `"enabled": false`. Terraform does not set
`CHALLENGER_BUNDLE`.

1. The candidate passes the offline gates (`CHAMPION_CHALLENGER.md`).
2. Run it as challenger (optionally 90/10): set `CHALLENGER_BUNDLE` and `enabled: true` in
   `configs/experiment.yaml`, then restart the API.
3. Serve and collect impression, click, cart and purchase events tagged with experiment, group and model
   version. **The client must send these tags back.**
4. Analyse:
   ```powershell
   $env:PYTHONPATH = "src"
   python -m recsys.cli analytics
   python -c "from recsys import pipelines as p; p.analytics('2026-12-03')"
   ```
   Use the date of your run, then read `artifacts/reports/ds=<date>/experiment.json`.
5. Approve and promote **by hand** (`REGISTRY.md`), then deploy (deployment guide Step 10.1).

Pass measured latency and error rate to `analyse(..., guardrail_metrics=...)`; otherwise they are not
checked.

`scripts/simulate_traffic.py` produces **synthetic** reactions: use it for plumbing tests only, never as
evidence about a model.

Limits: fixed-horizon testing only (no sequential testing); no guardrails for availability, diversity or
abandonment.