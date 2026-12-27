// Every open pull request in its section, narrowed by what someone searches for.
import {useState} from "../vendor/preact.mjs";
import {useLive} from "./api.mjs";
import {path} from "./route.mjs";

export function narrow(sections, search, repo) {
  const wanted = search.trim().toLowerCase();
  const fits = pr => (!repo || pr.repo === repo) && `${pr.title} ${pr.repo} #${pr.number} ${pr.author.login} ${pr.branch}`.toLowerCase().includes(wanted);
  return sections.map(section => ({...section, pulls: section.pulls.filter(fits)}));
}

export function useQueue() {
  const {data, error, refresh} = useLive("/api/queue");
  const [search, setSearch] = useState("");
  const [repo, setRepo] = useState("");
  const sections = narrow(data?.sections ?? [], search, repo);
  const order = sections.filter(s => s.id !== "merged").flatMap(s => s.pulls).map(pr => path(pr));
  const waiting = data?.sections.find(s => s.id === "review").pulls.length ?? 0;
  return {data, error, refresh, search, setSearch, repo, setRepo, sections, order, waiting};
}
