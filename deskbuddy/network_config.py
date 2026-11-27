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


def validate_trial_address(response, expected, paired_host):
    """Accept only a usable numeric IPv4 address from the USB trial."""
    try:
        address = IPv4Address(response)
    except ValueError as exc:
        raise ValueError('The prism did not report a valid IPv4 address.') from exc
    if address.is_multicast or address.is_loopback or address.is_unspecified or address.is_reserved:
        raise ValueError('The prism reported an unusable IPv4 address.')
    if expected is not None and str(address) != expected:
        raise ValueError('The prism reported an unexpected address.')
    if expected is None and address.is_global and str(address) != paired_host:
        raise ValueError('The prism reported an unfamiliar public address.')
    return str(address)
