/** Translate of the pinned Board inspector's inspect-places.test.ts cases.
 * Board's custom-page case does not apply: Plasma has no embeddable custom pages. */
import assert from "node:assert/strict";
import { places, find } from "../../web/src/lib/places.ts";

const CHANNELS = ["teams/web/deploys", "general", "ops/deploys", "deploys", "teams/web/bugs", "redeploys", "incidents"];
const OPS = ["inboxItems", "channels", "tasks", "searchThreads"];
const all = places(CHANNELS, "w1", OPS);
const found = (typed) => find(all, typed).map((place) => place.kind === "channel" ? `#${place.name}` : place.name);

// A view is offered only when the workspace advertises its operation, as in the sidebar.
assert.deepEqual(places(CHANNELS, "w1", []).map((place) => place.name), ["Settings", "deploys", "general", "incidents", "ops/deploys", "redeploys", "teams/web/bugs", "teams/web/deploys"]);
assert.deepEqual(places(CHANNELS, "w1", ["channels"]).map((place) => place.name), ["Activity", "Channels", "Settings", "deploys", "general", "incidents", "ops/deploys", "redeploys", "teams/web/bugs", "teams/web/deploys"]);
assert.deepEqual(places(CHANNELS, "w1", ["tasks", "searchThreads"]).map((place) => place.name), ["Tasks", "Search", "Settings", "deploys", "general", "incidents", "ops/deploys", "redeploys", "teams/web/bugs", "teams/web/deploys"]);

// lists the views, then every channel by name, with nothing typed
assert.deepEqual(found(""), ["Inbox", "Activity", "Channels", "Tasks", "Search", "Settings", "#deploys", "#general", "#incidents", "#ops/deploys", "#redeploys", "#teams/web/bugs", "#teams/web/deploys"]);
assert.deepEqual(found("   "), found(""));

// goes to the route a name is for
const opens = (name) => all.find((place) => place.name === name).to;
assert.deepEqual(opens("Inbox"), { page: "inbox", workspace: "w1" });
assert.deepEqual(opens("Activity"), { page: "activity", workspace: "w1" });
assert.deepEqual(opens("Channels"), { page: "channel", workspace: "w1" });
assert.deepEqual(opens("Tasks"), { page: "tasks", workspace: "w1" });
assert.deepEqual(opens("Search"), { page: "search", workspace: "w1" });
assert.deepEqual(opens("Settings"), { page: "settings", workspace: "w1" });
assert.deepEqual(opens("teams/web/deploys"), { page: "channel", workspace: "w1", path: "teams/web/deploys" });

// puts a name that starts with what was typed first, then a part that does, then a name that holds it
assert.deepEqual(found("deploys"), ["#deploys", "#ops/deploys", "#teams/web/deploys", "#redeploys"]);

// finds a name by its letters in order, after every name that holds them together
assert.deepEqual(found("twd"), ["#teams/web/deploys"]);
// Only `incidents` holds `ts` together. The rest have a `t`, then an `s` somewhere after it.
assert.deepEqual(found("ts"), ["#incidents", "Tasks", "Settings", "#teams/web/bugs", "#teams/web/deploys"]);

// finds only the names that hold every word typed, whatever its case
assert.deepEqual(found("web bugs"), ["#teams/web/bugs"]);
assert.deepEqual(found("Web DEP"), ["#teams/web/deploys"]);
assert.deepEqual(found("web general"), []);

// finds a view like any channel
assert.deepEqual(found("task"), ["Tasks"]);
assert.deepEqual(found("search"), ["Search"]);
assert.deepEqual(found("activity"), ["Activity"]);
assert.deepEqual(found("zzz"), []);

console.log("PASS: places ordering, routes, fuzzy scoring, multi-word and empty results");
