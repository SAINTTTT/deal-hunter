class ProviderError(Exception):
    """A data provider failed in a way the caller cannot fix by itself.

    Raised by adapters (after their own retries) and caught by the services.
    """
