"""Sector and country from the codes SEC EDGAR names, through the two tables."""

from plutos import labels, market


def test_an_industry_code_gives_one_of_the_market_pages_sectors():
    assert {name for _, _, name in labels.SECTORS} == set(market.SECTOR_NAMES.values())
    assert [
        labels.sector(code)
        for code in ("3674", "7372", "7370", "3760", "6211", "1040", "2834", "4911", "6798")
    ] == [
        "Technology",  # semiconductors
        "Technology",  # prepackaged software
        "Technology",  # computer programming and data processing
        "Industrials",  # guided missiles and space vehicles
        "Financials",  # security brokers
        "Materials",  # gold and silver ores
        "Health care",  # pharmaceutical preparations
        "Utilities",  # electric services
        "Real estate",  # real estate investment trusts
    ]


def test_the_narrow_row_of_a_group_wins_over_the_wide_one():
    assert labels.sector("3571") == "Technology"  # computers, inside machinery
    assert labels.sector("3559") == "Industrials"
    assert labels.sector("5912") == "Everyday goods"  # drug stores, inside retail
    assert labels.sector("5961") == "Consumer goods and services"
    assert labels.sector("0100") == "Everyday goods"  # EDGAR writes it with or without
    assert labels.sector("100") == "Everyday goods"  # the leading zero


def test_a_code_the_table_does_not_know_has_no_sector():
    for code in ("9995", "8731", "8888", "0000", "", None, "36x4", "Semiconductors"):
        assert labels.sector(code) is None, code


def test_rows_of_the_sector_table_are_ordered_so_that_each_can_be_reached():
    for index, (low, high, _) in enumerate(labels.SECTORS):
        assert low <= high
        covered = any(a <= low and high <= b for a, b, _ in labels.SECTORS[:index])
        assert not covered, (low, high)  # an earlier row would always win


def test_an_address_code_gives_the_country():
    assert [labels.country(code) for code in ("CA", "TX", "DC", "X1", "A6", "F5", "2M", "L3")] == [
        "United States",
        "United States",
        "United States",
        "United States",
        "Canada",  # Ontario
        "Taiwan",
        "Germany",
        "Israel",
    ]
    assert labels.country(" ca ") == "United States"


def test_a_code_the_table_does_not_know_has_no_country():
    for code in ("XX", "ZZ", "", None, "California"):
        assert labels.country(code) is None, code
