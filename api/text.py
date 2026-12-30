"""Text typed in by people or sent in: never blank, and always possible to save."""

from typing import Annotated

from pydantic import AfterValidator


def storable(value):
    if not value.strip():
        raise ValueError("must not be blank")
    if "\x00" in value:
        raise ValueError("must not contain a null character")
    try:
        value.encode()
    except UnicodeEncodeError:
        raise ValueError("contains a broken character") from None
    return value


Text = Annotated[str, AfterValidator(storable)]
