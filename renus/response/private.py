from __future__ import annotations

from typing import Any

from renus.cache import Cache
from renus.response.base import Response
from renus.response.status import Status
from renus.util.random import get_random_string

class PrivateResponse(Response):
    """Response pointing to a privately stored, tokenized URL."""

    media_type = "text/plain"

    def __init__(
        self,
        url: str,
        status_code: Status = Status.HTTP_200_OK,
        headers: Any = None,
        background: Any = None,
    ) -> None:
        """Initialize a private response.

        Parameters
        ----------
        url:
            URL to serve as the response body.
        status_code:
            HTTP status code for the response.
        headers:
            Optional mapping of initial response headers.
        background:
            Optional task to run after the response is sent.
        """
        self._private_token = get_random_string(50) if url is not None else None
        super().__init__(
            content=url, status_code=status_code, headers=headers, background=background
        )

    def render(self, content: Any) -> bytes:
        """Render a tokenized private URL for ``content``."""
        if content is None:
            return b""
        return f"/storage/private/{self._private_token}/{content}".encode(self.charset)

    async def __call__(self, request, scope, receive, send) -> None:
        if self._private_token is not None:
            await Cache().put(self._private_token, "access to private")
        await super().__call__(request, scope, receive, send)

