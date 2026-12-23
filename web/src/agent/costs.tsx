import type * as React from "react";
import { Link, Navigate } from "react-router";
import { queryOptions, useQuery, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { type Requester, isApiError, queryContentProps, watchInterval } from "@kit/data";
import { ChartIcon } from "@kit/icons";
import { AppPageHeader, AppPageSection, AppPageTitle, Metric, MetricGroup } from "@kit/layouts/app";
import { AsyncContent, useAction } from "@kit/patterns";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Card,
  CardAction,
  CardContent,
  CardHeader,
  CardTitle,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  defineStatuses,
} from "@kit/ui";
import type { AppArea } from "../app/area";
import { useAreaApi, useWhoami } from "../app/services";

const named = z.object({ name: z.string(), value: z.string() });
const change = z.object({
  service: z.string(),
  title: z.string(),
  cost: z.string(),
  usual: z.string(),
  monthly: z.string(),
  is_new: z.boolean(),
  usage: z.array(z.object({ name: z.string(), change: z.string() })),
  activity: z.array(z.object({ words: z.string(), count: z.number(), first: z.string(), resources: z.array(z.string()) })),
});
const saving = z.object({
  id: z.string(),
  title: z.string(),
  estimate: z.string(),
  basis: z.string(),
  evidence: z.array(named),
  risk: z.string(),
  proposal: z.object({ session_id: z.string(), status: z.string(), reason: z.string().nullable(), url: z.string().nullish() }).nullable(),
});
/** What the page shows in place of a report it can't read: one saved before `domain/report.py` changed. */
const UNREADABLE = "unreadable";
const costs = z.object({
  report: z
    .object({
      account: z.string(),
      day: z.string(),
      sample: z.boolean(),
      daily: z.array(z.object({ day: z.string(), cost: z.string() })),
      month: z.object({ usual: z.string(), change: z.string(), if_it_lasts: z.string() }).nullable(),
      changes: z.array(change),
      savings: z.array(saving),
      left_out: z.array(z.object({ id: z.string(), title: z.string(), why: z.string() })),
      gaps: z.array(z.string()),
      destination: z.string().nullable(),
      compared: z.boolean(),
      destination_problem: z.string().nullable(),
      explanation: z.object({ text: z.string().nullable(), problem: z.string().nullable() }).nullable(),
    })
    .nullable()
    .or(z.unknown().transform(() => UNREADABLE)),
  checking: z.boolean(),
  problem: z.string().nullable(),
});
type Costs = z.infer<typeof costs>;
type Report = Exclude<Costs["report"], string | null>;

function costsApi(request: Requester) {
  return {
    read: (signal?: AbortSignal) => request("costs", { signal, schema: costs }),
    check: () => request("costs/check", { method: "POST" }),
  };
}

const answers = defineStatuses<string>({
  not_asked: { label: "Couldn't ask yet, the next check tries again", tone: "waiting" },
  unsettled: { label: "Approved, opening the issue", tone: "waiting" },
  completed: { label: "Approved", tone: "success" },
  denied: { label: "Declined", tone: "neutral" },
  failed: { label: "The issue wasn't opened. The next check looks again", tone: "danger" },
  closed: { label: "Taken back", tone: "neutral" },
});

/** THE AGENT'S OWN. Costs, the first page: what changed, how much it matters and what to do about it,
 * from `GET /app/costs`. Every figure and amount comes ready from `domain/`. */
export const costsArea: AppArea = {
  id: "costs",
  label: "Costs",
  icon: ChartIcon,
  path: "/",
  routes: () => [
    { index: true, Component: CostsPage },
    { path: "costs", element: <Navigate to="/" replace /> },
  ],
};

function CostsPage() {
  const api = useAreaApi(costsApi);
  const query = useQuery(queryOptions({ queryKey: ["costs"], queryFn: ({ signal }) => api.read(signal), refetchInterval: watchInterval<Costs>() }));
  const { mayChange } = useWhoami();
  const queryClient = useQueryClient();
  const check = useAction();
  const data = query.data;
  const report = typeof data?.report === "string" ? null : data?.report;
  const checkNow = () =>
    check.run(async () => {
      try {
        await api.check();
      } catch (error) {
        // A refusal is an answer. Anything else may have started a check, so say so before a second one.
        if (!isApiError(error) || error.kind === "unknown-outcome")
          return { status: "error", retryable: false, message: "No answer came back, so a check may have started. See whether one is running or has finished before you try again." };
        return { status: "error", retryable: true, message: error.message };
      }
      await queryClient.invalidateQueries({ queryKey: ["costs"] });
      return { status: "success" };
    });
  return (
    <div className="flex flex-col gap-page-section" data-origin="own">
      <AppPageHeader
        description={report ? `${report.account}, up to ${date(report.day)}` : "What changed in your AWS costs, and what you could save."}
        actions={
          mayChange ? (
            check.blocked && !data?.checking ? (
              <Button variant="outline" onClick={check.acknowledge}>
                I checked, let me try again
              </Button>
            ) : (
              <Button variant="outline" disabled={check.busy || check.blocked || data?.checking} onClick={() => void checkNow()}>
                {data?.checking ? "Checking…" : "Check now"}
              </Button>
            )
          ) : undefined
        }
      >
        <AppPageTitle>Costs</AppPageTitle>
      </AppPageHeader>
      {check.result?.status === "error" ? <Alert variant="destructive">{check.result.message}</Alert> : null}
      {data?.problem ? <Alert variant="destructive">The last check failed: {data.problem}</Alert> : null}
      <AsyncContent
        {...queryContentProps(query, "Couldn't load the costs.")}
        {...(data && !report ? { state: "empty" as const } : {})}
        emptyTitle={data?.report ? "The last report can't be shown" : "No check has finished yet"}
        emptyDescription={
          data?.checking
            ? "A check is waiting or running. It takes seconds for the made-up company and a few minutes for a real account. If nothing happens, the worker isn't running: start it as the README says."
            : data?.report
              ? "It was made by an earlier version of this agent. Choose Check now for a new one."
              : "Once a day this agent looks at your AWS bill and says what changed, why, and what you could save. Until you connect your own account, it looks at a made-up company. Choose Check now for the first report."
        }
      >
        {report ? <ReportView report={report} /> : null}
      </AsyncContent>
    </div>
  );
}

function ReportView({ report }: { report: Report }) {
  return (
    <div className="flex flex-col gap-page-section">
      {report.sample ? (
        <Alert>
          <AlertTitle>This is an example with a made-up company</AlertTitle>
          <AlertDescription>
            Once a day this agent looks at an AWS bill, says what changed and why, and suggests what to save. To make it yours, paste the prompt from the README into Claude
            Code or Codex.
          </AlertDescription>
        </Alert>
      ) : null}
      <Summary report={report} />
      {report.gaps.length ? <Alert variant="warning">Some things couldn't be read, so they are missing here: {report.gaps.join("; ")}</Alert> : null}
      {report.changes.length ? (
        <AppPageSection title="What changed" description={`On ${date(report.day)}, compared with the two weeks before.`}>
          {report.changes.map((item) => (
            <ChangeCard key={item.service} item={item} />
          ))}
        </AppPageSection>
      ) : null}
      <AppPageSection
        id="savings"
        title="What you could save"
        description={
          report.destination_problem ??
          (report.destination
            ? `Approve one and it becomes an issue in ${report.destination}, for someone to do. Nothing in AWS is changed.`
            : report.sample
              ? "These are made up, so there is nothing to approve. For your own account you approve or decline each one, and an approved one becomes a GitHub issue."
              : "These are only suggestions: nothing in AWS is changed. To approve them here and turn them into GitHub issues, connect a repository as the README says.")
        }
      >
        {report.savings.length ? report.savings.map((item) => <SavingCard key={item.id} item={item} />) : <p>{report.gaps.length ? "Nothing to suggest from what could be read." : "Nothing to suggest today."}</p>}
        {report.left_out.length ? (
          <Details title={`${report.left_out.length} left out, and why`}>
            <Facts items={report.left_out.map((item) => ({ name: item.title, value: item.why }))} />
          </Details>
        ) : null}
      </AppPageSection>
      <AppPageSection title="Cost of each day" description={`The last bar is ${date(report.daily.at(-1)?.day ?? report.day)}. Newer days are left out, because AWS is still adding to them.`}>
        <DailyCost daily={report.daily} />
      </AppPageSection>
    </div>
  );
}

/** The answer in one look: what happened, what it comes to, and how many things could be done. */
function Summary({ report }: { report: Report }) {
  const { mayChange } = useWhoami();
  const { month, explanation, savings } = report;
  return (
    <section aria-labelledby="summary" className="flex flex-col gap-4">
      <h2 id="summary" className="max-w-3xl text-xl font-semibold tracking-tight">
        {headline(report)}
      </h2>
      {explanation?.text ? <p className="max-w-prose whitespace-pre-line">{explanation.text}</p> : null}
      {explanation?.problem ? <p className="text-sm text-muted-foreground">{explanation.problem}</p> : null}
      <MetricGroup className="grid-cols-2 max-sm:[&>:nth-child(3)]:col-span-2">
        {month ? <Metric label="A usual month" value={month.usual} description="At the average of the two weeks before." /> : null}
        {month && report.changes.length ? <Metric label="A month if this lasts" value={month.if_it_lasts} description={`${moreOrLess(month.change)} than usual.`} /> : null}
        <Metric label="Ways to save" value={savings.length} description={savings[0] ? `The largest saves ${savings[0].estimate}.` : null}>
          {savings.length ? (
            <a className="underline underline-offset-4" href="#savings">
              See them
            </a>
          ) : null}
        </Metric>
      </MetricGroup>
      {mayChange && explanation?.text && !explanation.problem ? (
        <Button variant="outline" className="self-start" render={<Link to="/conversations/new" state={{ text: `Why did our costs change on ${date(report.day)}?` }} />}>
          Ask about this
        </Button>
      ) : null}
    </section>
  );
}

function headline({ month, changes, gaps }: Report) {
  if (!month) return "There aren't two weeks of costs to compare with yet, or they couldn't be read.";
  if (!changes.length) return gaps.length ? "Nothing unusual in what could be read." : "Nothing unusual: every service cost about what it usually does.";
  const [first, ...others] = changes;
  const what = others.length ? `${changes.length} services cost more or less than usual.` : `${first.title} cost ${first.monthly.startsWith("-") ? "less" : "more"} than usual.`;
  return `${what} If this lasts, you pay ${moreOrLess(month.change)} a month.`;
}

const moreOrLess = (amount: string) => (amount.startsWith("-") ? `${amount.slice(1)} less` : `${amount} more`);

/** One bar a day. Each bar names its day and cost on hover and focus, and the table holds them all. */
function DailyCost({ daily }: { daily: Report["daily"] }) {
  const most = Math.max(...daily.map((item) => Number(item.cost)), 0);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex gap-3">
        <div className="flex h-40 flex-col justify-between text-right text-xs text-muted-foreground tabular-nums" aria-hidden="true">
          <span>{dollars(most)}</span>
          <span>$0</span>
        </div>
        <div className="flex h-40 flex-1 items-end gap-0.5 border-b" role="group" aria-label="Cost for each day">
          {daily.map((item) => (
            <Tooltip key={item.day}>
              <TooltipTrigger
                aria-label={`${date(item.day)}: ${dollars(Number(item.cost))}`}
                className="group flex h-full min-w-0 flex-1 items-end justify-center rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <span
                  className="w-full max-w-6 rounded-t bg-chart-2 group-hover:opacity-80"
                  style={{ height: `${most > 0 ? Math.max(0, (Number(item.cost) / most) * 100) : 0}%` }}
                />
              </TooltipTrigger>
              <TooltipContent>
                {date(item.day)}: {dollars(Number(item.cost))}
              </TooltipContent>
            </Tooltip>
          ))}
        </div>
      </div>
      <Details title="Show as a table">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Day</TableHead>
              <TableHead className="text-right">Cost</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {daily.toReversed().map((item) => (
              <TableRow key={item.day}>
                <TableCell>{date(item.day)}</TableCell>
                <TableCell className="text-right tabular-nums">{dollars(Number(item.cost))}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Details>
    </div>
  );
}

function ChangeCard({ item }: { item: Report["changes"][number] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{item.title}</CardTitle>
        <CardAction className="font-medium tabular-nums">{moreOrLess(item.monthly)} a month</CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        <p>{item.is_new ? `This is new. It cost ${item.cost} that day.` : `It cost ${item.cost} that day. It usually costs ${item.usual}.`}</p>
        {item.activity.length ? (
          <div>
            <p className="font-medium">A possible cause: this happened in AWS around then</p>
            <ul className="list-disc pl-5">
              {item.activity.map((event) => (
                <li key={event.words} className="break-words">
                  {capital(event.words)}
                  {event.count > 1 ? `, ${event.count} times` : ""}
                  {event.resources.length ? `: ${event.resources.join(", ")}` : ""} ({date(event.first.slice(0, 10))})
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <p>The cause isn't known: nothing in AWS was seen to change around then.</p>
        )}
        <p>
          <span className="font-medium">What you can do: </span>
          {item.monthly.startsWith("-")
            ? "check that nothing stopped by accident."
            : item.activity.length
              ? "ask whoever runs this whether what happened explains the cost, and whether they expected it."
              : "ask the people who use this service whether they expected it."}
        </p>
        <Details title="What AWS charged for">
          <Facts items={item.usage.map((part) => ({ name: part.name, value: `${moreOrLess(part.change)} a day` }))} />
        </Details>
      </CardContent>
    </Card>
  );
}

function SavingCard({ item }: { item: Report["savings"][number] }) {
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle className="break-words">{item.title}</CardTitle>
        <CardAction className="font-medium tabular-nums">Saves {item.estimate}</CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        <p className="text-muted-foreground">Before you do it: {item.risk}</p>
        {item.proposal ? (
          <div className="flex flex-wrap items-center gap-3">
            {item.proposal.status === "pending_approval" ? (
              <Button size="sm" render={<a href={`/cayu/inbox?session_id=${encodeURIComponent(item.proposal.session_id)}`}>Approve or decline</a>} />
            ) : (
              <answers.Badge status={item.proposal.status} />
            )}
            {item.proposal.url ? (
              <a className="underline underline-offset-4" href={item.proposal.url}>
                Open the issue
              </a>
            ) : null}
            {item.proposal.reason ? <span className="text-muted-foreground">{item.proposal.reason}</span> : null}
          </div>
        ) : null}
        <Details title="Evidence">
          <Facts items={[...item.evidence, { name: "Where the amount comes from", value: item.basis }]} />
        </Details>
      </CardContent>
    </Card>
  );
}

function Details({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-muted-foreground">{title}</summary>
      <div className="pt-2">{children}</div>
    </details>
  );
}

const capital = (words: string) => words.charAt(0).toUpperCase() + words.slice(1);

function Facts({ items }: { items: { name: string; value: string }[] }) {
  return (
    <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-[max-content_1fr]">
      {items.map((item) => (
        <div key={item.name} className="contents">
          <dt className="text-muted-foreground">{item.name}</dt>
          <dd className="break-words">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}

const dollars = (value: number) => value.toLocaleString("en-US", { style: "currency", currency: "USD" });
/** A bill's day is a UTC day, whatever the reader's time zone. */
const date = (day: string) => new Date(`${day}T00:00:00Z`).toLocaleDateString("en-US", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
