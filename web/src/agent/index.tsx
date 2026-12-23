import type { AgentIdentity, AppArea, ShellParts } from "../app/area";
import { conversationsArea } from "./conversations";
import { costsArea } from "./costs";
import { taskRunsArea } from "./task-runs";

/**
 * THE AGENT'S OWN. What the generated shell shows for this Agent: its name and its areas in
 * navigation order. An area of its own is an `AppArea` in this folder; listing it here adds it.
 * The shell adds the links to Cayu's Inbox and Developer dashboard.
 */
export const identity: AgentIdentity = {
  name: "FinOps",
  group: "Agent",
  description: "Watches your AWS costs and suggests savings",
};

export const areas: AppArea[] = [costsArea, conversationsArea, taskRunsArea];

export const shell: ShellParts = {};
