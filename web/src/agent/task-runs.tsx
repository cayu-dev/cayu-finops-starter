import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AppPageHeader, AppPageSection, AppPageTitle } from "@kit/layouts/app";
import { Task01Icon } from "@kit/icons";
import type { AppArea } from "../app/area";
import { useAreaApi, useWhoami } from "../app/services";
import { TaskRuns, taskRunsApi, taskRunsQuery } from "../blocks/task-runs";
import { SeriesPauseButton, TaskSeriesList, taskSeriesApi, taskSeriesKey, taskSeriesQuery } from "../blocks/task-series";

/**
 * THE AGENT'S OWN. Checks: the daily schedule, from `GET /app/task-series`, and each check, from
 * `GET /app/task-runs`. A role that may change things pauses and resumes the schedule here.
 */
export const taskRunsArea: AppArea = {
  id: "task-runs",
  label: "Checks",
  icon: Task01Icon,
  path: "/task-runs",
  routes: () => [{ path: "task-runs", Component: TaskRunsPage }],
};

function TaskRunsPage() {
  const api = useAreaApi(taskRunsApi);
  const runs = useQuery(taskRunsQuery(api));
  return (
    <div className="flex flex-col gap-page-section" data-origin="own">
      <AppPageHeader description="When the agent checks your costs, and each check it made.">
        <AppPageTitle>Checks</AppPageTitle>
      </AppPageHeader>
      <Schedules />
      <AppPageSection title="Every check">
        <TaskRuns
          label="Checks"
          query={runs}
          itemLabel={{ singular: "check", plural: "checks" }}
          emptyDescription="Each check shows here."
        />
      </AppPageSection>
    </div>
  );
}

function Schedules() {
  const api = useAreaApi(taskSeriesApi);
  const series = useQuery(taskSeriesQuery(api));
  const queryClient = useQueryClient();
  const { mayChange } = useWhoami();
  // Resuming a series may queue its next occurrence, which is a run too.
  const refresh = () => Promise.all([queryClient.invalidateQueries({ queryKey: taskSeriesKey }), queryClient.invalidateQueries({ queryKey: ["task-runs"] })]);
  return (
    <AppPageSection title="Schedules" description="The daily check. Pause it to stop checking for a while.">
      <TaskSeriesList
        label="Schedules"
        query={series}
        actions={mayChange ? (row) => <SeriesPauseButton api={api} row={row} onChanged={refresh} /> : undefined}
        emptyDescription="The daily check shows here once the worker has started."
      />
    </AppPageSection>
  );
}
