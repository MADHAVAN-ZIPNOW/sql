from app.gateways.external_db.drivers import classify


def test_ssl_required_but_server_has_ssl_off_is_an_ssl_error_not_unreachable():
    exc = ConnectionError('PostgreSQL server at "127.0.0.1:5434" rejected SSL upgrade')
    assert classify(exc) == "SSL_ERROR"


def test_plain_connection_failures_stay_host_unreachable():
    assert classify(ConnectionRefusedError("refused")) == "HOST_UNREACHABLE"
    assert classify(OSError("no route")) == "HOST_UNREACHABLE"
