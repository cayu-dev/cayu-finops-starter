import { expect, test } from "@playwright/test";

/** THE AGENT'S OWN. The Costs page says what to do before the first check has finished. */
test("the Costs page explains how to get a first report", async ({ page }) => {
  await page.route("**/app/costs", (route) => route.fulfill({ json: { report: null, checking: false, problem: null } }));
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Costs" })).toBeVisible();
  await expect(page.getByText("No check has finished yet")).toBeVisible();
  await expect(page.getByRole("button", { name: "Check now" })).toBeEnabled();
});

test("with made-up data the page says so, then what changed, what it comes to and what to do", async ({ page }) => {
  const report = {
    account: "Velomarrow", day: "2026-03-12", sample: true, compared: true, destination: null, destination_problem: null,
    explanation: { text: "The network bill went up.", problem: "A person wrote this example." }, gaps: [],
    month: { usual: "$599.31", change: "$580.74", if_it_lasts: "$1,180.05" },
    daily: [{ day: "2026-03-12", cost: "38.79" }],
    changes: [{ service: "EC2 - Other", title: "Network gateways", cost: "$21.18", usual: "$2.10", monthly: "$580.74", is_new: false, usage: [], activity: [{ words: "stop instances", count: 1, first: "2026-03-12T09:00:00+00:00", resources: ["i-1"] }] }],
    savings: [{ id: "a", title: "Stop the idle server", estimate: "$73.05 a month", basis: "AWS", evidence: [], risk: "Ask first.", proposal: { session_id: "saving-1", status: "pending_approval", reason: null, url: null } }],
    left_out: [{ id: "b", title: "Stop the standby", why: "It is idle on purpose." }],
  };
  await page.route("**/app/costs", (route) => route.fulfill({ json: { report, checking: false, problem: null } }));
  // Its old address still works.
  await page.goto("/costs");
  await expect(page).toHaveURL(/:\d+\/$/);
  await expect(page.getByText("made-up company")).toBeVisible();
  // Nobody takes the example's words for a model's.
  await expect(page.getByText("A person wrote this example.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Ask about this" })).toHaveCount(0);
  // An event nearby proves nothing: undoing this one would cost more.
  await expect(page.getByText("A possible cause")).toBeVisible();
  await expect(page.getByText(/brings the cost back|undo/)).toHaveCount(0);
  const headings = await page.getByRole("heading", { level: 2 }).allTextContents();
  expect(headings).toEqual(["Network gateways cost more than usual. If this lasts, you pay $580.74 more a month.", "What changed", "What you could save", "Cost of each day"]);
  await expect(page.getByRole("link", { name: "Approve or decline" })).toHaveAttribute("href", "/cayu/inbox?session_id=saving-1");
  await page.getByText("1 left out, and why").click();
  await expect(page.getByText("It is idle on purpose.")).toBeVisible();
});

test("a check that couldn't read everything never says that all is well", async ({ page }) => {
  const report = {
    account: "Velomarrow", day: "2026-03-12", sample: false, compared: true, destination: "example/infra", destination_problem: null, explanation: null,
    gaps: ["idle resources in us-east-1: AccessDenied"], month: { usual: "$599.31", change: "$0.00", if_it_lasts: "$599.31" },
    daily: [], changes: [], savings: [], left_out: [],
  };
  await page.route("**/app/costs", (route) => route.fulfill({ json: { report, checking: false, problem: null } }));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Nothing unusual in what could be read." })).toBeVisible();
  await expect(page.getByText("Nothing to suggest from what could be read.")).toBeVisible();
  await expect(page.getByText("idle resources in us-east-1: AccessDenied")).toBeVisible();
});

test("a report from an earlier version asks for a new check", async ({ page }) => {
  await page.route("**/app/costs", (route) => route.fulfill({ json: { ...empty, report: { day: "2026-03-12", savings: [] } } }));
  await page.goto("/");
  await expect(page.getByText("The last report can't be shown")).toBeVisible();
  await expect(page.getByRole("button", { name: "Check now" })).toBeEnabled();
});

const empty = { report: null, checking: false, problem: null };

test("a refused check says why, and can be tried again", async ({ page }) => {
  await page.route("**/app/costs", (route) => route.fulfill({ json: empty }));
  await page.route("**/app/costs/check", (route) => route.fulfill({ status: 403, json: { detail: "Only an operator may do this." } }));
  await page.goto("/");
  await page.getByRole("button", { name: "Check now" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByText("No answer came back")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Check now" })).toBeEnabled();
});

test("a check whose answer was lost shows as running once the server says so", async ({ page }) => {
  let running = false;
  await page.route("**/app/costs", (route) => route.fulfill({ json: { ...empty, checking: running } }));
  await page.route("**/app/costs/check", (route) => route.abort());
  await page.goto("/");
  await page.getByRole("button", { name: "Check now" }).click();
  await expect(page.getByText("No answer came back")).toBeVisible();
  await expect(page.getByRole("button", { name: "I checked, let me try again" })).toBeVisible();
  running = true;
  // The page reads again by itself.
  await expect(page.getByRole("button", { name: "Checking…" })).toBeDisabled({ timeout: 20_000 });
});
