import datetime

import pytest
from django.db import IntegrityError
from django.test import Client

from logbook.forms import OutdoorRouteEditForm
from logbook.models import Crag, OutdoorAscent, OutdoorRoute, Session

from .helpers import get, post


@pytest.fixture
def crag(db) -> Crag:
    return Crag.objects.create(name="Froggatt")


def make_route(crag: Crag, **kw) -> OutdoorRoute:
    defaults = {"name": "Slab", "grade": "20", "route_type": "sport", "crag": crag}
    return OutdoorRoute.objects.create(**{**defaults, **kw})


def climb(route: OutdoorRoute) -> OutdoorAscent:
    session = Session.objects.create(date=datetime.date(2026, 11, 1))
    return OutdoorAscent.objects.create(
        session=session, route=route, discipline="top_rope", result="clean"
    )


def form_data(route: OutdoorRoute, **kw) -> dict[str, str]:
    data = {
        "name": route.name,
        "crag": str(route.crag_id),  # pyright: ignore[reportAttributeAccessIssue]
        "route_type": route.route_type,
        "grade_system": route.grade_system,
        "grade": route.grade,
    }
    data.update(kw)
    return data


def url(route: OutdoorRoute) -> str:
    return f"/outdoor-routes/{route.pk}/edit/"


def test_anonymous_user_is_redirected_to_login():
    assert Client().get("/outdoor-routes/1/edit/")["Location"].startswith("/login/")
    assert Client().post("/outdoor-routes/1/edit/")["Location"].startswith("/login/")


def test_unknown_route_is_not_found(signed_in_client: Client):
    assert get(signed_in_client, "/outdoor-routes/999999/edit/").status_code == 404


def test_every_attribute_can_be_set_and_edited(signed_in_client: Client, crag: Crag):
    route = make_route(crag)

    response = post(
        signed_in_client,
        url(route),
        form_data(
            route,
            name="Great Slab",
            grade_system="french",
            grade="6a",
            stars="3",
            length_m="25",
            description="Delicate",
            style="slab",
            first_ascensionist="J. Brown",
            first_ascent_date="1951-01-01",
            aspect="SW",
            bolts="8",
        ),
    )

    assert response["Location"] == "/crags/"
    route.refresh_from_db()
    assert (route.name, route.grade, route.grade_system) == (
        "Great Slab",
        "6a",
        "french",
    )
    assert (route.stars, route.length_m, route.description, route.style) == (
        3,
        25,
        "Delicate",
        "slab",
    )
    assert route.first_ascensionist == "J. Brown"
    assert route.first_ascent_date == datetime.date(1951, 1, 1)
    assert (route.aspect, route.bolts) == ("SW", 8)

    page = get(signed_in_client, url(route)).content.decode()
    for expected in ["Great Slab", "J. Brown", 'value="1951-01-01"', "Delicate"]:
        assert expected in page, expected


def test_optional_attributes_can_be_cleared(signed_in_client: Client, crag: Crag):
    route = make_route(
        crag,
        stars=2,
        bolts=6,
        aspect="N",
        first_ascensionist="Sam",
        first_ascent_date=datetime.date(2000, 1, 1),
    )

    assert post(signed_in_client, url(route), form_data(route)).status_code == 302

    route.refresh_from_db()
    assert (route.stars, route.bolts, route.aspect) == (None, None, "")
    assert (route.first_ascensionist, route.first_ascent_date) == ("", None)


@pytest.mark.parametrize("aspect", ["N", "NE", "E", "SE", "S", "SW", "W", "NW"])
def test_each_compass_aspect_is_accepted(
    signed_in_client: Client, crag: Crag, aspect: str
):
    route = make_route(crag)

    post(signed_in_client, url(route), form_data(route, aspect=aspect))

    route.refresh_from_db()
    assert route.aspect == aspect


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("stars", "-1"),
        ("stars", "4"),
        ("aspect", "NNE"),
        ("aspect", "north"),
        ("bolts", "0"),
        ("length_m", "0"),
        ("grade", "V3"),
        ("grade", ""),
        ("name", ""),
        ("route_type", "top_rope"),
        ("first_ascent_date", "1951"),
    ],
)
def test_bad_values_are_rejected(
    signed_in_client: Client, crag: Crag, field: str, value: str
):
    route = make_route(crag)
    before = OutdoorRoute.objects.values().get()

    response = post(signed_in_client, url(route), form_data(route, **{field: value}))

    assert response.status_code == 200
    assert "errorlist" in response.content.decode()
    assert OutdoorRoute.objects.values().get() == before


@pytest.mark.parametrize(("route_type", "grade"), [("trad", "20"), ("boulder", "V3")])
def test_bolts_are_rejected_unless_the_route_is_sport(
    signed_in_client: Client, crag: Crag, route_type: str, grade: str
):
    route = make_route(crag, route_type=route_type, grade=grade)

    response = post(signed_in_client, url(route), form_data(route, bolts="5"))

    assert response.status_code == 200
    assert "Bolts only apply to sport Routes" in response.content.decode()
    route.refresh_from_db()
    assert route.bolts is None


def test_a_route_can_be_moved_to_another_crag(signed_in_client: Client, crag: Crag):
    other = Crag.objects.create(name="Stanage")
    route = make_route(crag)

    response = post(signed_in_client, url(route), form_data(route, crag=str(other.pk)))

    assert response.status_code == 302
    route.refresh_from_db()
    assert route.crag == other


@pytest.mark.parametrize("move", [True, False])
def test_a_name_already_used_at_the_crag_is_rejected(
    signed_in_client: Client, crag: Crag, move: bool
):
    other = Crag.objects.create(name="Stanage")
    make_route(crag, name="Taken")
    route = make_route(other if move else crag, name="TAKEN" if move else "Free")
    change = {"crag": str(crag.pk)} if move else {"name": "taken"}
    before = (route.name, route.crag_id)  # pyright: ignore[reportAttributeAccessIssue]

    response = post(signed_in_client, url(route), form_data(route, **change))

    assert response.status_code == 200
    assert "already exists at this Crag" in response.content.decode()
    route.refresh_from_db()
    assert (route.name, route.crag_id) == before  # pyright: ignore[reportAttributeAccessIssue]


def test_a_route_can_keep_its_own_name_in_another_case(
    signed_in_client: Client, crag: Crag
):
    route = make_route(crag)

    response = post(signed_in_client, url(route), form_data(route, name="SLAB"))

    assert response.status_code == 302


def test_a_duplicate_that_slips_past_validation_is_not_a_server_error(
    signed_in_client: Client, crag: Crag, monkeypatch: pytest.MonkeyPatch
):
    make_route(crag, name="Taken")
    route = make_route(crag, name="Free")
    monkeypatch.setattr(OutdoorRouteEditForm, "validate_unique", lambda self: None)
    monkeypatch.setattr(OutdoorRoute, "validate_constraints", lambda self, **kw: None)

    response = post(signed_in_client, url(route), form_data(route, name="taken"))

    assert response.status_code == 200
    assert "already exists at this Crag" in response.content.decode()


def test_type_can_change_while_there_are_no_ascents(
    signed_in_client: Client, crag: Crag
):
    route = make_route(crag)

    post(signed_in_client, url(route), form_data(route, route_type="trad"))

    route.refresh_from_db()
    assert route.route_type == "trad"


def test_type_cannot_change_once_the_route_has_ascents(
    signed_in_client: Client, crag: Crag
):
    route = make_route(crag)
    climb(route)

    response = post(signed_in_client, url(route), form_data(route, route_type="trad"))

    assert response.status_code == 200
    assert "Route type cannot be changed" in response.content.decode()
    route.refresh_from_db()
    assert route.route_type == "sport"


def test_a_locked_type_offers_only_itself(signed_in_client: Client, crag: Crag):
    route = make_route(crag)
    climb(route)

    page = get(signed_in_client, url(route)).content.decode()

    assert 'value="sport"' in page
    assert 'value="trad"' not in page


def test_other_attributes_can_still_change_with_ascents(
    signed_in_client: Client, crag: Crag
):
    route = make_route(crag)
    climb(route)

    response = post(signed_in_client, url(route), form_data(route, aspect="E"))

    assert response.status_code == 302


def test_session_ascent_list_links_to_the_route_edit_page(
    signed_in_client: Client, crag: Crag
):
    ascent = climb(make_route(crag))

    html = get(
        signed_in_client,
        f"/sessions/{ascent.session_id}/",  # pyright: ignore[reportAttributeAccessIssue]
    ).content.decode()

    assert url(ascent.route) in html


def test_the_grade_is_chosen_from_the_list_for_its_system(
    signed_in_client: Client, crag: Crag
):
    route = make_route(crag, grade_system="french", grade="6a")

    page = get(signed_in_client, url(route)).content.decode()

    assert '<select name="grade"' in page
    assert '<option value="6a" selected>' in page
    assert '<option value="6a+">' in page
    assert page.count('hx-get="/grades/options/"') == 2


def test_an_unrelated_save_failure_is_not_reported_as_a_duplicate_name(
    signed_in_client: Client, crag: Crag, monkeypatch: pytest.MonkeyPatch
):
    def fail(self, *args, **kwargs):
        raise IntegrityError("some other constraint")

    route = make_route(crag)
    monkeypatch.setattr(OutdoorRoute, "save", fail)

    with pytest.raises(IntegrityError, match="some other constraint"):
        post(signed_in_client, url(route), form_data(route))
