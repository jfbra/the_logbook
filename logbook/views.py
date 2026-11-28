from django.db import IntegrityError
from django.db.models import Count, ProtectedError, prefetch_related_objects
from django.http import HttpRequest, HttpResponse
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .forms import (
    AscentEditForm,
    AscentForm,
    CragForm,
    GymForm,
    PlaceForm,
    RouteEditForm,
    SessionForm,
    grade_choices,
    result_choices,
    route_by_id,
    routes_at,
)
from .models import Crag, Gym, IndoorAscent, IndoorRoute, Place, Session
from .weekly import weekly_totals


def session_list(request: HttpRequest) -> HttpResponse:
    totals = weekly_totals()
    context = {
        "sessions": Session.objects.annotate(ascent_count=Count("ascents"))
        .prefetch_related("ascents__route__gym")
        .order_by("-date", "-id"),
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
    prefetch_related_objects([session], "ascents__route__gym")
    return {"session": session, "form": form or AscentForm(session=session)}


def session_detail(request: HttpRequest, pk: int) -> HttpResponse:
    session = get_object_or_404(Session, pk=pk)
    return render(
        request, "logbook/session_detail.html", _ascent_context(session, None)
    )


@require_POST
def ascent_create(request: HttpRequest, pk: int) -> HttpResponse:
    session = get_object_or_404(Session, pk=pk)
    form = AscentForm(request.POST, session=session)
    if form.is_valid():
        form.save()
        form = None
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
    prefetch_related_objects([session], "ascents__route__gym")
    context = {"session": session, "ascent_count": session.ascents.count()}  # pyright: ignore[reportAttributeAccessIssue]
    return render(request, "logbook/session_confirm_delete.html", context)


def route_search(request: HttpRequest, pk: int) -> HttpResponse:
    """Candidate Routes at the named Gym, with grade, colour, set date, last result."""
    session = get_object_or_404(Session, pk=pk)
    gym = request.GET.get("gym", "").strip()
    query = request.GET.get("name", "").strip()
    candidates: list[tuple[IndoorRoute, IndoorAscent | None]] = []
    if gym and query:
        for route in routes_at(gym, query)[:10]:
            last = route.ascents.order_by("-date", "-created_at", "-id").first()  # pyright: ignore[reportAttributeAccessIssue]
            candidates.append((route, last))
    context = {"session": session, "candidates": candidates, "query": query}
    return render(request, "logbook/_route_matches.html", context)


def ascent_form(request: HttpRequest, pk: int) -> HttpResponse:
    """The quick-add section with an existing Route chosen (or cleared)."""
    session = get_object_or_404(Session, pk=pk)
    route = route_by_id(request.GET.get("route"))
    date = request.GET.get("date", "")
    form = AscentForm(session=session, route=route, date=date)
    return render(request, "logbook/_ascents.html", _ascent_context(session, form))


def ascent_edit(request: HttpRequest, pk: int) -> HttpResponse:
    ascent = get_object_or_404(
        IndoorAscent.objects.select_related("session", "route__gym"), pk=pk
    )
    form = AscentEditForm(
        request.POST if request.method == "POST" else None, instance=ascent
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("session_detail", pk=ascent.session_id)  # pyright: ignore[reportAttributeAccessIssue]
    return render(request, "logbook/ascent_form.html", {"form": form, "ascent": ascent})


def ascent_delete(request: HttpRequest, pk: int) -> HttpResponse:
    ascent = get_object_or_404(
        IndoorAscent.objects.select_related("session", "route__gym"), pk=pk
    )
    if request.method == "POST":
        ascent.delete()
        return redirect("session_detail", pk=ascent.session_id)  # pyright: ignore[reportAttributeAccessIssue]
    return render(request, "logbook/ascent_confirm_delete.html", {"ascent": ascent})


def route_edit(request: HttpRequest, pk: int) -> HttpResponse:
    route = get_object_or_404(IndoorRoute.objects.select_related("gym"), pk=pk)
    form = RouteEditForm(request.POST or None, instance=route)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("gym_list")
    return render(request, "logbook/route_form.html", {"form": form, "route": route})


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
    choices = result_choices(request.GET.get("discipline", ""))
    context = {"choices": choices, "selected": request.GET.get("result", "")}
    return render(request, "logbook/_options.html", context)
