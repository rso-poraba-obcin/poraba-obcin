import pytest

from analytics_api.builders import is_builder, known_builders, short_name
from analytics_api.comparison import similar_to
from analytics_api.domain import Residents


@pytest.mark.parametrize(
    "name",
    [
        "VG5, GRADNJA, INŽENIRING IN SVETOVANJE, D.O.O.",
        "VG5 D.O.O.",  # the same company before 2025
        "CGP, D.D.",
        "TRGOGRAD, D.O.O., LITIJA",
        "KOMUNALNE GRADNJE D.O.O.",
        "CESTNO PODJETJE PTUJ D.D.",
        "GORENJSKA GRADBENA DRUŽBA D.D.",
    ],
)
def test_builders_are_recognised_in_both_formats(name):
    assert is_builder(name)


@pytest.mark.parametrize(
    "name",
    [
        "FIZIČNA OSEBA",
        "GB D.D., KRANJ",  # a bank
        "KOSTAK, KOMUNALNO IN GRADBENO PODJETJE, D.D.",  # a utility
        "SREDNJA GRADBENA ŠOLA",
        "TRGOVINA Z GRADBENIM MATERIALOM D.O.O.",
        "INTERFINANCE D.O.O.",
        "VG5",  # not a company
    ],
)
def test_others_are_not_builders(name):
    assert not is_builder(name)


def test_the_list_of_builders_has_short_names_of_companies_only():
    assert len(known_builders()) > 400
    assert all(short_name(n) == n for n in known_builders())


def test_similar_means_size_and_density_as_ratios():
    population = {
        "001": Residents(10_000, 100),
        "002": Residents(11_000, 110),
        "003": Residents(10_000, 1_000),  # same size, but ten times as sparse
        "004": Residents(5_000, 50),
        "005": Residents(290_000, 275),
    }
    assert similar_to("001", population, 4) == ["002", "004", "003", "005"]
    assert similar_to("001", population, 1) == ["002"]
