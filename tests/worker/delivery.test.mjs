import assert from "node:assert/strict";
import {createHmac} from "node:crypto";
import test from "node:test";
import worker, {Health, ReviewOwner} from "../../src/worker/worker.mjs";

const sign = (secret, body) => "sha256=" + createHmac("sha256", secret).update(body).digest("hex");

test("enqueue only verified routing metadata and confirm matching completion", async t => {
  const messages = [];
  const env = {WEBHOOK_SECRET: "github", QUEUE_SECRET: "queue", BACKEND_URL: "https://example.invalid",
               REVIEWS: {send: async msg => messages.push(msg)}};
  const body = JSON.stringify({action:"opened", installation:{id:1}, repository:{full_name:"o/r"},
                               pull_request:{number:2, body:"private"}});
  const receive = secret => worker.fetch(new Request("https://worker.invalid/webhook", {
    method: "POST", body, headers: {"X-Hub-Signature-256": sign(secret, body),
    "X-GitHub-Event":"pull_request", "X-GitHub-Delivery":"abc"}
  }), env);
  assert.equal((await receive("wrong")).status, 401);
  assert.equal((await receive("github")).status, 202);
  assert.equal(messages.length, 1);
  assert.ok(!JSON.stringify(messages).includes("private"));
  let ack = 0, retry = 0;
  const batch = {messages: [{body: messages[0], ack: () => ack++, retry: () => retry++}]};
  const replies = [new Response("warming"), new Response(null, {status:202}),
                   new Response(null, {headers:{"X-Garmrr-Done":"abc"}})];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    assert.equal(url.pathname, "/jobs");
    assert.equal(init.headers["X-Garmrr-Signature"], sign("queue", init.body));
    return replies.shift();
  });
  for (let i=0; i<3; i++) await worker.queue(batch, env);
  assert.equal(ack, 1);
  assert.equal(retry, 2);
});

test("a conversation resolved by a person is queued, one resolved by an app is not", async () => {
  const messages = [];
  const env = {WEBHOOK_SECRET: "github", QUEUE_SECRET: "queue", BACKEND_URL: "https://example.invalid",
               REVIEWS: {send: async msg => messages.push(msg)}};
  const send = type => {
    const body = JSON.stringify({action:"resolved", installation:{id:1}, repository:{full_name:"o/r"},
                                 pull_request:{number:2}, thread:{comments:[{body:"private"}]}, sender:{type}});
    return worker.fetch(new Request("https://worker.invalid/webhook", {method: "POST", body, headers: {
      "X-Hub-Signature-256": sign("github", body), "X-GitHub-Event":"pull_request_review_thread", "X-GitHub-Delivery":"abc"}}), env);
  };
  assert.equal((await send("Bot")).status, 204);
  assert.equal((await send("User")).status, 202);
  assert.equal(messages.length, 1);
  assert.deepEqual([messages[0].payload.action, messages[0].payload.pull_request.number], ["resolved", 2]);
  assert.ok(!JSON.stringify(messages).includes("private"));
});

test("pending hands off to a delayed poll before ack, failed sends retain delivery", async t => {
  const events = [];
  const msg = {body:{delivery:"job"}, timestamp:new Date(), attempts:60,
               ack:()=>events.push("ack"), retry:()=>events.push("retry")};
  const env = {BACKEND_URL:"https://example.invalid", QUEUE_SECRET:"queue",
    REVIEWS:{send:async (body, options)=>events.push([body.delivery, options.delaySeconds])}};
  t.mock.method(globalThis, "fetch", async () => new Response(null,
    {status:202, headers:{"X-Garmrr-Pending":"job"}}));
  await worker.queue({messages:[msg]}, env);
  assert.deepEqual(events, [["job",60], "ack"]);
  env.REVIEWS.send = async () => { throw Error("offline"); };
  await worker.queue({messages:[msg]}, env);
  assert.equal(events.at(-1), "retry");
});

test("plain HTTP reaches a container but never a public host", async t => {
  const called = [];
  t.mock.method(globalThis, "fetch", async url => {
    called.push(url.host);
    return new Response(null, {headers:{"X-Garmrr-Done":"job"}});
  });
  for (const BACKEND_URL of ["http://garmrr:8080", "http://example.invalid", "http://10.0.0.1", "http://167772161"])
    await worker.queue({messages:[{body:{delivery:"job"}, ack:()=>{}, retry:()=>{}}]},
      {BACKEND_URL, QUEUE_SECRET:"queue"});
  assert.deepEqual(called, ["garmrr:8080"]);
});

test("one PR owner, expiry, fencing, idempotent completion and bounded failures", async t => {
  const rows = new Map();
  const storage = {transaction:fn=>fn(storage), get:key=>rows.get(key),
    put:(key,val)=>rows.set(key,val), delete:key=>rows.delete(key), getAlarm:()=>1};
  const object = new ReviewOwner({storage});
  const send = async (action, owner, generation, delivery="d") =>
    (await object.fetch({json:async()=>({action,owner,generation,delivery})})).json();
  assert.equal((await send("claim","a")).state,"claimed");
  assert.equal((await send("claim","b")).state,"pending");
  rows.get("lease").until = 0;
  assert.equal((await send("claim","b")).generation,2);
  assert.equal((await send("renew","a",1)).state,"lost");
  assert.equal((await send("finish","a",1)).state,"lost");
  assert.equal((await send("finish","b",2)).state,"done");
  assert.equal((await send("claim","c")).state,"done");
  for (let i=0;i<3;i++) {
    const lease = await send("claim","f",null,"other");
    await send("release","f",lease.generation,"other");
  }
  assert.equal((await send("claim","f",null,"other")).state,"failed");
});

test("no quota uses up every attempt and the reason survives", async () => {
  const rows = new Map();
  const storage = {transaction:fn=>fn(storage), get:key=>rows.get(key),
    put:(key,val)=>rows.set(key,val), delete:key=>rows.delete(key), getAlarm:()=>1};
  const object = new ReviewOwner({storage});
  const send = async (action, generation, delivery, reason) =>
    (await object.fetch({json:async()=>({action,owner:"a",generation,delivery,reason})})).json();
  const {generation} = await send("claim",null,"d");
  await send("release",generation,"d","quota");
  assert.deepEqual(await send("claim",null,"d"), {state:"failed", reason:"quota"});
  const next = await send("claim",null,"next");
  await send("release",next.generation,"next",null);
  assert.equal((await send("claim",null,"next")).state,"claimed");
});

test("crashed runs count as attempts and an unclaimed expired lease stays renewable", async () => {
  const rows = new Map();
  let alarm = null;
  const storage = {transaction:fn=>fn(storage), get:key=>rows.get(key),
    put:(key,val)=>rows.set(key,val), delete:key=>rows.delete(key),
    getAlarm:()=>alarm, setAlarm:at=>{alarm = at;}};
  const object = new ReviewOwner({storage});
  const send = async (action, owner, generation, delivery="d") =>
    (await object.fetch({json:async()=>({action,owner,generation,delivery})})).json();
  const crash = () => { rows.get("lease").until = 1; };
  const first = await send("claim","a");
  assert.ok(alarm);
  crash();
  assert.equal((await send("renew","a",first.generation)).state,"renewed");
  crash();
  const other = await send("claim","b",null,"other");
  assert.equal(rows.get("failed:d").count,1);
  assert.equal(rows.get("failed:other"),undefined);
  assert.equal((await send("renew","a",first.generation)).state,"lost");
  assert.equal((await send("finish","b",other.generation,"other")).state,"done");
  const freed = await send("claim","r",null,"freed");
  assert.equal((await send("release","r",freed.generation,"freed")).state,"released");
  assert.equal((await send("renew","r",freed.generation,"freed")).state,"lost");
  for (let i=0;i<2;i++) {
    assert.equal((await send("claim","c")).state,"claimed");
    crash();
  }
  for (let i=0;i<3;i++) assert.equal((await send("claim","c")).state,"failed");
  assert.equal(rows.get("failed:d").count,3);
  assert.equal((await send("claim","e",null,"next")).state,"claimed");
});

test("only the lease holder reads and adds to the log, and it outlives the job", async () => {
  const rows = new Map();
  const storage = {transaction: fn => fn(storage), get: key => rows.get(key), put: (key, val) => rows.set(key, val),
    delete: keys => [keys].flat().forEach(key => rows.delete(key)), getAlarm: () => 1, setAlarm: () => {},
    list: ({prefix = "", reverse, limit = Infinity, startAfter = ""}) => {
      const found = [...rows].filter(([key]) => key.startsWith(prefix) && key > startAfter).sort(([a], [b]) => a < b ? -1 : 1);
      return new Map((reverse ? found.reverse() : found).slice(0, limit));
    }};
  const object = new ReviewOwner({storage});
  const env = {QUEUE_SECRET: "queue", OWNERS: {getByName: () => ({fetch: (url, init) => object.fetch(new Request(url, init))})}};
  const send = async (action, delivery, generation, more = {}) => {
    const body = JSON.stringify({action, delivery, generation, owner: "a", scope: "1:o/r:2", timestamp: Math.floor(Date.now() / 1000), ...more});
    const res = await worker.fetch(new Request("https://worker.invalid/lease", {method: "POST", body, headers: {
      "X-Garmrr-Lease": createHmac("sha256", "queue").update("lease:" + body).digest("hex")}}), env);
    return res.status === 200 ? res.json() : res.status;
  };
  const first = (await send("claim", "d1")).generation;
  assert.deepEqual(await send("recall", "d1", first), {state: "recalled", entries: []});
  const long = "x".repeat(100_000);
  assert.equal((await send("remember", "d1", first, {part: 1, entry: long})).state, "remembered");
  assert.equal((await send("remember", "d1", first, {part: 2, entry: "two"})).state, "remembered");
  assert.equal((await send("remember", "d1", first, {part: 2, entry: "two"})).state, "remembered");
  assert.equal(await send("remember", "d1", first, {entry: "no part"}), 400);
  assert.equal(await send("renew", "d1", first, {entry: long}), 413);
  await send("finish", "d1", first);
  const next = (await send("claim", "d2")).generation;
  assert.equal((await send("remember", "d1", first, {part: 3, entry: "late"})).state, "done");
  assert.equal((await send("recall", "d2", first)).state, "lost");
  assert.equal((await send("remember", "d2", next, {part: 1, entry: "three"})).state, "remembered");
  assert.deepEqual((await send("recall", "d2", next)).entries, [long, "two", "three"]);
  for (let i = 2; i < 30; i++) await send("remember", "d2", next, {part: i, entry: String(i)});
  const {entries} = await send("recall", "d2", next);
  assert.deepEqual([entries.length, entries.at(-1)], [20, "29"]);
  const aged = days => { for (const row of rows.values()) if (row.entry) row.at = Date.now() - days * 86400000; };
  aged(29);
  await object.alarm();
  assert.equal([...rows.keys()].filter(key => key.startsWith("log:")).length, 31);
  aged(31);
  await object.alarm();
  assert.equal([...rows.keys()].filter(key => key.startsWith("log:")).length, 0);
});

test("an outage alerts once after two misses, and once when it ends", async t => {
  const rows = new Map();
  const env = {BACKEND_URL: "https://example.invalid", ALERT_URL: "https://alerts.invalid/hook"};
  const health = new Health({storage: {get: key => rows.get(key), put: (key, val) => rows.set(key, val)}}, env);
  env.HEALTH = {getByName: () => ({fetch: (url, init) => health.fetch(new Request(url, init))})};
  const up = () => Response.json({ok: true}), loading = () => new Response("<html>waking</html>");
  let reply, accepts = true;
  const alerts = [];
  t.mock.method(console, "error", () => {});
  t.mock.method(globalThis, "fetch", async (url, init) => {
    if (url === env.ALERT_URL) {
      if (accepts) alerts.push(JSON.parse(init.body).text);
      return new Response(null, {status: accepts ? 200 : 500});
    }
    assert.equal(url.pathname, "/readyz");
    return reply();
  });
  const check = async next => { reply = next; await worker.scheduled({}, env); return alerts.length; };
  assert.equal(await check(loading), 0);
  assert.equal(await check(up), 0);
  assert.equal(await check(() => { throw Error("unreachable"); }), 0);
  accepts = false;
  await assert.rejects(check(loading));
  accepts = true;
  assert.equal(await check(loading), 1);
  assert.equal(await check(loading), 1);
  assert.match(alerts[0], /down/);
  assert.equal(await check(up), 2);
  assert.equal(await check(up), 2);
  assert.match(alerts[1], /back up/);
});

test("an event that ran out of retries is reported before it is dropped", async t => {
  const events = [];
  let status = 500;
  t.mock.method(console, "error", () => {});
  t.mock.method(globalThis, "fetch", async (url, init) => {
    events.push(JSON.parse(init.body).text);
    return new Response(null, {status});
  });
  const send = payload => worker.queue({queue: "garmrr-failed", messages: [{body: {delivery: "abc", payload},
    ack: () => events.push("ack"), retry: ({delaySeconds}) => events.push(delaySeconds)}]}, {ALERT_URL: "https://alerts.invalid/hook"});
  await send({repository: {full_name: "o/r"}, pull_request: {number: 2}});
  assert.match(events[0], /o\/r#2.*abc/);
  assert.ok(events[1] * 100 > 24 * 3600);
  status = 200;
  await send({repository: {full_name: "o/r"}, issue: {number: 3}});
  assert.match(events[2], /o\/r#3/);
  assert.equal(events[3], "ack");
});

test("a chip is drawn for any model name and nothing else gets in", async () => {
  const get = path => worker.fetch(new Request("https://worker.invalid" + path), {});
  const known = await get("/chips/openai/gpt-6.1-terra.svg"), other = await get("/chips/ollama/Qwen_3:8b.svg");
  assert.equal(known.headers.get("Content-Type"), "image/svg+xml");
  assert.match(await known.text(), /^<svg .*<title>gpt-6\.1-terra<\/title>.*scale.*<\/svg>$/);
  const plain = await other.text();
  assert.match(plain, /<title>Qwen_3:8b<\/title>/);
  assert.doesNotMatch(plain, /scale|undefined|NaN/);
  assert.doesNotMatch(await (await get("/chips/constructor/x.svg")).text(), /scale/);
  assert.match(await (await get("/chips/profile/product.svg")).text(), /<title>product profile<\/title>/);
  for (const path of ["/chips/openai/%3Cscript%3E.svg", "/chips/openai/a b.svg", "/chips/openai/.png", "/chips/x.svg", "/chips/openai/" + "a".repeat(81) + ".svg"])
    assert.equal((await get(path)).status, 404, path);
});

test("lease rejects oversized bodies, malformed JSON, and missing scope", async () => {
  const leaseSig = (secret, body) => createHmac("sha256", secret).update("lease:" + body).digest("hex");
  let forwarded = 0;
  const env = {
    QUEUE_SECRET: "queue",
    OWNERS: {getByName: () => ({fetch: async () => { forwarded++; return Response.json({state: "claimed"}); }})},
  };
  const send = body => worker.fetch(new Request("https://worker.invalid/lease", {
    method: "POST", body, headers: {"X-Garmrr-Lease": leaseSig("queue", body)},
  }), env);
  const now = Math.floor(Date.now() / 1000);
  assert.equal((await send("x".repeat(2049))).status, 413);
  assert.equal((await send("{not json")).status, 400);
  assert.equal((await send(JSON.stringify({action: "claim", timestamp: now}))).status, 400);
  assert.equal((await send(JSON.stringify({action: "claim", timestamp: now, scope: ""}))).status, 400);
  assert.equal((await send(JSON.stringify({action: "claim", timestamp: now, scope: 123}))).status, 400);
  assert.equal(forwarded, 0);
  const ok = await send(JSON.stringify({action: "claim", timestamp: now, scope: "1:o/r:2"}));
  assert.equal(ok.status, 200);
  assert.equal(forwarded, 1);
});

test("a mention anywhere in a comment is passed on, its words are not", async () => {
  const messages = [];
  const env = {WEBHOOK_SECRET: "github", QUEUE_SECRET: "queue", BACKEND_URL: "https://example.invalid",
               REVIEWS: {send: async msg => messages.push(msg)}};
  for (const text of ["I am not sure about the private lock, @Garmrr what do you think?", "I am not sure about the private lock"]) {
    const body = JSON.stringify({action:"created", installation:{id:1}, repository:{full_name:"o/r"},
                                 issue:{number:2, pull_request:{}}, comment:{body:text, author_association:"OWNER", user:{type:"User"}}});
    await worker.fetch(new Request("https://worker.invalid/webhook", {method: "POST", body, headers: {
      "X-Hub-Signature-256": sign("github", body), "X-GitHub-Event":"issue_comment", "X-GitHub-Delivery":"abc"}}), env);
  }
  assert.deepEqual(messages.map(m => m.payload.comment.type), ["question", "comment"]);
  assert.ok(!JSON.stringify(messages).includes("private"));
});

test("only a comment that asks for a review shows up as a queued one", async () => {
  for (const [text, shown] of [["/garmrr", 1], ["@garmrr full check auth", 1], ["@Garmrr[bot], review", 1], ["/garmr sniff!", 1],
                               ["@garmrr why is this slow?", 0], ["@garmrr walk me through it", 0], ["@garmrr pause", 0], ["/garmrrx", 0]]) {
    const noted = [];
    const env = {WEBHOOK_SECRET: "github", QUEUE_SECRET: "queue", BACKEND_URL: "https://example.invalid", REVIEWS: {send: async () => {}},
                 OWNERS: {getByName: () => ({fetch: async (_, {body}) => noted.push(JSON.parse(body).action)})}};
    const body = JSON.stringify({action:"created", installation:{id:1}, repository:{full_name:"o/r"},
                                 issue:{number:2, pull_request:{}}, comment:{body:text, author_association:"OWNER", user:{type:"User"}}});
    await worker.fetch(new Request("https://worker.invalid/webhook", {method: "POST", body, headers: {
      "X-Hub-Signature-256": sign("github", body), "X-GitHub-Event":"issue_comment", "X-GitHub-Delivery":"abc"}}), env);
    assert.equal(noted.length, shown, text);
  }
});
