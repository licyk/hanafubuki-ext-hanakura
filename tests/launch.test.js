import test from "node:test";
import assert from "node:assert/strict";
import { createLauncher } from "../ui/launch.js";

test("wait for active backend and deduplicate initial/manual opens", async () => {
  const calls = [];
  const states = [];
  const launcher = createLauncher(
    async () => ({ serviceId: "service", relativePath: "/?scope=A#/library" }),
    async (...args) => { calls.push(args); },
    (state) => states.push(state),
  );
  await launcher.launch();
  await Promise.all([launcher.setActive(true), launcher.setActive(true), launcher.launch()]);
  await launcher.setActive(true);
  assert.deepEqual(calls, [["service", "/?scope=A#/library"]]);
  assert.deepEqual(states, ["opening", "opened"]);
});

test("failure does not automatically retry on repeated backend state", async () => {
  let attempts = 0;
  const states = [];
  const launcher = createLauncher(
    () => { if (!attempts++) throw Error("startup error"); return { serviceId: "service", relativePath: "/" }; },
    async () => {},
    (state) => states.push(state),
  );
  await launcher.setActive(true);
  await launcher.setActive(true);
  assert.equal(attempts, 1);
  await launcher.launch();
  assert.deepEqual(states, ["opening", "failed", "opening", "opened"]);
});

test("late reply after deactivation cannot attach or overwrite a newer manual retry", async () => {
  let done;
  let started = 0;
  const calls = [];
  const states = [];
  const launcher = createLauncher(
    () => started++ === 0 ? new Promise((resolve) => { done = resolve; }) : Promise.resolve({ serviceId: "new", relativePath: "/?scope=B#/library" }),
    async (...args) => { calls.push(args); },
    (state) => states.push(state),
  );
  const old = launcher.setActive(true);
  await Promise.resolve();
  launcher.setActive(false);
  launcher.setActive(true);
  await launcher.launch();
  done({ serviceId: "old", relativePath: "/?scope=A#/library" });
  await old;
  assert.deepEqual(calls, [["new", "/?scope=B#/library"]]);
  assert.deepEqual(states, ["opening", "opening", "opened"]);
});
