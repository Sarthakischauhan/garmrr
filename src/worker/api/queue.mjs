// The front page of the review queue: every open pull request that the signed-in person can see, in its section.
import {live} from "../delivery/owner.mjs";
import {botName, readers} from "./findings.mjs";
import {arrange, row} from "./sections.mjs";

const WEEK = 7 * 86400_000;

export async function queue(github, env) {
  const {repositories, left} = await github.repositories();
  const {viewer, nodes, refused} = await github.queue(repositories.map(r => r.id));
  const bot = botName(env), since = new Date(Date.now() - WEEK).toISOString();
  const pulls = await Promise.all(nodes.filter(Boolean).flatMap(repo => {
    const {installation} = repositories.find(r => r.name === repo.nameWithOwner) ?? {};
    return [
      ...repo.open.nodes.filter(Boolean).map(async pr => row({...pr, viewer: viewer.login}, repo.nameWithOwner,
        readers(bot, pr.comments.nodes, pr.isDraft ? null : await live(env, installation, repo.nameWithOwner, pr.number)))),
      ...repo.merged.nodes.filter(pr => pr?.mergedAt > since).map(pr => row({...pr, viewer: viewer.login}, repo.nameWithOwner, readers(bot, [], null)))];
  }));
  const more = nodes.filter(r => r && r.open.totalCount > r.open.nodes.length).map(r => r.nameWithOwner);
  return {viewer: {login: viewer.login, avatar: viewer.avatarUrl}, sections: arrange(pulls), repositories: repositories.map(r => r.name),
    left, more, checksHidden: refused.has("statusCheckRollup"), sample: env.SAMPLE === "true"};
}
