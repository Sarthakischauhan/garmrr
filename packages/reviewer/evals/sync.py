"""Turn 👎 on garmrr's comments into labels: ask about each one, save it here and copy all labels to Langfuse.

python -m evals.sync Sarthakischauhan/garmrr Sarthakischauhan/symphony
"""
import argparse
import json
import os
from functools import cache
from pathlib import Path

import httpx
from dotenv import load_dotenv

from evals import ROOT
from garmrr.server.adapters.github.auth import app_token, client, installation_client, pages
from garmrr.server.adapters.github.pull_request import PullRequest, mine
from garmrr.server.models.commands import review_markers
from garmrr.server.models.presentation import plain

DATASET = "garmrr-labels"
EDITS = """query($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) {
  pullRequest(number: $number) { userContentEdits(first: 100) { nodes { editedAt diff } } } } }"""


def langfuse():
    return httpx.Client(
        base_url=os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com"), timeout=60,
        auth=(os.environ["LANGFUSE_PUBLIC_KEY"], os.environ["LANGFUSE_SECRET_KEY"]))


def observations(traces, **query):
    params = dict(query, fields="core,basic,io,metadata", limit=100)
    found = []
    while True:
        page = traces.get("/api/public/v2/observations", params=params).raise_for_status().json()
        found += page["data"]
        if not (cursor := (page.get("meta") or {}).get("cursor")):
            return sorted(found, key=lambda o: o["startTime"])
        params["cursor"] = cursor


def reviews(traces, repo, number):
    found = []
    for o in observations(traces, name="garmrr.pull_request", sessionId=f"{repo}#{number}"):
        given, output = (json.loads(o[k] or "{}") for k in ("input", "output"))
        if given.get("sha") and output.get("status") == "published":
            found.append(dict(trace=o["traceId"], head=given["sha"], ended=o["endTime"], verdict=output.get("verdict"),
                              findings=output.get("published")))
    return found


def described(traces, review):
    if not review:
        return {}
    session = next(iter(observations(traces, name="garmrr.session", traceId=review["trace"])), {})
    used = session.get("metadata") or {}
    return dict(model=used.get("attributes.model"), reasoning_effort=used.get("attributes.effort"),
                verdict=review["verdict"], findings=review["findings"], date=review["ended"][:10], trace=review["trace"])


def yes(question):
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def ask(question, read=str):
    while True:
        try:
            if answer := input(f"{question}: ").strip():
                return read(answer)
        except ValueError as error:
            print(error)


def span(text, last):
    first, _, end = text.partition("-")
    lines = list(range(int(first), int(end or first) + 1))
    if not lines or lines[0] < 1 or lines[-1] > last:
        raise ValueError(f"Use lines from 1 to {last}, such as 62 or 62-68")
    return lines


def false_alarm(comment):
    print(f"{comment['path']}:{comment['original_line']}\n\n{plain(comment['body'])}\n\n{comment['html_url']}")
    if not yes("Is this finding wrong?"):
        return None
    last = comment["original_line"]
    lines = list(range(comment.get("original_start_line") or last, last + 1))
    wrong = dict(id=str(comment["id"]), path=comment["path"], lines=lines, side=comment.get("side") or "RIGHT",
                 description=plain(comment["body"]))
    return dict(defects=[], false_alarms=[wrong], confirmed={"reason": ask("Why is it wrong")})


def miss(api, repo, comment, review):
    print(f"Reviewed {review['head'][:7]} with {review['findings']} findings\n\n{comment['html_url']}")
    if not yes("Did garmrr miss a bug in this commit?"):
        return None

    def text(path):
        response = api.get(f"/repos/{repo}/contents/{path}", params={"ref": review["head"]},
                           headers={"Accept": "application/vnd.github.raw+json"})
        if response.status_code == 404:
            raise ValueError(f"{path} is not in {review['head'][:7]}")
        return path, len(response.raise_for_status().text.splitlines())

    path, last = ask("File", text)
    lines = ask("Lines, such as 62 or 62-68", lambda answer: span(answer, last))
    defect = dict(id="missed", path=path, lines=lines, root_cause=ask("What is wrong"))
    return dict(defects=[defect], confirmed={"proof": ask("Proof, such as a fix commit or a test")})


def body_at(pull, pr, time):
    owner, name = pull.repo.split("/")
    found = pull.graphql(EDITS, dict(owner=owner, name=name, number=pull.number))
    edits = found["repository"]["pullRequest"]["userContentEdits"]["nodes"]
    return next((e["diff"] for e in edits if e["editedAt"] <= time), pr["body"]) or ""


def disliked(api, repo, kind, writes):
    for comment in mine(pages(api, f"/repos/{repo}/{kind}/comments")):
        if comment["reactions"]["-1"] and (kind == "pulls" or review_markers([comment["body"]])):
            down = [r for r in pages(api, comment["url"] + "/reactions") if r["content"] == "-1" and writes(r["user"]["login"])]
            if down:
                yield int(comment["pull_request_url" if kind == "pulls" else "issue_url"].rsplit("/", 1)[1]), comment, down


def collect(api, traces, repo, labels):
    if api.get(f"/repos/{repo}").raise_for_status().json()["private"]:
        raise SystemExit(f"{repo} is private, and labels are committed to a public repository")
    known = {label["id"] for label in labels}
    missed = {(label["repo"], label["head"]) for label in labels if label["defects"]}
    writes = cache(PullRequest(api, repo, 0).can_write)

    def label(number, key, comment, reaction, head, time, review, answer):
        pull = PullRequest(api, repo, number)
        pr = pull.fetch()
        return dict(
            id=name(number, key), title=pr["title"], body=body_at(pull, pr, time), tags=[], split="dev", repo=repo, pull=number,
            base=pull.compare(pr["base"]["sha"], head)["merge_base_commit"]["sha"], head=head, **answer,
            review=described(traces, review), found_by=dict(name=reaction["user"]["login"], url=comment["html_url"]))

    def name(number, key):
        return f"{repo.split('/')[1]}-{number}-{key}"

    for number, comment, down in disliked(api, repo, "pulls", writes):
        if name(number, comment["id"]) in known:
            continue
        print(f"\n{'-' * 80}\n{repo}#{number}")
        if not comment.get("original_line"):
            print(f"{comment['html_url']} is about a whole file, so there is no line to label")
        elif answer := false_alarm(comment):
            head = comment["original_commit_id"]
            review = next((r for r in reversed(reviews(traces, repo, number)) if r["head"] == head), None)
            yield label(number, comment["id"], comment, down[-1], head, comment["created_at"], review, answer)

    for number, comment, down in disliked(api, repo, "issues", writes):
        seen, asked = reviews(traces, repo, number), set()
        for reaction in down:
            review = next((r for r in reversed(seen) if r["ended"] < reaction["created_at"]), None)
            if not review:
                print(f"\n{comment['html_url']} has a 👎, but Langfuse no longer shows the review it is about")
                continue
            head = review["head"]
            if head in asked or (repo, head) in missed:
                continue
            asked.add(head)
            print(f"\n{'-' * 80}\n{repo}#{number}")
            if answer := miss(api, repo, comment, review):
                yield label(number, f"{comment['id']}-{head[:7]}", comment, reaction, head, review["ended"], review, answer)


def upload(traces, labels):
    traces.post("/api/public/v2/datasets", json=dict(
        name=DATASET, description="Copied from evals/labels.jsonl in garmrr. Edit them there.")).raise_for_status()
    for label in labels:
        traces.post("/api/public/dataset-items", json=dict(
            id=label["id"], datasetName=DATASET, sourceTraceId=label["review"].get("trace"),
            input={k: label[k] for k in ("repo", "pull", "base", "head", "title", "body")},
            expectedOutput={k: label.get(k, []) for k in ("defects", "false_alarms")},
            metadata={k: label[k] for k in ("review", "found_by", "confirmed", "tags", "split")},
        )).raise_for_status()


def main(argv=None):
    p = argparse.ArgumentParser(description="Turn 👎 on garmrr's comments into labels.")
    p.add_argument("repos", nargs="+", metavar="owner/name")
    p.add_argument("--labels", type=Path, default=ROOT / "evals" / "labels.jsonl")
    args = p.parse_args(argv)
    checkout = ROOT.parents[1]
    load_dotenv(checkout / ".env", interpolate=False)
    if (checkout / "app.pem").is_file():
        os.environ.setdefault("APP_PRIVATE_KEY_PATH", str(checkout / "app.pem"))
    labels = [json.loads(line) for line in args.labels.read_text().splitlines()]
    before = len(labels)
    with langfuse() as traces:
        for repo in args.repos:
            with client(app_token()) as app:
                installation = app.get(f"/repos/{repo}/installation").raise_for_status().json()["id"]
            with installation_client(installation) as api, args.labels.open("a") as file:
                for label in collect(api, traces, repo, labels):
                    file.write(json.dumps(label, ensure_ascii=False) + "\n")
                    file.flush()
                    labels.append(label)
        upload(traces, labels)
    print(f"\n{len(labels) - before} new, {len(labels)} labels in {args.labels} and the Langfuse dataset {DATASET}")


if __name__ == "__main__":
    main()
