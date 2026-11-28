"""Browser bootstrap contracts: identity and Today travel in the same response."""

from pydantic import BaseModel, ConfigDict

from traen.schemas.dashboard import TodayPayload


class BrowserIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str


class TodayBootstrap(TodayPayload):
    identity: BrowserIdentity


class TodayFailure(BaseModel):
    """An analytics failure does not erase the authenticated browser identity."""

    model_config = ConfigDict(extra="forbid")

    identity: BrowserIdentity
    error: str
