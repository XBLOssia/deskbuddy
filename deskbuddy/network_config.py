"""Validate user-entered static IPv4 settings for the prism."""
from ipaddress import IPv4Address, IPv4Network


def validate_static(address, mask, gateway, dns):
    try:
        host = IPv4Address(address.strip())
        router = IPv4Address(gateway.strip())
        resolver = IPv4Address(dns.strip())
        network = IPv4Network((str(host), mask.strip()), strict=False)
    except ValueError as exc:
        raise ValueError('Enter valid IPv4 addresses and a subnet mask.') from exc
    if network.prefixlen > 30 or network.prefixlen == 0:
        raise ValueError('Choose a subnet with usable host addresses.')
    for value in (host, router):
        if value.is_multicast or value.is_loopback or value.is_unspecified or value.is_reserved:
            raise ValueError('The address and gateway must be usable local IPv4 addresses.')
        if value not in network or value in (network.network_address, network.broadcast_address):
            raise ValueError('The address and gateway must be usable hosts on the same subnet.')
    if host == router:
        raise ValueError('The device address and gateway must be different.')
    if resolver.is_multicast or resolver.is_loopback or resolver.is_unspecified or resolver.is_reserved:
        raise ValueError('Enter a usable DNS server IPv4 address.')
    return str(host), str(network.netmask), str(router), str(resolver)
