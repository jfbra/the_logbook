from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, prefetch_related_objects
from django.http import HttpRequest, HttpResponse
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .forms import (
    AscentEditForm,
    CragForm,
    GymForm,
    IndoorRouteEditForm,
    OutdoorAscentEditForm,
    OutdoorRouteEditForm,
    PlaceForm,
    RouteEditForm,
    SessionForm,
    ascent_form_class,
    default_kind,
    grade_choices,
    result_choices,
    route_by_id,
    routes_at,
)
from .models import (
    Ascent,
    Crag,
    Gym,
    IndoorAscent,
    OutdoorAscent,
    Place,
    Session,
)
from .weekly import weekly_totals


def session_list(request: HttpRequest) -> HttpResponse:
    totals = weekly_totals()
    context = {
        "sessions": Session.objects.prefetch_related(*Session.ASCENT_PREFETCH).order_by(
            "-date", "-id"
        ),
        "this_week_minutes": totals.this_week,
        "last_week_minutes": totals.last_week,
    }
    return render(request, "logbook/session_list.html", context)


def _session_form_view(
    request: HttpRequest, title: str, session: Session | None = None
) -> HttpResponse:
    form = SessionForm(request.POST or None, instance=session)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("session_list")
    context = {"form": form, "title": title, "session": session}
    return render(request, "logbook/session_form.html", context)


def _ascent_context(session: Session, form) -> dict:
    # Called after any save, so the prefetched Ascents include a new one.
    prefetch_related_objects([session], *Session.ASCENT_PREFETCH)
    if form is None:
        form = ascent_form_class(default_kind(session))(session=session)
    return {"session": session, "form": form}


def session_detail(request: HttpRequest, pk: int) -> HttpResponse:
    session = get_object_or_404(Session, pk=pk)
    return render(
        request, "logbook/session_detail.html", _ascent_context(session, None)
    )


@require_POST
def ascent_create(request: HttpRequest, pk: int) -> HttpResponse:
    session = get_object_or_404(Session, pk=pk)
    form_class = ascent_form_class(request.POST.get("kind", ""))
    form = form_class(request.POST, session=session)
    if form.is_valid():
        try:
            form.save()
            form = None
        except IntegrityError:
            # A concurrent request created the Route; validating again offers it.
            form = form_class(request.POST, session=session)
            if form.is_valid():
                raise
    context = _ascent_context(session, form)
    if request.headers.get("HX-Request"):
        return render(request, "logbook/_ascents.html", context)
    if form is None:
        return redirect("session_detail", pk=pk)
    return render(request, "logbook/session_detail.html", context, status=422)


def session_create(request: HttpRequest) -> HttpResponse:
    return _session_form_view(request, "Log a Session")


def session_edit(request: HttpRequest, pk: int) -> HttpResponse:
    return _session_form_view(
        request, "Edit Session", get_object_or_404(Session, pk=pk)
    )


def session_delete(request: HttpRequest, pk: int) -> HttpResponse:
    session = get_object_or_404(Session, pk=pk)
    if request.method == "POST":
        session.delete()
        return redirect("session_list")
    prefetch_related_objects([session], *Session.ASCENT_PREFETCH)
    context = {"session": session, "ascent_count": len(session.all_ascents)}
    return render(request, "logbook/session_confirm_delete.html", context)


def route_search(request: HttpRequest, pk: int) -> HttpResponse:
    """Candidate Routes at the named Gym or Crag, with the last result of each."""
    session = get_object_or_404(Session, pk=pk)
    form_class = ascent_form_class(request.GET.get("kind", ""))
    place = request.GET.get(form_class.place_model.__name__.lower(), "").strip()
    query = request.GET.get("name", "").strip()
    candidates = []
    if place and query:
        for route in routes_at(form_class.route_model, place, query)[:10]:
            last = route.ascents.order_by("-date", "-created_at", "-id").first()
            candidates.append((route, last))
    context = {
        "session": session,
        "candidates": candidates,
        "query": query,
        "kind": form_class.ascent_model.kind,
        "place_label": form_class.place_model.__name__,
    }
    return render(request, "logbook/_route_matches.html", context)


def ascent_form(request: HttpRequest, pk: int) -> HttpResponse:
    """The quick-add section for a kind, with an existing Route chosen (or cleared)."""
    session = get_object_or_404(Session, pk=pk)
    form_class = ascent_form_class(request.GET.get("kind", ""))
    route = route_by_id(form_class.route_model, request.GET.get("route"))
    date = request.GET.get("date", "")
    form = form_class(session=session, route=route, date=date)
    return render(request, "logbook/_ascents.html", _ascent_context(session, form))


def _ascent_or_404(ascent_model: type[Ascent], pk: int) -> Ascent:
    ascents = ascent_model.objects.select_related("session", "route")  # pyright: ignore[reportAttributeAccessIssue]
    return get_object_or_404(ascents, pk=pk)


def _ascent_edit_view(
    request: HttpRequest, form_class: type[AscentEditForm], pk: int
) -> HttpResponse:
    ascent = _ascent_or_404(form_class._meta.model, pk)  # pyright: ignore[reportArgumentType]
    form = form_class(
        request.POST if request.method == "POST" else None, instance=ascent
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("session_detail", pk=ascent.session_id)  # pyright: ignore[reportAttributeAccessIssue]
    return render(request, "logbook/ascent_form.html", {"form": form, "ascent": ascent})


def _ascent_delete_view(
    request: HttpRequest, ascent_model: type[Ascent], pk: int
) -> HttpResponse:
    ascent = _ascent_or_404(ascent_model, pk)
    if request.method == "POST":
        ascent.delete()
        return redirect("session_detail", pk=ascent.session_id)  # pyright: ignore[reportAttributeAccessIssue]
    return render(request, "logbook/ascent_confirm_delete.html", {"ascent": ascent})


def ascent_edit(request: HttpRequest, pk: int) -> HttpResponse:
    return _ascent_edit_view(request, AscentEditForm, pk)


def ascent_delete(request: HttpRequest, pk: int) -> HttpResponse:
    return _ascent_delete_view(request, IndoorAscent, pk)


def outdoor_ascent_edit(request: HttpRequest, pk: int) -> HttpResponse:
    return _ascent_edit_view(request, OutdoorAscentEditForm, pk)


def outdoor_ascent_delete(request: HttpRequest, pk: int) -> HttpResponse:
    return _ascent_delete_view(request, OutdoorAscent, pk)


def _route_form_view(
    request: HttpRequest, form_class: type[RouteEditForm], pk: int, list_name: str
) -> HttpResponse:
    route = get_object_or_404(form_class._meta.model, pk=pk)  # pyright: ignore[reportArgumentType]
    form = form_class(request.POST or None, instance=route)
    if request.method == "POST" and form.is_valid():
        try:
            # Its own transaction, so the page can still query after a failure.
            with transaction.atomic():
                form.save()
        except IntegrityError as error:
            if "outdoorroute_name_unique_per_crag" not in str(error):
                raise
            # A concurrent request took the name between validation and save.
            form.add_error(None, "A Route with this name already exists at this Crag.")
        else:
            return redirect(list_name)
    context = {"form": form, "list_url": reverse(list_name)}
    return render(request, "logbook/route_form.html", context)


def route_edit(request: HttpRequest, pk: int) -> HttpResponse:
    return _route_form_view(request, IndoorRouteEditForm, pk, "gym_list")


def outdoor_route_edit(request: HttpRequest, pk: int) -> HttpResponse:
    return _route_form_view(request, OutdoorRouteEditForm, pk, "crag_list")


def gym_list(request: HttpRequest) -> HttpResponse:
    return render(request, "logbook/gym_list.html", {"gyms": Gym.objects.all()})


def _place_form_view(
    request: HttpRequest,
    form_class: type[PlaceForm],
    title: str,
    place: Place | None = None,
) -> HttpResponse:
    kind = form_class._meta.model.__name__.lower()  # pyright: ignore[reportOptionalMemberAccess]
    form = form_class(request.POST or None, instance=place)
    if request.method == "POST" and form.is_valid():
        try:
            form.save()
        except IntegrityError:
            # A concurrent request took the name between validation and save.
            form.add_error("name", f"A {kind.title()} with that name already exists.")
        else:
            return redirect(f"{kind}_list")
    context = {
        "form": form,
        "title": title,
        "list_url": reverse(f"{kind}_list"),
        "delete_url": reverse(f"{kind}_delete", args=[place.pk]) if place else "",
    }
    return render(request, "logbook/place_form.html", context)


def _place_delete_view(request: HttpRequest, place: Place) -> HttpResponse:
    kind = type(place).__name__
    refused = False
    if request.method == "POST":
        try:
            place.delete()
        except ProtectedError:
            refused = True
        else:
            return redirect(f"{kind.lower()}_list")
    context = {
        "place": place,
        "kind": kind,
        "refused": refused,
        "list_url": reverse(f"{kind.lower()}_list"),
    }
    status = 409 if refused else 200
    return render(request, "logbook/place_confirm_delete.html", context, status=status)


def gym_create(request: HttpRequest) -> HttpResponse:
    return _place_form_view(request, GymForm, "Add a Gym")


def gym_edit(request: HttpRequest, pk: int) -> HttpResponse:
    gym = get_object_or_404(Gym, pk=pk)
    return _place_form_view(request, GymForm, "Edit Gym", gym)


def gym_delete(request: HttpRequest, pk: int) -> HttpResponse:
    return _place_delete_view(request, get_object_or_404(Gym, pk=pk))


def crag_list(request: HttpRequest) -> HttpResponse:
    return render(request, "logbook/crag_list.html", {"crags": Crag.objects.all()})


def crag_create(request: HttpRequest) -> HttpResponse:
    return _place_form_view(request, CragForm, "Add a Crag")


def crag_edit(request: HttpRequest, pk: int) -> HttpResponse:
    crag = get_object_or_404(Crag, pk=pk)
    return _place_form_view(request, CragForm, "Edit Crag", crag)


def crag_delete(request: HttpRequest, pk: int) -> HttpResponse:
    return _place_delete_view(request, get_object_or_404(Crag, pk=pk))


def grade_options(request: HttpRequest) -> HttpResponse:
    """The grade <option>s for the chosen Route type and grade system."""
    choices = grade_choices(
        request.GET.get("route_type", ""), request.GET.get("grade_system", "")
    )
    return render(request, "logbook/_options.html", {"choices": choices})


def result_options(request: HttpRequest) -> HttpResponse:
    """The result <option>s for the chosen Discipline."""
    form_class = ascent_form_class(request.GET.get("kind", ""))
    choices = result_choices(request.GET.get("discipline", ""), form_class.ascent_model)
    context = {"choices": choices, "selected": request.GET.get("result", "")}
    return render(request, "logbook/_options.html", context)
