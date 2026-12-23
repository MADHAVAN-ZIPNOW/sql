"""SSRF protection for user-supplied database hosts."""
import asyncio
import ipaddress
import socket

from app.core.config import get_settings
from app.core.errors import AppError


class BlockedHost(AppError):
    status_code, code = 400, "HOST_NOT_ALLOWED"


def _is_blocked(ip: ipaddress._BaseAddress) -> bool:
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved
            or ip.is_unspecified or (ip.version == 6 and ip.ipv4_mapped is not None and _is_blocked(ip.ipv4_mapped)))


async def assert_host_allowed(host: str, port: int) -> None:
    """Resolve the host and refuse internal addresses (incl. cloud metadata 169.254.169.254) in production."""
    if get_settings().allow_private_db_hosts:
        return
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise BlockedHost("Host could not be resolved") from e
    for info in infos:
        if _is_blocked(ipaddress.ip_address(info[4][0].split("%")[0])):
            raise BlockedHost("Connections to private or internal addresses are not allowed")
