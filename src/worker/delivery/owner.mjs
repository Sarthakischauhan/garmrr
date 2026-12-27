// One SQLite-backed object per installation/repository/PR. Store receipts
// separately so later deliveries cannot overwrite an earlier completion.
// It also answers what garmrr is doing here right now, for the review queue, and keeps the agent's log:
// one entry for each time the agent worked, only added to by whoever holds the lease.
const DAY = 86400000;
const RECALLED = 20, PAGE = 16;
const kept = key => key.startsWith("log:") ? 30 * DAY : 7 * DAY;

async function status(storage, now) {
  const newest = async prefix => [...(await storage.list({prefix})).values()].sort((a, b) => b.at - a.at);
  const lease = await storage.get("lease");
  const reviewed = await storage.get("reviewed");
  const running = lease?.until && lease.kind === "review" ? {sha:lease.sha, since:lease.since, alive:lease.until > now} : null;
  const queued = (await newest("queued:")).filter(({at}) => at > now - DAY).map(({sha, at}) => ({sha, since:at}));
  const failed = (await newest("failed:")).find(f => f.count >= 3 && f.kind === "review" && f.at > (reviewed?.at ?? 0));
  return {running, queued, failed:failed ? {since:failed.at, reason:failed.reason ?? null} : null};
}

export class ReviewOwner {
  constructor(ctx) { this.storage = ctx.storage; }

  async fetch(request) {
    const {action, delivery, owner, generation, reason, kind, sha, entry, part} = await request.json();
    const now = Date.now();
    if (action === "status") return Response.json(await status(this.storage, now));
    const result = await this.storage.transaction(async tx => {
      const key = "done:" + delivery;
      if (action === "drop") {
        await tx.delete("queued:" + delivery);
        return {state:"dropped"};
      }
      if (await tx.get(key)) return {state:"done"};
      if (action === "queue") {
        await tx.put("queued:" + delivery, {at:now, ...(sha && {sha})});
        return {state:"queued"};
      }
      const failures = async id => (await tx.get("failed:" + id))?.count ?? 0;
      const charge = async (id, why, what) => tx.put("failed:" + id,
        {count: why === "quota" ? 3 : await failures(id) + 1, at:now, ...(what && {kind:what}), ...(why && {reason:why})});
      const current = await tx.get("lease");
      const live = current && current.until > now;
      if (action === "claim") {
        if (live) return {state:"pending"};
        if (current?.until) {
          await charge(current.delivery, undefined, current.kind);
          await tx.put("lease", {...current, until:0});
        }
        if (await failures(delivery) >= 3) return {state:"failed", reason:(await tx.get("failed:" + delivery)).reason};
        const next = {owner, delivery, generation:(current?.generation ?? 0)+1, until:now+90000,
          since:now, ...(kind && {kind}), ...(sha && {sha})};
        await tx.put("lease", next);
        return {state:"claimed", generation:next.generation};
      }
      if (!current?.until || current.owner !== owner || current.delivery !== delivery ||
          current.generation !== generation) return {state:"lost"};
      if (action === "renew") {
        await tx.put("lease", {...current, until:now+90000, ...(sha && {sha})});
        return {state:"renewed"};
      }
      if (action === "recall") {
        const entries = await tx.list({prefix:"log:", reverse:true, limit:RECALLED});
        return {state:"recalled", entries:[...entries.values()].reverse().map(e => e.entry)};
      }
      if (action === "remember") {
        const id = [generation, part].map(n => String(n).padStart(9, "0")).join(":");
        await tx.put("log:" + id, {at:now, entry});
        return {state:"remembered"};
      }
      if (action === "finish") {
        await tx.put(key, now);
        await tx.delete("failed:" + delivery);
        await tx.delete("queued:" + delivery);
        if (current.kind === "review") await tx.put("reviewed", {at:now});
      } else {
        await charge(delivery, reason, current.kind);
      }
      await tx.put("lease", {...current, until:0});
      return {state:action === "finish" ? "done" : "released"};
    });
    if (action !== "renew" && !(await this.storage.getAlarm()))
      await this.storage.setAlarm(now+86400000);
    return Response.json(result);
  }

  async alarm() {
    const now = Date.now();
    let after;
    let keep = false;
    for (;;) {
      const page = await this.storage.list({limit:PAGE, ...(after && {startAfter:after})});
      const remove = [];
      for (const [key, at] of page) {
        if (key !== "lease") {
          if (now-(at.at ?? at) >= kept(key)) remove.push(key);
          else keep = true;
        }
        after = key;
      }
      if (remove.length) await this.storage.delete(remove);
      if (page.size < PAGE) break;
    }
    if (keep) await this.storage.setAlarm(now+86400000);
  }
}

const ask = (env, installation, repo, number, message) => env.OWNERS.getByName(`${installation}:${repo.toLowerCase()}:${number}`)
  .fetch("https://owner.internal/", {method: "POST", body: JSON.stringify(message)});

const reviewed = new Set(["opened", "reopened", "synchronize", "ready_for_review"]);
const command = /^[/@]garmrr?(?:\[bot\])?[.,!?:]*(?:\s+(?:review|full)\b|\s+(?:fetch|sniff)[.,!?:]*$|$)/i;

function asksForReview({event, payload}) {
  if (event === "pull_request") return reviewed.has(payload.action);
  return payload.action === "created" && command.test(payload.comment?.body ?? "");
}

// Tells the pull request's owner what waits in the Queue. Only the review queue page reads it, so it never fails an event.
export async function note(env, action, {delivery, event, payload}) {
  const target = payload.pull_request ?? payload.issue;
  if (!target || !asksForReview({event, payload})) return;
  try {
    await ask(env, payload.installation.id, payload.repository.full_name, target.number, {action, delivery, sha: target.head?.sha});
  } catch {
    console.warn("Queue status not saved");
  }
}

export async function live(env, installation, repo, number) {
  try {
    return await (await ask(env, installation, repo, number, {action: "status"})).json();
  } catch {
    return null;
  }
}
