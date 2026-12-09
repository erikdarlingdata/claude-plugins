// Self-test for the context-wall notices: node --experimental-strip-types tools/context-wall-notices-selftest.mts
// Checks that the no-code-yet nudge reaches lanes only, and that read-only agents are never told to push a PR.
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const dir = mkdtempSync(join(tmpdir(), "cw-"));
writeFileSync(join(dir, "context-wall.json"), JSON.stringify({ nudge: 100, warn1: 200, warn2: 300, wall: 400 }));
process.env.PI_CODING_AGENT_DIR = dir;
const { default: contextWall, agentTypeOf, nudgeApplies, clock } = await import("../subagent-extensions/context-wall.ts");

let bad = 0;
const check = (name: string, got: unknown, want: unknown) => {
  if (got !== want) { bad++; console.log("FAIL", name, "got", JSON.stringify(got), "want", JSON.stringify(want)); }
};

check("type from session name", agentTypeOf("worker-opus#92b044e6"), "worker-opus");
check("no session name", agentTypeOf(undefined), null);
check("lane gets nudge", nudgeApplies("lane", ["lane"]), true);
check("lane-opus gets nudge", nudgeApplies("lane-opus", ["lane"]), true);
check("worker-opus no nudge", nudgeApplies("worker-opus", ["lane"]), false);
check("reviewer no nudge", nudgeApplies("reviewer", ["lane"]), false);
check("laneway is not lane", nudgeApplies("laneway", ["lane"]), false);
check("unknown type keeps nudge", nudgeApplies(null, ["lane"]), true);

// Drive the extension's handlers with a fake pi and a fake context.
function agent(sessionName: string) {
  const handlers: Record<string, (e: any, c: any) => any> = {};
  contextWall({ on: (ev: string, fn: any) => { handlers[ev] = fn; } } as any);
  let tokens = 0;
  const ctx = {
    cwd: "/tmp",
    getContextUsage: () => ({ tokens }),
    sessionManager: { getEntries: () => [], getSessionName: () => sessionName },
  };
  return {
    at(n: number) { tokens = n; return this; },
    note(): string {
      const r = handlers.tool_result({ content: [{ type: "text", text: "x" }] }, ctx);
      return r ? r.content.map((c: any) => c.text).join("").replace(/^x/, "") : "";
    },
    call(toolName: string, input: unknown) { return handlers.tool_call({ toolName, input }, ctx); },
  };
}

const lane = agent("lane#aaaa1111").at(150);
check("lane nudge text", lane.note().includes("Stop investigating"), true);

const reader = agent("worker-opus#bbbb2222").at(150);
check("read-only worker gets no nudge", reader.note(), "");
const w1 = reader.at(250).note();
check("read-only warn1 says final message", w1.includes("put your report in your final message"), true);
check("read-only warn1 does not say push", /push a draft PR|nothing is pushed/.test(w1), false);
const wallMsg = String(reader.at(450).call("read", { path: "/tmp/x" })?.reason ?? "");
check("read-only wall blocks read", wallMsg.startsWith("context-wall:"), true);
check("read-only wall says final message", wallMsg.includes("Put your report in your final message"), true);
check("read-only wall does not say commit", wallMsg.includes("Commit and push"), false);

const coder = agent("lane#cccc3333").at(50);
coder.call("edit", { path: "/tmp/src/a.cs" });
const c1 = coder.at(250).note();
check("coder warn1 says push first", c1.includes("nothing is pushed yet"), true);
check("coder warn1 says PR body", c1.includes("PR body"), true);
const cw = String(coder.at(450).call("read", { path: "/tmp/x" })?.reason ?? "");
check("coder wall says commit and push", cw.includes("Commit and push what you have"), true);

// Periodic limits report. Fake clock; 120-minute watchdog hard stop gives a warning at 110.
const cfgPath = join(dir, "context-wall.json");
const t0 = Date.now();
let nowMs = t0;
clock.now = () => nowMs;
const at = (min: number) => { nowMs = t0 + min * 60_000; };
function rep(wd: unknown, cfg: Record<string, unknown> = {}, tokens = 210_000) {
  writeFileSync(cfgPath, JSON.stringify({ nudge: 100_000, warn1: 230_000, warn2: 240_000, wall: 250_000, ...cfg }));
  writeFileSync(join(dir, "subagent-watchdog.json"), JSON.stringify(wd));
  at(0);
  const a = agent("worker#dddd4444").at(tokens);
  return { a, step: (min: number) => { at(min); return a.note(); } };
}
const hs = { hardStop: { enabled: true, minutes: 120 } };
let r = rep(hs);
check("no report at 14", r.step(14).includes("minutes used"), false);
const r16 = r.step(16);
check("report at 16", r16.includes("16 of 120 minutes used (the watchdog's hard stop; the wall blocks most tools at 115 minutes)"), true);
check("report has context, total use and wall", r16.includes("context 210k, total token use 0k; the wall is at 250k"), true);
check("none again same interval", r.step(20).includes("minutes used"), false);
check("second report at 31", r.step(31).includes("31 of 120 minutes used"), true);
check("none at or past warning", r.step(111).includes("minutes used"), false);
r = rep(hs, { reportEveryMinutes: 0 });
check("off when 0", r.step(16).includes("minutes used"), false);
r = rep(hs, { reportEveryMinutes: "0" });
check("off when string 0", r.step(16).includes("minutes used"), false);
r = rep(hs, { reportEveryMinutes: -5 });
check("off when negative", r.step(16).includes("minutes used"), false);
r = rep({ hardStop: { enabled: false, minutes: 120 } });
const nh = r.step(16);
check("no-hardStop wording", nh.includes("16 minutes used, context 210k") && !nh.includes("of 120"), true);
// Null minute limits: reports keep coming, with no upper bound.
check("null limits: report at 61", r.step(61).includes("61 minutes used"), true);
// Report and a size notice on the same tool result.
r = rep(hs, {}, 235_000);
const both = r.step(16);
check("report and size notice together", both.includes("16 of 120 minutes used") && both.includes("warning 1 of 2"), true);
// Enabled hard stop without minutes: the watchdog's default (45) applies; warn at 35.
r = rep({ hardStop: { enabled: true } });
check("default hard-stop minutes in report", r.step(16).includes("16 of 45 minutes used"), true);
check("default hard-stop minutes warn at 35", r.step(36).includes("Start no new step"), true);
r = rep({ hardStop: { enabled: true, minutes: null } });
check("explicit null minutes = no minute limit", r.step(16).includes("16 minutes used, context"), true);
// The wall's own minute limit is earlier than the hard stop: name it.
r = rep(hs, { warnMinutes: 50, wallMinutes: 60 });
check("wall minute named when earlier", r.step(16).includes("(the watchdog's hard stop; the wall blocks most tools at 60 minutes)"), true);
r = rep({ hardStop: { enabled: false } }, { warnMinutes: 50, wallMinutes: 60 });
check("wall minute named without hard stop", r.step(16).includes("16 minutes used (the wall blocks most tools at 60 minutes)"), true);
at(0);

console.log(bad === 0 ? "all notice checks pass" : `${bad} failed`);
if (bad) process.exit(1);
