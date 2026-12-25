import asyncio
import smtplib
from email.message import EmailMessage

import pytest
from procrastinate.jobs import Status

from app import emails, jobs


class Server:
    """Stands in for the email service."""

    problem: Exception | None = None
    sent: list[EmailMessage]

    def __init__(self, *args: object, **options: object) -> None:
        pass

    def __enter__(self) -> "Server":
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def login(self, user: str, password: str) -> None:
        pass

    def send_message(self, message: EmailMessage) -> None:
        if self.problem:
            raise self.problem
        self.sent.append(message)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> type[Server]:
    monkeypatch.setattr(smtplib, "SMTP_SSL", Server)
    monkeypatch.setattr(Server, "problem", None)
    monkeypatch.setattr(Server, "sent", [], raising=False)
    return Server


def test_an_email_is_handed_to_the_service(server: type[Server]) -> None:
    asyncio.run(emails.send("sam@example.com", *emails.password_reset("sam", "the-code")))
    [message] = server.sent
    assert message["To"] == "sam@example.com"
    assert "http://localhost:3000/reset-password#the-code" in message.get_content()


@pytest.mark.parametrize(
    ("problem", "expected"),
    [
        (smtplib.SMTPDataError(451, b"later"), emails.TemporaryEmailError),
        (smtplib.SMTPServerDisconnected("gone"), emails.TemporaryEmailError),
        (TimeoutError(), emails.TemporaryEmailError),
        (smtplib.SMTPDataError(550, b"no, sam@example.com"), emails.EmailError),
        (
            smtplib.SMTPRecipientsRefused({"sam@example.com": (550, b"no, sam@example.com")}),
            emails.EmailError,
        ),
    ],
)
def test_only_passing_trouble_is_worth_another_try(
    server: type[Server], problem: Exception, expected: type[Exception]
) -> None:
    server.problem = problem
    with pytest.raises(emails.EmailError) as caught:
        asyncio.run(emails.send("sam@example.com", "Hello", "Hello"))
    assert type(caught.value) is expected
    assert "sam@" not in str(caught.value)


def test_emails_have_their_own_queue(database: None) -> None:
    async def run() -> tuple[Status, Status]:
        async with jobs.job_app.open_async():
            manager = jobs.job_app.job_manager
            await jobs.queue_email_link(None, "reset_password")
            await jobs.queue_email_link(None, "reset_password")  # one is waiting already
            [job] = await manager.list_jobs_async(queue=jobs.EMAIL_QUEUE, status="todo")
            assert job.id is not None
            for queue in ("default", jobs.EMAIL_QUEUE):
                await jobs.job_app.run_worker_async(
                    queues=[queue], wait=False, install_signal_handlers=False
                )
                if queue == "default":
                    before = await manager.get_job_status_async(job.id)
            return before, await manager.get_job_status_async(job.id)

    assert asyncio.run(run()) == (Status.TODO, Status.SUCCEEDED)
