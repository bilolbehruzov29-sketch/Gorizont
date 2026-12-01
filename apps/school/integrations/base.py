"""Pluggable contract for an OFFICIAL school-journal integration.

As of 2026-12 eDonish (www.edonish.tj; Dushanbe city education department, SUE "Shahri hushmand", developed by VATAN ICT)
publishes no public API, SDK or developer programme; the site is a login-only SPA. Request access via support@edonish.tj.
EDUVERSE therefore ships NO eDonish endpoints. When official access is granted, implement this
interface in a separate module and point settings.EDONISH_OFFICIAL_CLIENT at it, e.g.
    EDONISH_OFFICIAL_CLIENT=myschool.edonish_client.OfficialEdonishClient
Every method receives already-decrypted tokens and must use only the officially documented API.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, time

from django.conf import settings
from django.utils.module_loading import import_string


class OfficialAPIUnavailable(Exception):
    """No official integration is configured."""


class AuthorizationExpired(Exception):
    """The provider rejected the stored token; the student must reconnect."""


@dataclass
class TokenSet:
    access_token: str
    refresh_token: str = ""
    expires_at: datetime | None = None


@dataclass
class StudentInfo:
    external_id: str
    school_name: str
    class_name: str
    school_external_id: str = ""


@dataclass
class RemoteGrade:
    external_id: str
    subject: str
    value: float
    date: date
    scale_max: int = 5
    kind: str = "lesson"
    teacher: str = ""
    comment: str = ""


@dataclass
class RemoteHomework:
    external_id: str
    subject: str
    title: str
    due_date: date
    issue_date: date | None = None
    description: str = ""
    teacher: str = ""


@dataclass
class RemoteLesson:
    weekday: int
    lesson_number: int
    start_time: time
    end_time: time
    subject: str
    teacher: str = ""
    room: str = ""


@dataclass
class RemoteAttendance:
    external_id: str
    date: date
    status: str
    subject: str = ""
    lesson_number: int | None = None
    minutes_late: int = 0


@dataclass
class SyncPayload:
    student: StudentInfo
    grades: list[RemoteGrade] = field(default_factory=list)
    homework: list[RemoteHomework] = field(default_factory=list)
    timetable: list[RemoteLesson] = field(default_factory=list)
    attendance: list[RemoteAttendance] = field(default_factory=list)
    subjects: list[str] = field(default_factory=list)


class OfficialSchoolClient:
    """Interface an official integration must implement."""

    def authorization_url(self, state: str, redirect_uri: str) -> str:
        raise NotImplementedError

    def exchange_code(self, code: str, redirect_uri: str) -> TokenSet:
        raise NotImplementedError

    def refresh(self, refresh_token: str) -> TokenSet:
        raise NotImplementedError

    def fetch(self, tokens: TokenSet) -> SyncPayload:
        """Return everything the student authorised; raise AuthorizationExpired on 401."""
        raise NotImplementedError

    def revoke(self, tokens: TokenSet) -> None:
        pass


def get_official_client():
    path = getattr(settings, "EDONISH_OFFICIAL_CLIENT", "")
    if not path:
        raise OfficialAPIUnavailable("No official eDonish client is configured")
    return import_string(path)()


def official_available():
    try:
        get_official_client()
        return True
    except OfficialAPIUnavailable:
        return False
    except ImportError:
        return False
