import re

import pytest
from django.db import IntegrityError
from django.test import Client

from logbook.forms import OutdoorAscentForm
from logbook.models import Crag, IndoorAscent, OutdoorAscent, OutdoorRoute, Session

from .helpers import get, post
from .test_log_ascent import add as add_indoor
from .test_session_detail import log_session

DEFAULT_DISCIPLINE = {"sport": "sport", "trad": "trad", "boulder": "boulder"}


def add(client: Client, pk: int, **fields: str):
    route_type = fields.get("route_type", "sport")
    data = {
        "kind": "outdoor",
        "crag": "Froggatt",
        "name": "Great Slab",
        "route_type": route_type,
        "grade": "V4" if route_type == "boulder" else "20",
        "discipline": DEFAULT_DISCIPLINE[route_type],
        "result": "onsight",
        **fields,
    }
    return post(client, f"/sessions/{pk}/ascents/new/", data)


def page(client: Client, path: str) -> str:
    return get(client, path).content.decode()


def options(html: str, field: str) -> list[str]:
    """The option values of the named select."""
    match = re.search(rf'<select name="{field}".*?</select>', html, re.S)
    assert match, field
    return [v for v in re.findall(r'<option value="([^"]*)"', match[0]) if v]


@pytest.fixture
def session(signed_in_client: Client) -> int:
    return log_session(signed_in_client)


def test_logging_creates_the_crag_route_and_ascent(
    signed_in_client: Client, session: int
):
    response = add(
        signed_in_client,
        session,
        crag="  Froggatt ",
        climbed_with="Sam and Alex",
        notes="Cold rock",
    )

    assert response.status_code == 302
    ascent = OutdoorAscent.objects.select_related("route__crag").get()
    assert ascent.route.crag.name == "Froggatt"
    assert (ascent.route.name, ascent.route.grade) == ("Great Slab", "20")
    assert ascent.route.grade_system == "ewbank"
    assert ascent.date == Session.objects.get().date
    assert ascent.climbed_with == "Sam and Alex"
    html = page(signed_in_client, f"/sessions/{session}/")
    for expected in [
        "Great Slab",
        "(20)",
        "Froggatt",
        "Sport",
        "Onsight",
        "with Sam and Alex",
        "Cold rock",
    ]:
        assert expected in html, expected
    assert "No Ascents yet" not in html


@pytest.mark.parametrize(
    ("route_type", "system"),
    [("sport", "ewbank"), ("trad", "ewbank"), ("boulder", "v")],
)
def test_the_grade_system_defaults_by_route_type(
    signed_in_client: Client, session: int, route_type: str, system: str
):
    assert add(signed_in_client, session, route_type=route_type).status_code == 302

    assert OutdoorRoute.objects.get().grade_system == system


@pytest.mark.parametrize(
    "bad",
    [
        {"crag": " "},
        {"name": " "},
        {"route_type": "top_rope", "discipline": "top_rope"},
        {"grade": ""},
        {"grade": "V4"},
        {"date": "2026-11-21"},
    ],
)
def test_a_bad_submission_saves_nothing(
    signed_in_client: Client, session: int, bad: dict[str, str]
):
    data = {"route_type": "sport", "discipline": "sport", **bad}
    route_type = data.pop("route_type")
    response = post(
        signed_in_client,
        f"/sessions/{session}/ascents/new/",
        {
            "kind": "outdoor",
            "crag": "Froggatt",
            "name": "Great Slab",
            "route_type": route_type,
            "grade": "20",
            "result": "onsight",
            **data,
        },
    )

    assert response.status_code == 422
    assert not OutdoorAscent.objects.exists()
    assert not OutdoorRoute.objects.exists()
    assert not Crag.objects.exists()


def test_an_existing_crag_is_reused_ignoring_case(
    signed_in_client: Client, session: int
):
    Crag.objects.create(name="Froggatt")

    add(signed_in_client, session, crag="FROGGATT")

    assert Crag.objects.count() == 1


ALLOWED_DISCIPLINES = {
    "sport": ["sport", "trad", "second", "top_rope"],
    "trad": ["trad", "second", "top_rope"],
    "boulder": ["boulder"],
}
ROPE_LEAD = [
    "onsight", "flash", "redpoint", "pinkpoint", "dogged", "lead_solo", "working",
    "retreat", "attempt", "tick",
]  # fmt: skip
ALLOWED_RESULTS = {
    "trad": ROPE_LEAD,
    "sport": ROPE_LEAD,
    "second": ["onsight", "flash", "clean", "dogged", "attempt", "tick"],
    "top_rope": [
        "onsight", "flash", "clean", "dogged", "roped_solo", "attempt", "tick",
    ],
    "boulder": ["onsight", "flash", "working", "attempt", "dab", "tick"],
}  # fmt: skip
ALL_DISCIPLINES = list(ALLOWED_RESULTS)
ALL_RESULTS = sorted(
    {r for results in ALLOWED_RESULTS.values() for r in results} | {"repeat"}
)


@pytest.mark.parametrize("route_type", list(ALLOWED_DISCIPLINES))
@pytest.mark.parametrize("discipline", ALL_DISCIPLINES)
def test_the_route_type_limits_the_discipline(
    signed_in_client: Client, session: int, route_type: str, discipline: str
):
    response = add(
        signed_in_client, session, route_type=route_type, discipline=discipline
    )

    allowed = discipline in ALLOWED_DISCIPLINES[route_type]
    assert response.status_code == (302 if allowed else 422)
    assert OutdoorAscent.objects.count() == int(allowed)


@pytest.mark.parametrize("discipline", ALL_DISCIPLINES)
@pytest.mark.parametrize("result", ALL_RESULTS)
def test_the_discipline_limits_the_result(
    signed_in_client: Client, session: int, discipline: str, result: str
):
    route_type = discipline if discipline in ("trad", "boulder") else "sport"

    response = add(
        signed_in_client,
        session,
        route_type=route_type,
        discipline=discipline,
        result=result,
    )

    allowed = result in ALLOWED_RESULTS[discipline]
    assert response.status_code == (302 if allowed else 422)
    assert OutdoorAscent.objects.count() == int(allowed)


@pytest.mark.parametrize("discipline", ["roped_solo", "pinkpoint", "second", "trad"])
def test_indoor_ascents_do_not_take_outdoor_values(
    signed_in_client: Client, session: int, discipline: str
):
    field = "discipline" if discipline in ("second", "trad") else "result"

    response = add_indoor(
        signed_in_client,
        session,
        route_type="sport",
        **{"discipline": "sport", "result": "onsight", field: discipline},
    )

    assert response.status_code == 422
    assert not IndoorAscent.objects.exists()


@pytest.mark.parametrize(
    ("result", "kept"), [("dogged", 3), ("onsight", None), ("tick", None)]
)
def test_rests_are_kept_only_for_dogged(
    signed_in_client: Client, session: int, result: str, kept: int | None
):
    add(signed_in_client, session, result=result, rests="3")

    assert OutdoorAscent.objects.get().rests == kept


def test_rests_show_on_the_session_page(signed_in_client: Client, session: int):
    add(signed_in_client, session, result="dogged", rests="3")

    assert "3 rests" in page(signed_in_client, f"/sessions/{session}/")


def test_a_duplicate_name_at_a_crag_is_refused_and_the_existing_route_offered(
    signed_in_client: Client, session: int
):
    add(signed_in_client, session)
    route = OutdoorRoute.objects.get()

    response = add(
        signed_in_client,
        session,
        crag="froggatt",
        name=" GREAT SLAB ",
        route_type="trad",
        grade="15",
        climbed_with="Sam",
    )
    html = response.content.decode()

    assert response.status_code == 422
    assert "already exists at Froggatt" in html
    assert f'name="route" value="{route.pk}"' in html
    # Only what suits the existing sport Route is offered, and the entry is kept.
    assert options(html, "discipline") == ["sport", "trad", "second", "top_rope"]
    assert 'value="Sam"' in html
    assert OutdoorRoute.objects.count() == 1
    assert OutdoorAscent.objects.count() == 1

    again = add(signed_in_client, session, route=str(route.pk), result="redpoint")

    assert again.status_code == 302
    assert OutdoorRoute.objects.count() == 1
    assert route.ascents.count() == 2  # pyright: ignore[reportAttributeAccessIssue]


def test_the_same_name_is_allowed_at_another_crag(
    signed_in_client: Client, session: int
):
    add(signed_in_client, session)

    assert add(signed_in_client, session, crag="Stanage").status_code == 302
    assert OutdoorRoute.objects.count() == 2


def test_the_database_refuses_a_duplicate_name_at_a_crag(db):
    crag = Crag.objects.create(name="Froggatt")
    OutdoorRoute.objects.create(crag=crag, name="Slab", route_type="sport", grade="20")

    with pytest.raises(IntegrityError):
        OutdoorRoute.objects.create(
            crag=crag, name="SLAB", route_type="trad", grade="15"
        )


def test_a_route_created_concurrently_is_offered_not_a_server_error(
    signed_in_client: Client, session: int, monkeypatch: pytest.MonkeyPatch
):
    add(signed_in_client, session)
    real = OutdoorAscentForm.existing_route
    calls = []

    def miss_once(self, place_name: str, name: str):
        calls.append(name)
        return None if len(calls) == 1 else real(self, place_name, name)

    monkeypatch.setattr(OutdoorAscentForm, "existing_route", miss_once)

    response = add(signed_in_client, session)

    assert response.status_code == 422
    assert "already exists at Froggatt" in response.content.decode()
    assert OutdoorAscent.objects.count() == 1


def search(client: Client, pk: int, crag: str, name: str) -> str:
    return page(
        client,
        f"/sessions/{pk}/routes/search/?kind=outdoor&crag={crag}&name={name}",
    )


def test_search_lists_only_that_crags_routes_with_grade_and_last_result(
    signed_in_client: Client, session: int
):
    add(signed_in_client, session, name="Great Slab", result="flash")
    add(signed_in_client, session, name="Slab Direct", grade="22", result="retreat")
    add(signed_in_client, session, crag="Stanage", name="Other Slab")
    add_indoor(signed_in_client, session, gym="Froggatt", name="Indoor Slab")

    html = search(signed_in_client, session, "froggatt", "slab")

    assert "Great Slab" in html and "Slab Direct" in html
    assert "Other Slab" not in html and "Indoor Slab" not in html
    assert "(22)" in html
    assert "last: Flash" in html and "last: Retreat" in html
    route = OutdoorRoute.objects.get(name="Great Slab")
    assert f"?kind=outdoor&amp;route={route.pk}" in html


def test_a_search_with_no_match_mentions_the_crag(
    signed_in_client: Client, session: int
):
    assert "at this Crag" in search(signed_in_client, session, "Froggatt", "zzz")


def test_choosing_a_search_match_shows_that_route(
    signed_in_client: Client, session: int
):
    add(signed_in_client, session, route_type="trad")
    route = OutdoorRoute.objects.get()

    html = page(
        signed_in_client,
        f"/sessions/{session}/ascents/form/?kind=outdoor&route={route.pk}",
    )

    assert f'name="route" value="{route.pk}"' in html
    assert options(html, "discipline") == ["trad", "second", "top_rope"]
    assert 'name="grade"' not in html


def test_the_form_lets_the_athlete_switch_between_indoor_and_outdoor(
    signed_in_client: Client, session: int
):
    indoor = page(signed_in_client, f"/sessions/{session}/")
    outdoor = page(signed_in_client, f"/sessions/{session}/ascents/form/?kind=outdoor")

    form = f"/sessions/{session}/ascents/form/"
    assert f'hx-get="{form}?kind=outdoor"' in indoor
    assert 'name="gym"' in indoor and 'name="crag"' not in indoor
    assert f'hx-get="{form}?kind=indoor"' in outdoor
    assert 'name="crag"' in outdoor and 'name="gym"' not in outdoor
    assert 'name="climbed_with"' in outdoor
    assert 'name="climbed_with"' not in indoor
    assert options(outdoor, "route_type") == ["sport", "trad", "boulder"]
    assert 'hx-get="/results/options/?kind=outdoor"' in outdoor


def test_the_form_starts_with_the_kind_last_logged(
    signed_in_client: Client, session: int
):
    add(signed_in_client, session, route_type="trad", discipline="second")

    html = page(signed_in_client, f"/sessions/{session}/")

    assert 'name="crag" value="Froggatt"' in html
    assert '<option value="second" selected>' in html
    assert '<option value="trad" selected>' in html


@pytest.mark.parametrize(("discipline", "results"), list(ALLOWED_RESULTS.items()))
def test_the_result_options_follow_the_outdoor_discipline(
    signed_in_client: Client, discipline: str, results: list[str]
):
    html = page(
        signed_in_client,
        f"/results/options/?kind=outdoor&discipline={discipline}",
    )

    assert re.findall(r'<option value="([^"]+)"', html) == results


def test_a_session_date_change_cannot_orphan_an_outdoor_ascent(
    signed_in_client: Client, session: int
):
    add(signed_in_client, session)

    response = post(
        signed_in_client, f"/sessions/{session}/edit/", {"date": "2026-11-21"}
    )

    assert "1 Ascent would fall outside" in response.content.decode()


def test_counts_include_both_kinds(signed_in_client: Client, session: int):
    add(signed_in_client, session)
    add_indoor(signed_in_client, session)

    assert '<td data-label="Ascents">2</td>' in page(signed_in_client, "/")
    assert "2 Ascents" in page(signed_in_client, f"/sessions/{session}/delete/")


def test_deleting_a_session_removes_outdoor_ascents_and_keeps_routes(
    signed_in_client: Client, session: int
):
    add(signed_in_client, session)

    post(signed_in_client, f"/sessions/{session}/delete/")

    assert not OutdoorAscent.objects.exists()
    assert OutdoorRoute.objects.count() == 1


def test_a_crag_with_routes_cannot_be_deleted(signed_in_client: Client, session: int):
    add(signed_in_client, session)
    crag = Crag.objects.get()

    response = post(signed_in_client, f"/crags/{crag.pk}/delete/")

    assert response.status_code == 409
    assert "has Routes" in response.content.decode()
    assert Crag.objects.exists()


def test_a_blank_outdoor_form_starts_with_a_matching_type_discipline_and_grades(
    signed_in_client: Client, session: int
):
    html = page(signed_in_client, f"/sessions/{session}/ascents/form/?kind=outdoor")

    assert '<option value="sport" selected>' in html
    assert options(html, "grade")[:3] == ["1", "2", "3"]
    assert "redpoint" in options(html, "result")


@pytest.mark.parametrize("kind", ["indoor", "outdoor"])
def test_the_search_keeps_its_results_container(
    signed_in_client: Client, session: int, kind: str
):
    html = page(signed_in_client, f"/sessions/{session}/ascents/form/?kind={kind}")

    for field in [f'name="{"gym" if kind == "indoor" else "crag"}"', 'name="name"']:
        match = re.search(rf"<input[^>]*{field}[^>]*>", html)
        assert match and 'hx-swap="innerHTML"' in match[0], field


def test_a_duplicate_with_an_unsuitable_discipline_must_be_chosen_again(
    signed_in_client: Client, session: int
):
    add(signed_in_client, session, route_type="trad", grade="15")

    response = add(signed_in_client, session, route_type="boulder", result="dab")
    html = response.content.decode()

    assert response.status_code == 422
    assert "Choose the Discipline and Result again" in html
    assert '<option value="" selected>' in html
    assert options(html, "result") == []
    assert OutdoorAscent.objects.count() == 1


def test_a_name_differing_only_by_unusual_case_is_not_a_server_error(
    signed_in_client: Client, session: int
):
    add(signed_in_client, session, name="\u0130ncir")

    assert add(signed_in_client, session, name="incir").status_code in (302, 422)
