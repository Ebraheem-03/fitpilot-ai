"""Refusals of gym operations that the caller may learn about (FR-11, M5 S2).

`access.ScopeNotFound` (404) is for "you can't see this". `GymConflict` (409) is for a request the
caller is entitled to make but that breaks a rule, such as joining a second gym or assigning a
trainer to a member who hasn't agreed to sharing. Its `code` is fixed; the message never contains
names or other member data.
"""


class GymConflict(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
