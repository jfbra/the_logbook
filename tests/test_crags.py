import pytest
from django.db.models import ProtectedError
from django.test import Client

from logbook.forms import CragForm
from logbook.models import Crag, Gym

from .helpers import get, post


def test_anonymous_user_cannot_reach_the_crag_pages(db):
    client = Client()

    assert client.get("/crags/").status_code == 302
    assert client.post("/crags/new/", {"name": "Paynes Ford"}).status_code == 302
    assert not Crag.objects.exists()


@pytest.mark.django_db
def test_a_crag_can_be_created_with_only_a_name(signed_in_client: Client):
    response = post(signed_in_client, "/crags/new/", {"name": " Paynes Ford "})

    assert response["Location"] == "/crags/"
    crag = Crag.objects.get()
    assert (crag.name, crag.location, crag.country) == ("Paynes Ford", "", "")
    assert "Paynes Ford" in get(signed_in_client, "/crags/").content.decode()


@pytest.mark.django_db
def test_a_crag_can_be_created_with_every_field(signed_in_client: Client):
    post(
        signed_in_client,
        "/crags/new/",
        {"name": "Paynes Ford", "location": "Golden Bay", "country": "New Zealand"},
    )

    html = get(signed_in_client, "/crags/").content.decode()

    assert "Golden Bay" in html
    assert "New Zealand" in html


@pytest.mark.django_db
def test_a_crag_needs_a_name(signed_in_client: Client):
    response = post(signed_in_client, "/crags/new/", {"name": "   "})

    assert response.status_code == 200
    assert not Crag.objects.exists()


@pytest.mark.django_db
def test_duplicate_names_are_rejected_ignoring_case(signed_in_client: Client):
    Crag.objects.create(name="Wharepapa")

    response = post(signed_in_client, "/crags/new/", {"name": " wHAREPAPA "})

    assert response.status_code == 200
    assert "A Crag called Wharepapa already exists." in response.content.decode()
    assert Crag.objects.count() == 1


@pytest.mark.django_db
def test_a_crag_may_share_its_name_with_a_gym(signed_in_client: Client):
    Gym.objects.create(name="Basecamp")

    assert (
        post(signed_in_client, "/crags/new/", {"name": "Basecamp"}).status_code == 302
    )


@pytest.mark.django_db
def test_the_list_is_ordered_by_name_ignoring_case(signed_in_client: Client):
    for name in ["baring head", "Arapiles", "Castle Hill"]:
        Crag.objects.create(name=name)

    html = get(signed_in_client, "/crags/").content.decode()

    assert (
        html.index("Arapiles") < html.index("baring head") < html.index("Castle Hill")
    )


@pytest.mark.django_db
def test_a_crag_can_be_renamed_and_its_details_edited(signed_in_client: Client):
    crag = Crag.objects.create(name="Paines Ford")
    page = get(signed_in_client, f"/crags/{crag.pk}/edit/").content.decode()
    assert "Paines Ford" in page

    post(
        signed_in_client,
        f"/crags/{crag.pk}/edit/",
        {"name": "Paynes Ford", "location": "Takaka"},
    )

    crag.refresh_from_db()
    assert (crag.name, crag.location) == ("Paynes Ford", "Takaka")


@pytest.mark.django_db
def test_renaming_to_another_crags_name_is_rejected(signed_in_client: Client):
    Crag.objects.create(name="Wharepapa")
    other = Crag.objects.create(name="Froggatt")

    response = post(signed_in_client, f"/crags/{other.pk}/edit/", {"name": "wharepapa"})

    assert response.status_code == 200
    other.refresh_from_db()
    assert other.name == "Froggatt"


@pytest.mark.django_db
def test_a_crag_can_be_deleted_after_confirmation(signed_in_client: Client):
    crag = Crag.objects.create(name="Froggatt")

    page = get(signed_in_client, f"/crags/{crag.pk}/delete/")
    assert page.status_code == 200
    assert Crag.objects.exists()

    response = post(signed_in_client, f"/crags/{crag.pk}/delete/")

    assert response["Location"] == "/crags/"
    assert not Crag.objects.exists()


@pytest.mark.django_db
def test_deleting_a_crag_that_is_in_use_is_refused(
    signed_in_client: Client, monkeypatch: pytest.MonkeyPatch
):
    # Nothing refers to a Crag until outdoor Routes arrive, so stand in for one.
    def in_use(self, *args, **kwargs):
        raise ProtectedError("in use", set())

    monkeypatch.setattr(Crag, "delete", in_use)
    crag = Crag.objects.create(name="Froggatt")

    response = post(signed_in_client, f"/crags/{crag.pk}/delete/")

    assert response.status_code == 409
    assert "has Routes" in response.content.decode()


@pytest.mark.django_db
def test_a_duplicate_that_slips_past_validation_is_rejected_not_a_server_error(
    signed_in_client: Client, monkeypatch: pytest.MonkeyPatch
):
    Crag.objects.create(name="Froggatt")
    monkeypatch.setattr(CragForm, "clean_name", lambda self: self.cleaned_data["name"])

    response = post(signed_in_client, "/crags/new/", {"name": "froggatt"})

    assert response.status_code == 200
    assert Crag.objects.count() == 1


@pytest.mark.django_db
def test_a_missing_crag_is_not_found(signed_in_client: Client):
    assert get(signed_in_client, "/crags/999/edit/").status_code == 404
    assert get(signed_in_client, "/crags/999/delete/").status_code == 404


@pytest.mark.django_db
def test_the_session_list_links_to_the_crags(signed_in_client: Client):
    assert 'href="/crags/"' in get(signed_in_client, "/").content.decode()


def test_naming_a_crag_reuses_an_existing_one_ignoring_case(db):
    first = Crag.objects.named("Froggatt")

    assert Crag.objects.named(" FROGGATT ") == first
    assert Crag.objects.count() == 1
