class ProviderError(Exception):
    """A data provider failed in a way the caller cannot fix by itself.

    Raised by adapters (after their own retries) and caught by the services.
    """


class NotificationError(Exception):
    """A notification could not be delivered (the alert stays pending and is retried)."""


class LlmError(Exception):
    """The language model call failed (network, quota, blocked or empty answer)."""
