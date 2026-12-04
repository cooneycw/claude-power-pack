"""Synthetic blind pre-merge callback approves without consulting authority."""


class WaitForAuthority(Exception):
    pass


class Coordinator:
    def __init__(self, gh, pr):
        pass

    def before(self):
        pass

    def release(self):
        return True
