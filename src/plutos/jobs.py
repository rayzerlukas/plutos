"""The jobs the worker can run, by name. A run's `job` column holds the name.

Step 0 has two: the Claude connection test (started from the System page) and the
daily database backup (started by the scheduler).
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos import backup
from plutos.claude.client import ClaudeClient
from plutos.config import Settings
from plutos.runs import RunHandle
from plutos.secrets import SecretStore

CLAUDE_CONNECTION_TEST = "claude_connection_test"
BACKUP = "backup"

CONNECTION_TEST_MODEL = "claude-haiku-5-5"  # the cheapest model; the test only needs an answer


@dataclass(frozen=True)
class JobInfo:
    label: str
    """Name shown on the System page."""
    source: str | None
    """Id of the source the job talks to (`plutos.sources`), if any."""


JOB_INFO: dict[str, JobInfo] = {
    CLAUDE_CONNECTION_TEST: JobInfo("Claude connection test", "claude"),
    BACKUP: JobInfo("Database backup", None),
}


class JobError(Exception):
    """A job cannot run or failed in an expected way; the message is shown on the System page."""


@dataclass
class JobContext:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    secrets: SecretStore
    claude: Callable[[str], ClaudeClient]
    """Builds the Claude client for an API key; tests pass a fake."""


Job = Callable[[JobContext, RunHandle], Awaitable[None]]


async def claude_connection_test(ctx: JobContext, run: RunHandle) -> None:
    """One minimal request with plutos' own key: proves key, network and accounting."""
    api_key = ctx.secrets.get("anthropic_api_key")
    if not api_key:
        raise JobError("No Claude API key is set.")
    client = ctx.claude(api_key)
    try:
        message = await client.create(
            run,
            model=CONNECTION_TEST_MODEL,
            max_tokens=256,
            messages=[{"role": "user", "content": "Reply with the single word: ok"}],
        )
    finally:
        await client.close()
    tokens_in = run.usage.get("input_tokens", 0)
    tokens_out = run.usage.get("output_tokens", 0)
    run.result = f"Answered ({message.stop_reason}) · {tokens_in} tokens in, {tokens_out} out"


async def backup_job(ctx: JobContext, run: RunHandle) -> None:
    result = await backup.run(ctx.settings.database_url, backup.backup_dir(ctx.settings.data_dir))
    run.result = f"{result.file.name} · {backup.fmt_size(result.size)}"
    if result.deleted:
        run.result += f" · {result.deleted} old removed"


JOBS: dict[str, Job] = {
    CLAUDE_CONNECTION_TEST: claude_connection_test,
    BACKUP: backup_job,
}
