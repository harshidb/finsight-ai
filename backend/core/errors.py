class FinSightError(Exception):
    """Base error whose message is safe to show to a user."""


class NotConfigured(FinSightError):
    pass


class ProviderError(FinSightError):
    pass


class UnknownTicker(FinSightError):
    pass


class LLMUnavailable(FinSightError):
    pass
