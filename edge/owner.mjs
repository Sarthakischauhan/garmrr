// One SQLite-backed object per installation/repository/PR. Store receipts
// separately so later deliveries cannot overwrite an earlier completion.
// It also answers what garmrr is doing here right now, for the review queue.
const DAY = 86400000;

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
    const {action, delivery, owner, generation, reason, kind, sha} = await request.json();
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
      const page = await this.storage.list({limit:128, ...(after && {startAfter:after})});
      const remove = [];
      for (const [key, at] of page) {
        if (key !== "lease") {
          if (now-(at.at ?? at) >= 7*86400000) remove.push(key);
          else keep = true;
        }
        after = key;
      }
      if (remove.length) await this.storage.delete(remove);
      if (page.size < 128) break;
    }
    if (keep) await this.storage.setAlarm(now+86400000);
  }
}
