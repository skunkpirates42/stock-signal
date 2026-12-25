"""Bar data sources and the bounded Alpaca REST clients they use."""

# Connect and read limits in seconds, as in the broker's client.
REST_TIMEOUT = (3, 10)


def bounded_client(client_class):
    """alpaca-py sends REST requests without a timeout, so a connection that dies after the
    handshake blocks its caller forever. Live, that caller is the thread that checks stops.
    """

    class BoundedClient(client_class):
        def _one_request(self, method, url, opts, retry):
            return super()._one_request(method, url, {**opts, "timeout": REST_TIMEOUT}, retry)

    return BoundedClient
