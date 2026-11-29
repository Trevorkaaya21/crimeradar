"""Never log where someone is.

Point queries use POST bodies, which the access log never prints. For the GET endpoints that take a
location, this filter removes lat/lng-style query values from uvicorn's access log. A reverse proxy
in front of the API must do the same.
"""

from __future__ import annotations

import logging
import re

_COORD_PARAM = re.compile(r"(?i)\b((?:lat|lng|lon|latitude|longitude|from|to|near|origin|destination)\w*=)[^&\s\"]*")


def redact(text: str) -> str:
    return _COORD_PARAM.sub(r"\1[redacted]", text)


class RedactLocation(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.msg, str):
            record.msg = redact(record.msg)
        return True


def install() -> None:
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactLocation) for f in logger.filters):
        logger.addFilter(RedactLocation())
