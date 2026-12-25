"""Text from files and requests, made safe to store."""

import re
from typing import Annotated

from pydantic import AfterValidator

# Postgres can't store the zero character, and halves of a character pair aren't valid text.
# Some PDFs contain them. Neither can be seen, so nothing is lost without them.
UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def storable(text: str) -> str:
    return UNSTORABLE.sub("", text)


# For text that arrives in a request.
StorableText = Annotated[str, AfterValidator(storable)]
