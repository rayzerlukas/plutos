"""Sector and country of a company, from the two codes SEC EDGAR gives for it.

EDGAR names an industry code for every company (the SIC code, four digits) and the
state or country of its business address (two characters). The two tables here turn
them into the words the pages show. They are the only place where that happens and hold
for every company: a new code goes into a table, never into a branch for one company. A
code a table does not know gives None, which the pages show as "Not available".
"""

TECHNOLOGY = "Technology"
FINANCIALS = "Financials"
CONSUMER = "Consumer goods and services"
HEALTH_CARE = "Health care"
COMMUNICATION = "Communication"
INDUSTRIALS = "Industrials"
EVERYDAY_GOODS = "Everyday goods"
ENERGY = "Energy"
UTILITIES = "Utilities"
MATERIALS = "Materials"
REAL_ESTATE = "Real estate"
"""The eleven sectors of the Market page (`market.SECTOR_NAMES`), so a sector means the
same on both pages."""

SECTORS: tuple[tuple[int, int, str], ...] = (
    # farming, mining, building
    (100, 999, EVERYDAY_GOODS),  # crops, livestock, fishing
    (1000, 1099, MATERIALS),  # metal mining, gold and silver ores
    (1200, 1399, ENERGY),  # coal, oil and gas
    (1400, 1499, MATERIALS),  # stone, sand, minerals
    (1500, 1799, INDUSTRIALS),  # building and construction
    # making things
    (2000, 2199, EVERYDAY_GOODS),  # food, drinks, tobacco
    (2200, 2399, CONSUMER),  # textiles, clothes
    (2400, 2499, MATERIALS),  # wood
    (2500, 2599, CONSUMER),  # furniture
    (2600, 2699, MATERIALS),  # paper
    (2700, 2799, COMMUNICATION),  # newspapers, books, printing
    (2830, 2836, HEALTH_CARE),  # drugs
    (2840, 2844, EVERYDAY_GOODS),  # soap, cosmetics
    (2800, 2899, MATERIALS),  # chemicals
    (2900, 2999, ENERGY),  # oil refining
    (3000, 3099, MATERIALS),  # rubber, plastics
    (3100, 3199, CONSUMER),  # leather, shoes
    (3200, 3399, MATERIALS),  # glass, cement, steel, metals
    (3400, 3499, INDUSTRIALS),  # metal products
    (3570, 3579, TECHNOLOGY),  # computers, office machines
    (3500, 3599, INDUSTRIALS),  # machinery
    (3630, 3639, CONSUMER),  # household appliances
    (3650, 3659, CONSUMER),  # audio and video sets
    (3660, 3679, TECHNOLOGY),  # communications equipment, electronic parts, chips
    (3600, 3699, INDUSTRIALS),  # electrical equipment
    (3710, 3719, CONSUMER),  # cars and car parts
    (3750, 3759, CONSUMER),  # motorcycles, bicycles
    (3700, 3799, INDUSTRIALS),  # aircraft, ships, trains, rockets
    (3812, 3812, INDUSTRIALS),  # navigation and detection systems
    (3820, 3829, TECHNOLOGY),  # measuring and control instruments
    (3840, 3851, HEALTH_CARE),  # medical instruments
    (3860, 3861, TECHNOLOGY),  # photographic equipment
    (3870, 3873, CONSUMER),  # watches
    (3900, 3999, CONSUMER),  # jewellery, toys, sports goods
    # moving things, networks, supply
    (4600, 4699, ENERGY),  # pipelines
    (4000, 4799, INDUSTRIALS),  # rail, trucks, ships, airlines
    (4800, 4899, COMMUNICATION),  # telephone, radio, television, cable
    (4950, 4959, INDUSTRIALS),  # waste
    (4900, 4999, UTILITIES),  # electricity, gas, water
    # trade
    (5045, 5045, TECHNOLOGY),  # computers wholesale
    (5047, 5047, HEALTH_CARE),  # medical supplies wholesale
    (5000, 5099, INDUSTRIALS),  # lasting goods wholesale
    (5122, 5122, HEALTH_CARE),  # drugs wholesale
    (5160, 5169, MATERIALS),  # chemicals wholesale
    (5170, 5172, ENERGY),  # petroleum wholesale
    (5100, 5199, EVERYDAY_GOODS),  # groceries and other daily goods wholesale
    (5331, 5331, EVERYDAY_GOODS),  # variety stores
    (5399, 5399, EVERYDAY_GOODS),  # general stores
    (5400, 5499, EVERYDAY_GOODS),  # food stores
    (5912, 5912, EVERYDAY_GOODS),  # drug stores
    (5200, 5999, CONSUMER),  # shops, restaurants, mail order
    # money and property
    (6500, 6599, REAL_ESTATE),  # real estate
    (6798, 6798, REAL_ESTATE),  # real estate investment trusts
    (6000, 6799, FINANCIALS),  # banks, lenders, brokers, insurers, holdings
    # services
    (7000, 7099, CONSUMER),  # hotels
    (7200, 7299, CONSUMER),  # personal services
    (7310, 7319, COMMUNICATION),  # advertising
    (7370, 7379, TECHNOLOGY),  # software, data processing, computer services
    (7300, 7399, INDUSTRIALS),  # business services
    (7500, 7599, CONSUMER),  # car rental and repair
    (7600, 7699, INDUSTRIALS),  # repair
    (7800, 7899, COMMUNICATION),  # films, video
    (7900, 7999, CONSUMER),  # amusement, sports, gambling
    (8000, 8099, HEALTH_CARE),  # hospitals, laboratories, care
    (8100, 8199, INDUSTRIALS),  # legal services
    (8200, 8299, CONSUMER),  # schools
    (8700, 8730, INDUSTRIALS),  # engineering, accounting
    (8732, 8799, INDUSTRIALS),  # market research, testing, management
)
"""Industry code from, to (both included) and the sector. The first row a code falls
into gives the sector, so the narrow rows stand before the wide ones of their group."""


def sector(code: str | None) -> str | None:
    """The sector of an industry code as EDGAR writes it ("3674"); None if the table
    does not know it."""
    if not code or not code.isdigit():
        return None
    number = int(code)
    return next((name for low, high, name in SECTORS if low <= number <= high), None)


UNITED_STATES = "United States"
CANADA = "Canada"

_US_STATES = (
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE "
    "NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY X1"
)
_CANADIAN_PROVINCES = "A0 A1 A2 A3 A4 A5 A6 A7 A8 A9 B0 Z4"

COUNTRIES: dict[str, str] = {
    **dict.fromkeys(_US_STATES.split(), UNITED_STATES),
    **dict.fromkeys(_CANADIAN_PROVINCES.split(), CANADA),
    "C0": "United Arab Emirates",
    "C1": "Argentina",
    "C3": "Australia",
    "C4": "Austria",
    "C9": "Belgium",
    "D0": "Bermuda",
    "D5": "Brazil",
    "D8": "British Virgin Islands",
    "E9": "Cayman Islands",
    "F3": "Chile",
    "F4": "China",
    "F5": "Taiwan",
    "F8": "Colombia",
    "G4": "Cyprus",
    "G7": "Denmark",
    "H9": "Finland",
    "I0": "France",
    "J3": "Greece",
    "K3": "Hong Kong",
    "K5": "Hungary",
    "K6": "Iceland",
    "K7": "India",
    "K8": "Indonesia",
    "L2": "Ireland",
    "L3": "Israel",
    "L6": "Italy",
    "M0": "Japan",
    "M5": "South Korea",
    "N4": "Luxembourg",
    "N5": "Macau",
    "N8": "Malaysia",
    "O1": "Malta",
    "O5": "Mexico",
    "O9": "Monaco",
    "P7": "Netherlands",
    "PR": "Puerto Rico",
    "Q2": "New Zealand",
    "Q8": "Norway",
    "R1": "Panama",
    "R5": "Peru",
    "R6": "Philippines",
    "R9": "Poland",
    "S1": "Portugal",
    "T3": "South Africa",
    "U0": "Singapore",
    "U3": "Spain",
    "V7": "Sweden",
    "V8": "Switzerland",
    "W1": "Thailand",
    "W8": "Turkey",
    "X0": "United Kingdom",
    "X3": "Uruguay",
    "Y7": "Guernsey",
    "Y8": "Isle of Man",
    "Y9": "Jersey",
    "1T": "Marshall Islands",
    "2M": "Germany",
}
"""EDGAR's code for the state or country of an address and the country. A US state and
a Canadian province give their country."""


def country(code: str | None) -> str | None:
    """The country of an address code as EDGAR writes it ("CA", "F5"); None if the table
    does not know it."""
    return COUNTRIES.get(code.strip().upper()) if code else None
