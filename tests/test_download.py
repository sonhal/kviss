"""download.py: what a URL Claude gives may reach. DNS and connections are faked; nothing goes on the network."""

import socket
import unittest
from unittest import mock

from kviss import download
from kviss.download import DownloadError, check_url, open_url, public_addresses


def answers(*ips):
    """getaddrinfo's answer for these addresses."""
    return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ips]


class FakeResponse:
    def __init__(self, status, body=b"", headers=None, reason="OK"):
        self.status, self.reason, self._body, self._headers = status, reason, body, headers or {}
        self.closed = False

    def getheader(self, name):
        return self._headers.get(name)

    def read(self, size=-1):
        data, self._body = (self._body, b"") if size < 0 else (self._body[:size], self._body[size:])
        return data

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, response):
        self.response, self.requests, self.closed = response, [], False

    def request(self, method, target, headers):
        self.requests.append((method, target, headers))

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


class Web:
    """Fake DNS and servers: {host: [responses, in order]}."""

    def __init__(self, sites, addresses=None):
        self.sites = {host: list(responses) for host, responses in sites.items()}
        self.addresses = addresses or {}
        self.connections = []  # (host, ip, connection)

    def resolve(self, host):
        return self.addresses.get(host, ["93.184.215.14"])

    def connect(self, host, ip, timeout):
        connection = FakeConnection(self.sites[host].pop(0))
        self.connections.append((host, ip, connection))
        return connection

    def open(self, url):
        return open_url(url, "kviss/test", resolve=self.resolve, connect=self.connect)


class CheckUrlTest(unittest.TestCase):
    def test_refused(self):
        for url in ("http://example.org/a.png", "ftp://example.org/a.png", "file:///etc/passwd",
                    "https://user:pw@example.org/a.png", "https://example.org:8443/a.png",
                    "https://example.org:99999/a.png", "https:///a.png", "//example.org/a.png", 42, "https://x/" + "a" * 2000):
            with self.subTest(url), self.assertRaises(DownloadError):
                check_url(url)

    def test_allowed(self):
        self.assertEqual(check_url("https://example.org:443/a.png?x=1").hostname, "example.org")


class PublicAddressTest(unittest.TestCase):
    def check(self, *ips):
        with mock.patch("socket.getaddrinfo", return_value=answers(*ips)):
            return public_addresses("example.org")

    def test_public(self):
        self.assertEqual(self.check("93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c"),
                         ["93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c"])

    def test_not_public(self):
        for ip in ("127.0.0.1", "10.0.0.5", "172.16.3.4", "192.168.1.10", "169.254.169.254", "100.64.0.1",
                   "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fd00::1", "::ffff:10.0.0.1", "::ffff:127.0.0.1"):
            with self.subTest(ip), self.assertRaises(DownloadError):
                self.check(ip)

    def test_one_private_address_is_enough_to_refuse(self):
        with self.assertRaises(DownloadError):
            self.check("93.184.215.14", "10.0.0.1")

    def test_unknown_host(self):
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror("nope")), self.assertRaises(DownloadError):
            public_addresses("nowhere.invalid")


class OpenUrlTest(unittest.TestCase):
    def test_download(self):
        web = Web({"img.example.org": [FakeResponse(200, b"picture")]})
        with web.open("https://img.example.org/path/Eiffel%20Tower.png?size=large") as d:
            self.assertEqual(d.read(), b"picture")
            self.assertEqual(d.filename, "Eiffel Tower.png")
        host, ip, connection = web.connections[0]
        self.assertEqual((host, ip), ("img.example.org", "93.184.215.14"))  # connected to the checked address
        self.assertEqual(connection.requests[0][1], "/path/Eiffel%20Tower.png?size=large")
        self.assertEqual(connection.requests[0][2]["User-Agent"], "kviss/test")
        self.assertTrue(connection.closed)

    def test_the_resolved_address_is_the_one_connected_to(self):
        web = Web({"example.org": [FakeResponse(200)]})
        with mock.patch("socket.getaddrinfo", return_value=answers("93.184.215.14")):
            open_url("https://example.org/a.png", "kviss", connect=web.connect).close()
        self.assertEqual(web.connections[0][1], "93.184.215.14")

    def test_redirects_are_followed_and_checked(self):
        web = Web({"example.org": [FakeResponse(302, headers={"Location": "https://cdn.example.org/a.png"})],
                   "cdn.example.org": [FakeResponse(200, b"x")]})
        with web.open("https://example.org/a.png") as d:
            self.assertEqual((d.read(), d.url), (b"x", "https://cdn.example.org/a.png"))
        relative = Web({"example.org": [FakeResponse(301, headers={"Location": "/b.png"}), FakeResponse(200)]})
        self.assertEqual(relative.open("https://example.org/a.png").url, "https://example.org/b.png")

    def test_a_redirect_into_the_local_network_is_refused(self):
        web = Web({"example.org": [FakeResponse(302, headers={"Location": "https://internal.example.org/"})]})
        web.resolve = lambda host: public_addresses(host)
        with mock.patch("socket.getaddrinfo", side_effect=[answers("93.184.215.14"), answers("10.0.0.2")]), \
                self.assertRaisesRegex(DownloadError, "not on the public internet"):
            open_url("https://example.org/", "kviss", resolve=web.resolve, connect=web.connect)
        def dns(host, *args, **kwargs):  # an IP address resolves to itself
            return answers(host if host[0].isdigit() or ":" in host else "93.184.215.14")

        for location in ("http://example.org/a.png", "https://169.254.169.254/latest/meta-data/",
                         "https://[::1]/", "https://127.0.0.1/"):
            web = Web({"example.org": [FakeResponse(302, headers={"Location": location})]})
            with self.subTest(location), mock.patch("socket.getaddrinfo", side_effect=dns), \
                    self.assertRaises(DownloadError):
                open_url("https://example.org/", "kviss", connect=web.connect)

    def test_too_many_redirects(self):
        loop = [FakeResponse(302, headers={"Location": "/again"}) for _ in range(download.MAX_REDIRECTS + 1)]
        with self.assertRaisesRegex(DownloadError, "redirects"):
            Web({"example.org": loop}).open("https://example.org/")

    def test_errors(self):
        with self.assertRaisesRegex(DownloadError, "404"):
            Web({"example.org": [FakeResponse(404, reason="Not Found")]}).open("https://example.org/a.png")
        with self.assertRaisesRegex(DownloadError, "where to"):
            Web({"example.org": [FakeResponse(302)]}).open("https://example.org/a.png")

    def test_deadline(self):
        web = Web({"example.org": [FakeResponse(200, b"slow")]})
        d = web.open("https://example.org/a.png")
        with mock.patch("time.monotonic", return_value=1e12), self.assertRaisesRegex(DownloadError, "seconds"):
            d.read(1)


if __name__ == "__main__":
    unittest.main()
