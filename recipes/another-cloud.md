# Watch Google Cloud or Azure

Use this when the costs are not on AWS, or not only there. It is more than one new file. The dictionary that `parse_account` takes
(`domain/account.py`, all of it in `sample/account.py`) has AWS's shape:

- **Fits any cloud:** `id`, `name`, `read_at`, `settled`, `costs`, `events`, `gaps`. So does everything in `domain/changes.py`.
- **Is AWS's:** `idle`, `oversized`, `unused_addresses`, `orphan_snapshots`, `plans`, the words and prices for them in `domain/savings.py`, and
  the names in `domain/report.py`. Leave out what the cloud has nothing for, and write the kinds of waste it does have.
- **Goes:** `aws/`, `integrations/aws.py`, `tools/costs.py`'s script tool, and their tests, when AWS is replaced.

What is said here about Google and Azure comes from the pages linked beside it. What those pages don't say is marked "not confirmed": try it with the real
account before you build on it.

## Ask first

- Is AWS replaced or kept beside it?
- What do they run? Only advice for those things is worth reading.
- Who can give read access to billing? It is often someone in finance.
- Is spend what they use, or what they pay after credits? See "Credits" below.
- On Google: is the billing export on? Nothing can be read without it.
- Which currency is the bill in? `money` in `domain/money.py` writes dollars.

## Google Cloud

**1. The export.** Costs come from the standard usage cost export to BigQuery, table `gcp_billing_export_v1_BILLING_ACCOUNT_ID`. Switching it on takes Billing Account Costs Manager
or Administrator on the billing account, and BigQuery User on the project that holds the dataset. When a dataset in the EU or US multi-region is used for the first time, Google also fills in the current and the previous month, which can take up to five days. A dataset in a
single region fills only from then on ([setup](https://docs.cloud.google.com/billing/docs/how-to/export-data-bigquery-setup)). Two weeks are needed before anything can be compared.

**2. Signing in.** Make a service account for the agent, and never use the person's own `gcloud` login: it may be allowed to change things. Give it only these:

| Role | Where | For |
| --- | --- | --- |
| `roles/bigquery.dataViewer` | the export's dataset | reading costs |
| `roles/bigquery.jobUser` | the project that runs the query | running it ([both](https://docs.cloud.google.com/bigquery/docs/access-control)) |
| the viewer roles in step 4 | the project that is watched | advice |
| `roles/logging.viewer` | the project that is watched | what changed ([audit logs](https://docs.cloud.google.com/logging/docs/audit)) |

Switch on the Recommender API, `recommender.googleapis.com`, in that project ([how](https://docs.cloud.google.com/recommender/docs/enabling)). Add `google-auth` and `requests` to
`pyproject.toml`, and use `google.oauth2.service_account.Credentials` with `google.auth.transport.requests.AuthorizedSession`. A key file outside the repository is the
simplest. Google advises against keys where something better exists, such as a service account attached to the machine
([advice](https://docs.cloud.google.com/iam/docs/best-practices-for-managing-service-account-keys)).

**3. Costs.** The columns are in [Google's schema](https://docs.cloud.google.com/billing/docs/how-to/export-data-bigquery-tables/standard-usage).

```sql
SELECT
  CAST(DATE(usage_start_time, 'America/Los_Angeles') AS STRING) AS day,
  service.description AS service_name,
  sku.description AS usage_name,
  CAST(SUM(CAST(cost AS NUMERIC)) + SUM(IFNULL((
    SELECT SUM(CAST(c.amount AS NUMERIC)) FROM UNNEST(credits) AS c WHERE IFNULL(c.type, '') != 'PROMOTION'
  ), 0)) AS STRING) AS amount,
  CAST(SUM(IFNULL(usage.amount_in_pricing_units, 0)) AS STRING) AS quantity
FROM `PROJECT.DATASET.gcp_billing_export_v1_BILLING_ACCOUNT_ID`
WHERE project.id = @project AND cost_type = 'regular'
  AND DATE(usage_start_time, 'America/Los_Angeles') BETWEEN @first AND @last
GROUP BY day, service_name, usage_name
```

In `costs`, `service_name` is `service` and `usage_name` is `usage`. The query can't use those names: the table has columns called that, and `GROUP BY` wouldn't
know which is meant ([ambiguous aliases](https://docs.cloud.google.com/bigquery/docs/reference/standard-sql/query-syntax#ambiguous_aliases)).

- **Credits.** `cost` is before credits, and the free tier (`FREE_TIER`) and usage discounts (`SUSTAINED_USAGE_DISCOUNT`, `COMMITTED_USAGE_DISCOUNT` and others) are credits. Without
  them, spend looks too high. The query counts all but `PROMOTION`: a promotional credit pays the bill for a while and then runs out. If they want what leaves their
  bank account, count that too.
- **Days.** [Google's billing reports](https://docs.cloud.google.com/billing/docs/how-to/reports) use Pacific time, and BigQuery's `DATE` uses UTC when no zone is named
  ([functions](https://docs.cloud.google.com/bigquery/docs/reference/standard-sql/timestamp_functions)). Name the zone, or no day will match their page.
- **Late data.** Costs usually arrive within a day, and sometimes later. Set `settled` to three days back. Then check that the newest day in the answer is `settled` or
  later. If it isn't, the report compares nothing and says so in `gaps`: a day that hasn't arrived would look like a drop.
- **What the query costs.** BigQuery charges for the bytes it reads. Set `maximumBytesBilled`, and a larger query is refused without a charge
  ([costs](https://docs.cloud.google.com/bigquery/docs/best-practices-costs)).

**4. Waste.** Take only the rows for what they run. All are in [Google's list](https://docs.cloud.google.com/recommender/docs/recommenders), and the roles in
[this one](https://docs.cloud.google.com/iam/docs/roles-permissions/recommender).

| They run | Recommender | Location | Viewer role |
| --- | --- | --- | --- |
| Servers | `google.compute.instance.IdleResourceRecommender`, `google.compute.instance.MachineTypeRecommender` | a zone (not confirmed) | `roles/recommender.computeViewer` |
| Disks | `google.compute.disk.IdleResourceRecommender` | zone, or region for regional disks ([this and the next two](https://docs.cloud.google.com/compute/docs/viewing-and-applying-idle-resources-recommendations)) | the same |
| Addresses | `google.compute.address.IdleResourceRecommender` | region or `global` | the same |
| Images | `google.compute.image.IdleResourceRecommender` | `global` | the same |
| Cloud SQL | `google.cloudsql.instance.IdleRecommender`, `google.cloudsql.instance.OverprovisionedRecommender` | [region](https://docs.cloud.google.com/sql/docs/mysql/recommender-sql-idle) | `roles/recommender.cloudsqlViewer` |
| Cloud Run | `google.run.service.CostRecommender` | region (not confirmed) | `roles/run.viewer` has the permission, and so does the wider `roles/recommender.viewer` |
| BigQuery | `google.bigquery.table.PartitionClusterRecommender` | [region, `us` or `eu`](https://docs.cloud.google.com/bigquery/docs/view-partition-cluster-recommendations) | `roles/recommender.bigqueryPartitionClusterViewer` |

Read each with `GET https://recommender.googleapis.com/v1/projects/PROJECT/locations/LOCATION/recommenders/RECOMMENDER/recommendations?filter=stateInfo.state=ACTIVE`, and every
`nextPageToken`. The amount is `primaryImpact.costProjection`: a **negative** cost is a saving, over the `duration` beside it
([fields](https://docs.cloud.google.com/recommender/docs/reference/rest/v1/billingAccounts.locations.recommenders.recommendations)). Turn it into a month of 30 days. BigQuery's
advice is in slot hours, not money. Give such a saving no price: `low` and `high` as `None` in `Saving` say "not priced". `monthly_savings` of a `Finding` must be an amount, so build the `Saving` without one.

**5. What changed.** `POST https://logging.googleapis.com/v2/entries:list`, with the project in `resourceNames` and a `filter` on the log
`projects/PROJECT/logs/cloudaudit.googleapis.com%2Factivity`, the time and the method names that matter to them. These logs are always on. Put them in `events`, with `service` spelled as on
the bill. A query in BigQuery isn't in this log.

## Azure

**1. Costs.** `POST https://management.azure.com/SCOPE/providers/Microsoft.CostManagement/query?api-version=2025-03-01`
([reference](https://learn.microsoft.com/en-us/rest/api/cost-management/query/usage?view=rest-cost-management-2025-03-01)), with `"type": "ActualCost"`, `"timeframe": "Custom"` and a
`timePeriod`, `"granularity": "Daily"`, a sum of the cost, and a grouping by `ServiceName`. Two groupings are allowed. The name of the one for the meter is not confirmed. The answer has `columns`, `rows` and a `nextLink`: read
every page. It answers 429 when asked too often.

**2. Late data.** Costs take 8 to 24 hours with an enterprise or customer agreement and up to 72 hours on pay-as-you-go. They are estimates until the invoice, and leave out credits, tax
and support ([what is in it](https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/understand-cost-mgt-data)). Set `settled` to four days back on pay-as-you-go.

**3. Signing in.** An app registration with the role Cost Management Reader. It reads costs and Advisor's recommendations, and may also open support requests
([roles](https://learn.microsoft.com/en-us/azure/role-based-access-control/built-in-roles/management-and-governance)). To allow less, make a custom role with only the reads.

**4. Waste.** `GET https://management.azure.com/subscriptions/ID/providers/Microsoft.Advisor/recommendations?api-version=2023-01-01&$filter=Category eq 'Cost'`
([reference](https://learn.microsoft.com/en-us/rest/api/advisor/recommendations/list)). Use `resourceMetadata.resourceId`, `impactedField`, `impactedValue` and `shortDescription`. Amounts are in
`extendedProperties`, under names that are not confirmed. Read every page: the answer has a `nextLink` while there are more. For resizing they are at list prices ([how](https://learn.microsoft.com/en-us/azure/advisor/advisor-how-to-calculate-total-cost-savings)), so say so in `basis`.

**5. What changed.** `GET https://management.azure.com/subscriptions/ID/providers/Microsoft.Insights/eventtypes/management/values?api-version=2015-04-01` with a `$filter` on
`eventTimestamp` ([reference](https://learn.microsoft.com/en-us/rest/api/monitor/activity-logs/list?view=rest-monitor-2015-04-01)). It needs `Microsoft.Insights/eventtypes/values/read`, which belongs in the
custom role: Monitoring Reader reads everything. This answer has a `nextLink` too: read every page.

## The steps for both

1. New file `integrations/google.py` or `integrations/azure.py`, with
   `async def read_account(settings, checked_on: date) -> dict[str, Any]`, like the one in `integrations/aws.py`. The reader is your own
   code and only reads, so it can run in the worker. Scripts the model writes can't: they need the sandbox.
   Put `"real": True` in what it returns, or everything is treated as made up.
2. Catch each refusal by itself and add it to `gaps`. Without costs there is nothing to say, so let that one fail the check.
3. In `configuration/finops.py`, say when the real account is used, as `aws_is_configured` does. Choose the reader in `handle_daily`
   (`operations/tasks.py`). With two clouds, make one report for each: a task type of its own, and `latest` in
   `operations/reports.py` told which one to read. Every check takes back the waiting questions that its own report doesn't have, so
   put the cloud into the names that `_question` makes (`operations/daily.py`), and let `_withdraw_all_but` look only at its own cloud's.
4. Leave `RunAwsScript` out in `agents/registration.py`, and `SCRIPTS` empty in `operations/daily.py`. To offer scripts for the new cloud,
   build a sandbox as `aws_sandbox` does: a stand-in key inside, the real one outside, only that cloud's hosts, and access that can only read.
5. Change `KINDS` in `domain/savings.py`, `SERVICES` in `domain/report.py`, `_commitments`, and the usage names given to `paid_rates`. Search for
   "AWS" in `prompts/agent.py`, `guidance.md`, `web/src/agent` and `evals/`.
6. Give each finding as its `arn` the cloud's own full name for the resource, with the project or subscription in it. Its `tags` decide with
   `NEVER_TAGGED`. Both clouds have labels or tags. If you don't read them, empty `NEVER_TAGGED`, or everything is left out.
   `TAKES_OTHERS` there names AWS's kinds: write in this cloud's, for whatever holds others with labels or tags of their own.
7. Write `tags_now` for the new cloud. `refusal` (`tools/approved_saving.py`) calls it just before an approved saving is sent.

## Test without an account

Save one real answer, replace names, ids and amounts with made-up ones, and test that the reader turns it into something
`parse_account` accepts. Test a refused call, a second page, and costs that stop before `settled`. Change `sample/account.py` to look like the new cloud.

## Check with the real one

Reading it needs the person's yes. Compare one full day's total with the cloud's own cost page. If it differs, look at credits, tax and
the time zone of a day first.
