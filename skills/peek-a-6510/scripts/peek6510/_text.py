"""Text that prints as it is when it is the last value of a pysess step."""


class Text(str):
    """str subclass whose repr() renders multi-line text cleanly in pysess."""

    __slots__ = ()

    def __repr__(self) -> str:
        return str(self)
