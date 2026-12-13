"""Local assets only: rendering financial pages never contacts logo providers."""

ISSUER_LOGOS = {
    "Chase": "brands/chase.svg", "Capital One": "brands/capital_one.ico",
    "American Express": "brands/amex.svg", "Bank of America": "brands/bofa.svg",
    "Citi": "brands/citi.ico", "Apple": "brands/apple.svg",
    "Bilt": "brands/bilt.png", "Wells Fargo": "brands/wells_fargo.ico",
    "Discover": "brands/discover.svg",
}
NETWORK_NAMES = {"visa": "Visa", "mastercard": "Mastercard", "amex": "American Express", "discover": "Discover"}


def network_logo(network):
    return f"brands/{network}.svg" if network in NETWORK_NAMES else ""
