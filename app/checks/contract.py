"""Status page: a project that describes itself. Reads its contract, so its checks and numbers appear by themselves."""
from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit

from app import contract
from app.checks import net
from app.checks.base import CheckType, Context, Result, Setting, address
from app.contract import Invalid, Problem

TIMEOUT = 5
OLD = 600  # seconds after which a reply counts as frozen


def page_of(url: str) -> str:
    """The address of the status page: what was typed, or the usual place on that server."""
    parts = urlsplit(url)
    return url if parts.path not in ("", "/") or parts.query else urlunsplit((parts.scheme, parts.netloc, contract.PATH, "", ""))


def judge(raw: bytes, now: int, expect_id: str = "") -> tuple[Result, list[Problem]]:
    """What a reply means, and everything the tester can say about it."""
    try:
        report = contract.read(raw)
    except Invalid as exc:
        first = exc.problems[0]
        return Result("unknown", "contract.invalid", {"problem": f"contract.bad.{first.key}", "args": first.as_args()}, str(exc)[:500]), exc.problems
    if expect_id and report.id != expect_id:
        return Result("unknown", "contract.other_id", {"old": expect_id, "new": report.id}), list(report.warnings)
    if report.generated_at and now - report.generated_at > OLD:
        return Result("unknown", "contract.frozen", {"at": report.generated_at}), list(report.warnings)
    if report.summary:
        key, args = "contract.said", {"text": report.summary, "try": ""}
    else:
        key, args = {"ok": "contract.fine", "unknown": "contract.unsure"}.get(report.status, "contract.trouble"), {}
    return Result(report.status, key, args, report=report), list(report.warnings)


async def look(url: str, token: str, now: int, expect_id: str = "", any_certificate: bool = False) -> tuple[Result, list[Problem]]:
    headers = {"Accept": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    try:
        reply = await net.fetch(page_of(url), TIMEOUT, contract.MOST_BYTES + 1, headers, any_certificate)
    except net.TROUBLE as exc:
        return net.failed(exc, address(url)[0], TIMEOUT), []
    detail, numbers = f"HTTP {reply.code} in {reply.took} ms", {"response": (reply.took, "ms")}
    if reply.code != 200:
        if reply.code in (401, 403):
            found = Result("unknown", "contract.token" if token else "contract.no_token", {}, detail, numbers)
        elif reply.code == 404:
            found = Result("unknown", "contract.not_found", {}, detail, numbers)
        elif 300 <= reply.code < 400:
            found = Result("unknown", "contract.moved", {}, detail, numbers)
        else:
            found = Result("down", "web.busy" if reply.code in (502, 503, 504) else "web.code", {"code": reply.code}, detail, numbers)
        return found, []
    result, problems = judge(reply.body, now, expect_id)
    return Result(result.status, result.message, result.args, "; ".join(filter(None, (detail, result.detail))), numbers, report=result.report), problems


class Contract(CheckType):
    name = "contract"
    settings = (
        Setting("url", "url", required=True),
        Setting("expect_id", advanced=True),
        Setting("any_certificate", "yes", False, advanced=True),
    )
    takes_token = True
    reports = True
    limit = 10

    def target(self, config: dict) -> tuple[str, int]:
        return address(config["url"])

    async def run(self, config: dict, context: Context) -> Result:
        if context.token_lost:
            return Result("unknown", "contract.token_lost")
        return (await look(config["url"], context.token, context.now, config["expect_id"], config["any_certificate"]))[0]


CHECK = Contract()
