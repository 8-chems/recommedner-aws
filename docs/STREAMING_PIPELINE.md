# Step by step

A learning path from local to AWS. "Step N" refers to [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md).

## Local first (free)

1. Quick start from the README with synthetic data. Run `pytest` (Step 1.4). Read
   `artifacts/runs/<id>/comparison.csv` (Step 5).
2. Open MLflow (`MLFLOW.md`).
3. Register, approve, promote, export; run the API locally and call it (Step 6, Step 13).
4. Run `scripts/simulate_traffic.py`, then analytics and monitoring (`ANALYTICS.md`, `MONITORING.md`).
5. Switch to MovieLens and retrain (`DATA_ENGINEERING.md`).
6. Enable the experiment with a challenger (`CHAMPION_CHALLENGER.md`).
7. Start Airflow (`AIRFLOW_GUIDE.md`; the image is not yet tested).

## Then AWS

8. Install the tools and create a working user with MFA (Steps 1 and 2). Read `COST.md` first.
9. Create the secrets in SSM (Step 3).
10. **Budget alert first**, then base resources: set `alert_email` and `monthly_budget_usd`, plan, apply, and
    confirm the SNS e-mail (Step 4).
11. Build and push the image, deploy the API, test it (Steps 7 and 8).
12. Upload events and query them in Athena (Step 9). QuickSight is optional.
13. Optional: updates and rollback (Step 10), CD (Step 11, `CI_CD.md`).
14. **Destroy when done** (Step 12) and check Billing the next day.

Streaming (Appendix A) is skipped on this account because Kinesis is not available.