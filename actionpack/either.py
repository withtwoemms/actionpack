class Either:
    """A value tagged as the failure (Left) or the success (Right) of an Action."""

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return type(self) is type(other) and self.value == other.value

    def __hash__(self):
        return hash((type(self), self.value))

    def __repr__(self):
        return f'{self.__class__.__name__}({self.value!r})'


class Left(Either):
    pass


class Right(Either):
    pass
