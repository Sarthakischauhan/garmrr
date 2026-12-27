"""Post each finding the moment the agent has backed it up. The verdict still waits for the whole review."""

from garmrr.agent.models.comment import rank
from garmrr.server.adapters import coordinator
from garmrr.server.adapters.github.auth import GitHubError
from garmrr.server.models import presentation
from garmrr.server.services.feedback import findings
from garmrr.server.settings import Settings


def key(finding):
    line = None if finding.get("subject_type") == "file" else finding.get("line")
    return finding["path"], line, presentation.plain(finding["body"])


def unseen(pull, comments):
    posted = {key(c) for c in findings(pull.diff_comments())}
    return [c for c in comments if key(c) not in posted]


class Live:
    def __init__(self, target):
        self.target, self.found = target, []
        self.posted = {}

    async def post(self, finding):
        pull, sha = self.target.pull, self.target.sha
        try:
            await coordinator.guard()
            now = pull.fetch()
            if (now["state"], now["draft"], now["head"]["sha"]) != ("open", False, sha) or not unseen(pull, [finding]):
                return
            self.posted[key(finding)] = pull.finding(sha, presentation.inline(finding, Settings.load().edge))["id"]
            self.found.append(finding)
            if self.target.overview:
                pull.edit_comment(self.target.overview["id"], presentation.started(sha, self.target.shown, rank(self.found)))
        except (GitHubError, RuntimeError) as error:
            print(pull.path, "finding not shown live", type(error).__name__, flush=True)
