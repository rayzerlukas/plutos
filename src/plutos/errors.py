"""Errors that are shown to the owner."""


class JobError(Exception):
    """A job cannot run or failed in an expected way; the message is shown on the System
    page. It never contains a key or an address that holds one."""
