import datetime
import re

import pytest
from django.test import Client

from logbook.models import IndoorAscent, OutdoorAscent, OutdoorRoute

from .helpers import get, post
from .test_log_ascent import add as add_indoor
from .test_outdoor_ascent import add, options, page
from .test_session_detail import log_session


@pytest.fixture
def trip(signed_in_client: Client) -> int:
    """A Session running 20-22 November."""
    return log_session(signed_in_client, end_date="2026-11-22")


@pytest.fixture
def ascent(signed_in_client: Client, trip: int) -> OutdoorAscent:
    add(
        signed_in_client,
        trip,
        discipline="sport",
        result="dogged",
        rests="2",
        climbed_with="Sam",
        notes="Windy",
    )
    return OutdoorAscent.objects.get()


def edit_url(ascent: OutdoorAscent) -> str:
    return f"/outdoor-ascents/{ascent.pk}/edit/"


def delete_url(ascent: OutdoorAscent) -> str:
    return f"/outdoor-ascents/{ascent.pk}/delete/"


def edit(client: Client, ascent: OutdoorAscent, **fields: str):
    data = {"date": "2026-11-20", "discipline": "sport", "result": "onsight", **fields}
    return post(client, edit_url(ascent), data)


def test_anonymous_user_cannot_edit_or_delete():
    client = Client()

    for path in ["/outdoor-ascents/1/edit/", "/outdoor-ascents/1/delete/"]:
        assert client.get(path)["Location"].startswith("/login/")
        assert client.post(path)["Location"].startswith("/login/")


def test_unknown_ascent_is_not_found(signed_in_client: Client):
    for action in ["edit", "delete"]:
        path = f"/outdoor-ascents/999999/{action}/"
        assert get(signed_in_client, path).status_code == 404


def test_the_session_page_links_to_the_edit_page(
    signed_in_client: Client, trip: int, ascent: OutdoorAscent
):
    assert f'href="{edit_url(ascent)}"' in page(signed_in_client, f"/sessions/{trip}/")


def test_the_edit_page_is_prefilled_and_fixes_the_route(
    signed_in_client: Client, ascent: OutdoorAscent
):
    html = page(signed_in_client, edit_url(ascent))

    for expected in ["Great Slab", "Froggatt", 'value="Sam"', "Windy", 'value="2"']:
        assert expected in html, expected
    assert '<option value="dogged" selected>' in html
    assert 'name="route"' not in html
    assert 'name="name"' not in html
    assert options(html, "discipline") == ["sport", "trad", "second", "top_rope"]
    assert options(html, "result")[:4] == ["onsight", "flash", "redpoint", "pinkpoint"]
    assert 'hx-get="/results/options/?kind=outdoor"' in html
    assert f'href="{delete_url(ascent)}"' in html


def test_every_editable_field_can_change(
    signed_in_client: Client, trip: int, ascent: OutdoorAscent
):
    response = edit(
        signed_in_client,
        ascent,
        date="2026-11-22",
        discipline="second",
        result="clean",
        climbed_with="Alex",
        notes="Calm",
    )

    assert response["Location"] == f"/sessions/{trip}/"
    ascent.refresh_from_db()
    assert ascent.date == datetime.date(2026, 11, 22)
    assert (ascent.discipline, ascent.result, ascent.rests) == ("second", "clean", None)
    assert (ascent.climbed_with, ascent.notes) == ("Alex", "Calm")


def test_the_route_cannot_be_changed(
    signed_in_client: Client, trip: int, ascent: OutdoorAscent
):
    add(signed_in_client, trip, name="Other")
    other = OutdoorRoute.objects.get(name="Other")

    edit(signed_in_client, ascent, route=str(other.pk))

    ascent.refresh_from_db()
    assert ascent.route.name == "Great Slab"


@pytest.mark.parametrize(
    "bad",
    [
        {"discipline": "boulder"},
        {"discipline": "second", "result": "redpoint"},
        {"result": "repeat"},
        {"result": "dogged", "rests": "0"},
        {"date": "2026-11-23"},
        {"date": ""},
    ],
)
def test_edits_are_validated_like_adding(
    signed_in_client: Client, ascent: OutdoorAscent, bad: dict[str, str]
):
    before = OutdoorAscent.objects.values().get()

    response = edit(signed_in_client, ascent, **bad)

    assert response.status_code == 200
    assert "errorlist" in response.content.decode()
    assert OutdoorAscent.objects.values().get() == before


def test_delete_asks_first_then_removes_the_ascent_and_keeps_the_route(
    signed_in_client: Client, trip: int, ascent: OutdoorAscent
):
    confirm = page(signed_in_client, delete_url(ascent))
    assert "Great Slab" in confirm and "Froggatt" in confirm
    assert OutdoorAscent.objects.exists()

    response = post(signed_in_client, delete_url(ascent))

    assert response["Location"] == f"/sessions/{trip}/"
    assert not OutdoorAscent.objects.exists()
    assert OutdoorRoute.objects.count() == 1


def mixed_session(client: Client, pk: int) -> None:
    add_indoor(client, pk, gym="Zenith", name="Plastic", date="2026-11-21")
    add_indoor(client, pk, gym="apex", name="Resin", date="2026-11-20")
    add(client, pk, crag="Stanage", name="Gritstone", date="2026-11-22")
    add(client, pk, crag="baildon", name="Boulderfield", date="2026-11-20")
    add(client, pk, crag="Stanage", name="Second", date="2026-11-22")


def test_one_session_holds_both_kinds_listed_in_date_order(
    signed_in_client: Client, trip: int
):
    mixed_session(signed_in_client, trip)

    html = page(signed_in_client, f"/sessions/{trip}/")
    listed = html[html.index("<ul>") : html.index("</ul>")]

    names = re.findall(r">(Plastic|Resin|Gritstone|Boulderfield|Second)</a>", listed)
    assert names == ["Resin", "Boulderfield", "Plastic", "Gritstone", "Second"]
    assert (IndoorAscent.objects.count(), OutdoorAscent.objects.count()) == (2, 3)


def test_the_page_list_and_delete_page_show_each_place_once(
    signed_in_client: Client, trip: int
):
    mixed_session(signed_in_client, trip)

    detail = page(signed_in_client, f"/sessions/{trip}/")
    listing = page(signed_in_client, "/")
    confirm = page(signed_in_client, f"/sessions/{trip}/delete/")

    assert "Gyms: apex, Zenith" in detail
    assert "Crags: baildon, Stanage" in detail
    assert '<td data-label="Gyms">apex, Zenith</td>' in listing
    assert '<td data-label="Crags">baildon, Stanage</td>' in listing
    assert "apex, Zenith" in confirm and "baildon, Stanage" in confirm


def test_an_indoor_only_session_shows_no_crags(signed_in_client: Client, trip: int):
    add_indoor(signed_in_client, trip, gym="Zenith")

    assert "Crags:" not in page(signed_in_client, f"/sessions/{trip}/")
    assert '<td data-label="Crags"></td>' in page(signed_in_client, "/")


def test_deleting_a_mixed_session_removes_both_kinds_and_keeps_routes(
    signed_in_client: Client, trip: int
):
    mixed_session(signed_in_client, trip)

    assert get(signed_in_client, f"/sessions/{trip}/delete/").status_code == 200
    post(signed_in_client, f"/sessions/{trip}/delete/")

    assert not IndoorAscent.objects.exists()
    assert not OutdoorAscent.objects.exists()
    assert OutdoorRoute.objects.count() == 3
