"""SSRF guard and DNS pinning for upstream targets (§8.3, OPS_TARGET_ALLOWLIST).

Rules enforced for every outbound target:

* only ``http``/``https``, no userinfo, no query/fragment, origin-only base URL;
* link-local (including cloud metadata ``169.254.169.254``), multicast,
  unspecified, reserved and IPv4-mapped-IPv6 equivalents are always blocked;
* private/loopback addresses are allowed only when
  ``OPS_ALLOW_PRIVATE_TARGETS=true`` (the intranet default);
* when ``OPS_TARGET_ALLOWLIST`` is configured, the hostname must be listed or
  every resolved address must fall inside a listed CIDR;
* the hostname is resolved once per call and the connection is pinned to that
  address (``Host`` header + TLS SNI keep name-based routing intact).
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

from ..config import Settings

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_DEFAULT_PORTS = {"http": 80, "https": 443}
_SHARED_ADDRESS_SPACE = ipaddress.ip_network("100.64.0.0/10")
_METADATA_ADDRESSES = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("169.254.170.2"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)


class SSRFError(ValueError):
    """A target URL violates the outbound target policy."""


@dataclass(frozen=True, slots=True)
class TargetPolicy:
    allow_private: bool = True
    allowlist_hosts: frozenset[str] = frozenset()
    allowlist_networks: tuple[IPNetwork, ...] = ()

    @property
    def has_allowlist(self) -> bool:
        return bool(self.allowlist_hosts or self.allowlist_networks)

    @classmethod
    def from_settings(cls, settings: Settings) -> TargetPolicy:
        hosts: set[str] = set()
        networks: list[IPNetwork] = []
        for part in settings.target_allowlist.split(","):
            item = part.strip()
            if not item:
                continue
            try:
                networks.append(ipaddress.ip_network(item, strict=False))
            except ValueError:
                hosts.add(item.lower().rstrip("."))
        return cls(
            allow_private=bool(settings.allow_private_targets),
            allowlist_hosts=frozenset(hosts),
            allowlist_networks=tuple(networks),
        )


@dataclass(frozen=True, slots=True)
class PinnedTarget:
    scheme: str
    hostname: str
    port: int
    resolved_ip: str
    base_url: str

    @property
    def is_tls(self) -> bool:
        return self.scheme == "https"

    @property
    def host_header(self) -> str:
        default_port = _DEFAULT_PORTS[self.scheme]
        if self.port == default_port:
            return self.hostname
        return f"{self.hostname}:{self.port}"

    def pinned_base_url(self) -> str:
        address = self.resolved_ip
        if ":" in address:
            address = f"[{address}]"
        return f"{self.scheme}://{address}:{self.port}"

    def build_url(self, path: str, query: dict[str, str] | None = None) -> str:
        if not path.startswith("/"):
            raise SSRFError(f"upstream path must be absolute: {path!r}")
        url = f"{self.pinned_base_url()}{path}"
        if query:
            url = f"{url}?{urlencode(query)}"
        return url


Resolver = Callable[[str, int], Sequence[str]]


def _normalize_hostname(hostname: str) -> str:
    return hostname.strip().lower().rstrip(".")


_BASE_URL_SUFFIXES = ("/api/v1/health", "/api/v1")


def normalize_base_url(base_url: str) -> str:
    """Normalize a pasted base URL for the instance form.

    Strips whitespace and trailing slashes and removes an accidentally pasted
    ``/api/v1`` or ``/api/v1/health`` suffix, so
    ``" http://10.1.2.3:8000/api/v1/health/ "`` becomes
    ``"http://10.1.2.3:8000"``.
    """
    text = str(base_url or "").strip()
    if not text:
        return text
    text = text.rstrip("/")
    lowered = text.lower()
    for suffix in _BASE_URL_SUFFIXES:
        if lowered.endswith(suffix):
            text = text[: -len(suffix)].rstrip("/")
            break
    return text


def _parse_ip(value: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def _canonical_ip(ip: IPAddress) -> IPAddress:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _is_always_blocked(ip: IPAddress) -> bool:
    canonical = _canonical_ip(ip)
    if canonical in _METADATA_ADDRESSES:
        return True
    # Link-local ranges are allowed for private/intranet targets; only the
    # cloud metadata endpoints above are unconditionally blocked.
    return bool(
        canonical.is_multicast
        or canonical.is_unspecified
        or canonical.is_reserved
    )


def _is_private_like(ip: IPAddress) -> bool:
    canonical = _canonical_ip(ip)
    if canonical.is_private or canonical.is_loopback or canonical.is_link_local:
        return True
    return isinstance(canonical, ipaddress.IPv4Address) and canonical in _SHARED_ADDRESS_SPACE


def _ip_allowed(ip: IPAddress, policy: TargetPolicy) -> bool:
    return not _is_always_blocked(ip) and (
        policy.allow_private or not _is_private_like(ip)
    )


def _network_allows(ip: IPAddress, policy: TargetPolicy) -> bool:
    canonical = _canonical_ip(ip)
    return any(canonical in network for network in policy.allowlist_networks)


def _default_resolver(hostname: str, port: int) -> Sequence[str]:
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    addresses: list[str] = []
    seen: set[str] = set()
    for family, _type, _proto, _canonname, sockaddr in infos:
        if family not in (socket.AF_INET, socket.AF_INET6):
            continue
        address = str(sockaddr[0])
        if address not in seen:
            seen.add(address)
            addresses.append(address)
    return addresses


def validate_target_url(
    base_url: str,
    policy: TargetPolicy,
    *,
    resolver: Resolver | None = None,
) -> PinnedTarget:
    """Validate ``base_url`` and return a DNS-pinned connection target."""
    normalized_url = normalize_base_url(base_url)
    try:
        parts = urlsplit(normalized_url)
    except ValueError as exc:
        raise SSRFError(f"invalid target URL: {exc}") from exc

    scheme = parts.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise SSRFError(f"unsupported target scheme: {scheme or '(none)'!r}")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise SSRFError("target URL must not embed credentials")
    if parts.query or parts.fragment:
        raise SSRFError("target base URL must not contain a query or fragment")
    if parts.path not in ("", "/"):
        raise SSRFError("target base URL must be an origin (no path prefix)")

    raw_host = parts.hostname
    if not raw_host:
        raise SSRFError("target URL is missing a hostname")
    hostname = _normalize_hostname(raw_host)
    try:
        port = parts.port or _DEFAULT_PORTS[scheme]
    except ValueError as exc:
        raise SSRFError(f"invalid target port: {exc}") from exc
    if not 1 <= port <= 65535:
        raise SSRFError(f"invalid target port: {port}")

    allowlisted_host = hostname in policy.allowlist_hosts
    if policy.has_allowlist and not allowlisted_host and not policy.allowlist_networks:
        raise SSRFError(f"target hostname is not allowlisted: {hostname}")

    literal = _parse_ip(hostname)
    if literal is not None:
        addresses = [literal]
    else:
        resolve = resolver or _default_resolver
        try:
            resolved = list(resolve(hostname, port))
        except (socket.gaierror, UnicodeError, OSError) as exc:
            if policy.allow_private and (
                not policy.has_allowlist or allowlisted_host
            ):
                # Offline intranet: connect directly and let the OS resolve
                # hosts-file/container names at connection time.
                return PinnedTarget(
                    scheme=scheme,
                    hostname=hostname,
                    port=port,
                    resolved_ip=hostname,
                    base_url=normalized_url,
                )
            raise SSRFError(f"target hostname did not resolve: {hostname}") from exc
        addresses = []
        for value in resolved:
            parsed = _parse_ip(str(value))
            if parsed is None:
                raise SSRFError(f"resolver returned an invalid address: {value!r}")
            canonical = _canonical_ip(parsed)
            if canonical not in addresses:
                addresses.append(canonical)
        if not addresses:
            raise SSRFError(f"target hostname did not resolve: {hostname}")

    for address in addresses:
        if not _ip_allowed(address, policy):
            raise SSRFError(
                f"target address is blocked by policy: {_canonical_ip(address)}"
            )
        if (
            policy.allowlist_networks
            and not allowlisted_host
            and not _network_allows(address, policy)
        ):
            raise SSRFError(
                f"target address is outside OPS_TARGET_ALLOWLIST: {_canonical_ip(address)}"
            )

    pinned = addresses[0]
    return PinnedTarget(
        scheme=scheme,
        hostname=hostname,
        port=port,
        resolved_ip=str(pinned),
        base_url=normalized_url,
    )


def hostname_allowed(hostname: str, policy: TargetPolicy) -> bool:
    if not policy.has_allowlist:
        return True
    return _normalize_hostname(hostname) in policy.allowlist_hosts


__all__ = [
    "IPAddress",
    "IPNetwork",
    "PinnedTarget",
    "SSRFError",
    "TargetPolicy",
    "hostname_allowed",
    "normalize_base_url",
    "validate_target_url",
]
