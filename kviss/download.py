"""Downloading a picture or an audio file from the internet, for the MCP tool add_media_from_url.

Kviss's server fetches a URL that Claude chose, so the download must not become a way into the server's own
network (server-side request forgery):

- Only https:// on port 443, with no user name or password in the URL.
- The host name is resolved here, and every address it has must be public: not loopback, private, link-local
  (such as the cloud metadata address 169.254.169.254), shared (CGNAT), multicast or reserved.
- The connection goes to the address that was checked, with TLS verified for the host name, so DNS can't give
  another address the second time it is asked (DNS rebinding).
- Redirects are followed here, at most MAX_REDIRECTS, and each new URL is checked the same way.
- Each read has a timeout and the whole download a deadline. How much is read, and what the file is, is decided
  by audio.save_upload, as for an upload: the size limits, then the contents (audio.sniff, images.prepare).

Proxy settings in the environment are not used: the connection is made directly.
"""

import http.client
import ipaddress
import socket
import ssl
import time
from pathlib import PurePosixPath
from urllib.parse import unquote, urljoin, urlsplit

MAX_REDIRECTS = 3
TIMEOUT = 15  # seconds for connecting and for each read
DEADLINE = 120  # seconds for the whole download
REDIRECTS = {301, 302, 303, 307, 308}


class DownloadError(Exception):
    """The URL can't or may not be fetched. str() says why, for the model to correct."""


def check_url(url):
    if not isinstance(url, str) or len(url) > 2000:
        raise DownloadError("give the file's URL as text")
    parts = urlsplit(url.strip())
    if parts.scheme != "https":
        raise DownloadError("only https:// URLs can be fetched")
    if parts.username is not None or parts.password is not None:
        raise DownloadError("the URL can't contain a user name or password")
    try:
        port = parts.port
    except ValueError:
        port = -1
    if port not in (None, 443):
        raise DownloadError("only the standard https port (443) can be used")
    if not parts.hostname:
        raise DownloadError("the URL has no host name")
    return parts


def public_addresses(host):
    """The host's addresses, if every one of them is public. Raises DownloadError otherwise."""
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as e:
        raise DownloadError(f"can't find the host {host!r}") from e
    addresses = []
    for *_, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast:
            raise DownloadError(f"{host} is not on the public internet")
        addresses.append(str(ip))
    if not addresses:
        raise DownloadError(f"can't find the host {host!r}")
    return addresses


class _PinnedConnection(http.client.HTTPSConnection):
    """HTTPS to a given address, with the certificate checked for the host name (and the Host header set to it)."""

    def __init__(self, host, ip, timeout):
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def connect(host, ip, timeout):
    return _PinnedConnection(host, ip, timeout)


class Download:
    """An open download: read() it like a file (as audio.save_upload does), then close() it. `.filename` is the
    last part of the URL's path, the name the file is stored under unless another is given."""

    def __init__(self, response, connection, url, deadline):
        self._response, self._connection, self._deadline = response, connection, deadline
        self.url = url
        self.filename = unquote(PurePosixPath(urlsplit(url).path).name)

    def read(self, size=-1):
        if time.monotonic() > self._deadline:
            raise DownloadError(f"the download took more than {DEADLINE} seconds")
        try:
            return self._response.read(size)
        except (OSError, http.client.HTTPException) as e:
            raise DownloadError(f"the download from {self.url} broke off: {e}") from e

    def close(self):
        self._response.close()
        self._connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def open_url(url, user_agent, resolve=public_addresses, connect=connect):
    """Start downloading url, following redirects. resolve and connect are for the tests."""
    deadline = time.monotonic() + DEADLINE
    for _ in range(MAX_REDIRECTS + 1):
        parts = check_url(url)
        ip = resolve(parts.hostname)[0]
        connection = connect(parts.hostname, ip, TIMEOUT)
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        try:
            connection.request("GET", target, headers={
                "User-Agent": user_agent, "Accept": "image/*, audio/*;q=0.9, */*;q=0.5"})
            response = connection.getresponse()
        except (OSError, http.client.HTTPException) as e:
            connection.close()
            raise DownloadError(f"can't fetch {url}: {e}") from e
        if response.status in REDIRECTS:
            location = response.getheader("Location")
            connection.close()
            if not location:
                raise DownloadError(f"{url} redirects without saying where to")
            url = urljoin(url, location)
            continue
        if response.status != 200:
            connection.close()
            raise DownloadError(f"{url} answered {response.status} {response.reason}")
        return Download(response, connection, url, deadline)
    raise DownloadError(f"more than {MAX_REDIRECTS} redirects")
