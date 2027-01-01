"""A refusal's REST answer: the one place a refusal's code is given an HTTP status.

A route answers a refusal the core raised (``traen.refusal.Refused``) from the calls it maps it from
(``except ManualLogError as exc: raise RefusalAnswer(exc) from exc``); a refusal raised anywhere
else stays the server error it was. :class:`RefusalAnswer` takes the status :data:`STATUS` gives
the refusal's code, or :data:`DEFAULT_STATUS`, and its body is ``{"detail": <the message>,
"code": <the code>}`` (:func:`refusal_answer_response`, installed by ``server.build_app``). A
request that does not validate is a 422 (:func:`invalid_request_response`) whose body carries a
code too: the refusal's when one of its errors is a ``Refused`` (a ``StorableBody``'s
``UNSTORABLE``), else :data:`INVALID_REQUEST`. The dashboard tells refusals apart by the code,
never by the words (``web/src/lib/api.js``).
"""

from __future__ import annotations

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse

from traen.refusal import Refused

#: A refusal as things stand (the request was read, and what it asks cannot be done now).
DEFAULT_STATUS = 409
#: The codes answered with another status: what the request names does not exist (404), it asks for
#: something no state of the data allows (422, 400), or the athlete's Garmin pull is running (423).
STATUS: dict[str, int] = {
    "NO_PLAN_SESSION": 404,
    "NO_SWIM_SESSION": 404,
    "SESSION_REPORT_ERROR": 404,
    "NO_SUCH_KIND": 404,
    "NO_SUCH_SESSION": 404,
    "NO_SUCH_SHOE": 404,
    "NO_SUCH_ACTIVITY": 404,
    "NO_SUCH_EXERCISE": 404,
    "NO_SUCH_MAX": 404,
    "NO_SUCH_GOAL": 404,
    "GOAL_DAY_PAST": 422,
    "GOAL_INVALID": 422,
    "NO_SUCH_ENTRY": 404,
    "ENTRY_INVALID": 422,
    "SCHEDULE_DAY_PAST": 422,
    "VALUE_INVALID": 422,
    "MAX_DAY": 422,
    "TEST_KIND": 422,
    "TEST_NOT_PINNED": 422,
    "NOT_A_RUN": 422,
    "UNREADABLE_ANSWER_ERROR": 400,
    "PULL_RUNNING": 423,
}
#: The code of a 422 none of whose errors is a refusal of traen's (a missing or mistyped field).
INVALID_REQUEST = "INVALID_REQUEST"


class RefusalAnswer(HTTPException):
    """A route's answer to ``refusal``: its code's status, its message as ``detail``, its code."""

    def __init__(self, refusal: Refused) -> None:
        super().__init__(status_code=STATUS.get(refusal.code, DEFAULT_STATUS), detail=str(refusal))
        self.code = refusal.code


async def refusal_answer_response(request: Request, exc: RefusalAnswer) -> JSONResponse:
    """A :class:`RefusalAnswer` as its status and ``{"detail", "code"}``."""
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail, "code": exc.code})


async def invalid_request_response(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's 422 for a request that does not validate, with its code, and without each error's
    ``input``: that echoes what the client sent, which it has, and a lone surrogate there
    (``traen.schemas.storable`` refuses one) cannot be encoded as UTF-8, so the refusal itself was a
    500. The dashboard reads ``loc`` and the code."""
    errors = exc.errors()
    refusals = [error["ctx"]["error"] for error in errors if isinstance(error.get("ctx", {}).get("error"), Refused)]
    detail = [{key: value for key, value in error.items() if key != "input"} for error in errors]
    return JSONResponse(
        status_code=422,
        content={
            "detail": jsonable_encoder(detail),
            "code": refusals[0].code if refusals else INVALID_REQUEST,
        },
    )
