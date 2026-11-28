import datetime
from typing import ClassVar

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import QuerySet, Value
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils import timezone

from .grades import GRADES_BY_SYSTEM
from .models import (
    DEFAULT_GRADE_SYSTEM,
    INDOOR_ROUTE_TYPE_CHOICES,
    OUTDOOR_ROUTE_TYPE_CHOICES,
    Ascent,
    Crag,
    Discipline,
    GradeSystem,
    Gym,
    IndoorAscent,
    IndoorRoute,
    OutdoorAscent,
    OutdoorRoute,
    Place,
    Result,
    Route,
    RouteType,
    Session,
)


def date_input(**attrs: str) -> forms.DateInput:
    return forms.DateInput(attrs={"type": "date", **attrs}, format="%Y-%m-%d")


def parse_day(raw: str) -> datetime.date | None:
    """The ISO date in `raw`, or None for a missing or malformed one."""
    try:
        return datetime.date.fromisoformat(raw)
    except ValueError:
        return None


class SessionForm(forms.ModelForm):
    class Meta:
        model = Session
        fields = ["date", "end_date", "duration_minutes", "effort", "notes"]
        widgets = {"date": date_input(), "end_date": date_input()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date"].initial = timezone.localdate

    def clean(self):
        cleaned = super().clean()
        self.instance.skip_date_checks = bool({"date", "end_date"} & set(self.errors))
        return cleaned


def routes_at(route_model: type[Route], place_name: str, query: str = "") -> QuerySet:
    """Routes at the named Gym or Crag (ignoring case), name matched ignoring case."""
    place = "gym" if route_model is IndoorRoute else "crag"
    return (
        route_model.objects.filter(  # pyright: ignore[reportAttributeAccessIssue]
            **{f"{place}__name__iexact": place_name.strip()},
            name__icontains=query.strip(),
        )
        .select_related(place)
        .order_by(Lower("name"), "pk")
    )


def route_by_id(route_model: type[Route], raw: object) -> Route | None:
    """The Route with this id, or None for a missing or malformed id."""
    text = str(raw or "")
    if not (text.isascii() and text.isdigit()):
        return None
    return route_model.objects.filter(pk=int(text)).first()  # pyright: ignore[reportAttributeAccessIssue]


def grade_choices(
    route_type: str = "", grade_system: str = ""
) -> list[tuple[str, str]]:
    """Grades for the chosen system, or the type's default system, else V."""
    system = grade_system or DEFAULT_GRADE_SYSTEM.get(route_type, GradeSystem.V)  # pyright: ignore[reportArgumentType, reportCallIssue]
    grades = GRADES_BY_SYSTEM.get(str(system), [])
    return [("", "---------"), *((g, g) for g in grades)]


def result_choices(
    discipline: str = "", ascent_model: type[Ascent] = IndoorAscent
) -> list[tuple[str, str]]:
    """The Results that suit a Discipline (none for an unknown one)."""
    try:
        allowed = ascent_model.results_by_discipline[Discipline(discipline)]
    except KeyError, ValueError:
        return []
    return [(r.value, str(r.label)) for r in allowed]


def refetch_grades(form: forms.BaseForm) -> None:
    """Re-fetch the grade options when the Route type or grade system changes."""
    for trigger in ("route_type", "grade_system"):
        form.fields[trigger].widget.attrs.update(
            {
                "hx-get": reverse("grade_options"),
                "hx-trigger": "change",
                "hx-target": "#id_grade",
                "hx-swap": "innerHTML",
                "hx-include": "#id_route_type, #id_grade_system",
            }
        )


def narrow_results(
    form: forms.BaseForm, discipline: str, ascent_model: type[Ascent]
) -> None:
    """Offer only the Results for the Discipline, and re-fetch them when it changes.

    Only the rendered options are narrowed; validation still sees every Result so
    that a mismatch gets the model's explanatory error.
    """
    choices = dict(form.fields["discipline"].choices)  # pyright: ignore[reportAttributeAccessIssue]
    if discipline not in choices:
        discipline = next(iter(choices), "")
    shown = result_choices(discipline, ascent_model)
    current = form.initial.get("result") if not form.is_bound else None
    if current and current not in dict(shown):
        # Never silently replace a stored value that no longer fits.
        shown.append((current, str(dict(Result.choices).get(current, current))))
    form.fields["result"].widget.choices = shown  # pyright: ignore[reportAttributeAccessIssue]
    url = reverse("result_options")
    if ascent_model.kind != IndoorAscent.kind:
        url += f"?kind={ascent_model.kind}"
    form.fields["discipline"].widget.attrs.update(
        {
            "hx-get": url,
            "hx-trigger": "change",
            "hx-target": "#id_result",
            "hx-swap": "innerHTML",
            "hx-include": "#id_discipline, #id_result",
        }
    )


def discipline_choices(disciplines) -> list[tuple[str, str]]:
    return [(d.value, str(d.label)) for d in disciplines]


class AscentForm(forms.Form):
    """Quick-add: logs an Ascent of a chosen Route, or of a new one.

    A new Route needs a place name (the Gym or Crag, created if unknown), a name, a
    type and a grade. Subclasses say which kind of place, Route and Ascent they are.
    """

    place_model: ClassVar[type[Place]]
    route_model: ClassVar[type[Route]]
    ascent_model: ClassVar[type[Ascent]]
    route_type_choices: ClassVar[list[tuple[str, str]]]
    # Extra Ascent fields beyond the shared ones.
    extra_ascent_fields: ClassVar[tuple[str, ...]] = ()

    route = forms.IntegerField(required=False, widget=forms.HiddenInput)
    name = forms.CharField(max_length=200, required=False, label="Route name")
    route_type = forms.ChoiceField(required=False, label="Type")
    grade = forms.ChoiceField(required=False)
    grade_system = forms.ChoiceField(
        choices=[("", "Default for type"), *GradeSystem.choices], required=False
    )
    date = forms.DateField(required=False)
    discipline = forms.ChoiceField()
    result = forms.ChoiceField(choices=Result.choices)
    rests = forms.IntegerField(min_value=1, required=False)
    notes = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False)

    def __init__(
        self,
        *args,
        session: Session,
        route: Route | None = None,
        date: str = "",
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.session = session
        self.kind = self.ascent_model.kind
        self.place_name = self.place_model.__name__.lower()
        self.place_label = self.place_model.__name__
        self.fields[self.place_name] = forms.CharField(
            max_length=200, required=False, label=self.place_label
        )
        self.fields["route_type"].choices = self.route_type_choices  # pyright: ignore[reportAttributeAccessIssue]
        every = {
            d: None
            for allowed in self.ascent_model.disciplines_by_route_type.values()
            for d in allowed
        }
        self.fields["discipline"].choices = discipline_choices(  # pyright: ignore[reportAttributeAccessIssue]
            d for d in Discipline if d in every
        )
        self.fields["date"].widget = date_input(
            min=session.date.isoformat(), max=session.last_date.isoformat()
        )
        # A date typed before the Route was chosen (or changed) is kept.
        self.fields["date"].initial = parse_day(date) or session.date
        search = {
            "autocomplete": "off",
            "hx-get": reverse("route_search", args=[session.pk]),
            "hx-trigger": "input changed delay:250ms",
            "hx-target": "#route-matches",
            # Keep the container: the form's own outerHTML swap is inherited.
            "hx-swap": "innerHTML",
            "hx-include": f"#id_kind, #id_{self.place_name}, #id_name",
        }
        self.fields["name"].widget.attrs.update(search)
        self.fields[self.place_name].widget.attrs.update(search)
        self.fields["grade"].choices = grade_choices(  # pyright: ignore[reportAttributeAccessIssue]
            self.data.get("route_type", "") if self.is_bound else "",
            self.data.get("grade_system", "") if self.is_bound else "",
        )
        refetch_grades(self)
        self.chosen: Route | None = None
        chosen = route or self._route_from_data()
        if chosen:
            self._choose(chosen)
        if not self.is_bound:
            self._set_blank_defaults()
            self._default_to_last_ascent()
        self._narrow()

    @property
    def place_field(self) -> forms.BoundField:
        return self[self.place_name]

    def _choose(self, route: Route) -> None:
        """Log against this existing Route."""
        self.chosen = route
        # The chosen Route already has its grade; ignore any stale posted value.
        self.fields["grade"] = forms.CharField(required=False)
        self.fields["route"].initial = route.pk
        allowed = self.ascent_model.disciplines_by_route_type[
            RouteType(route.route_type)
        ]
        self.fields["discipline"].choices = discipline_choices(allowed)  # pyright: ignore[reportAttributeAccessIssue]

    def _set_blank_defaults(self) -> None:
        """Starting values for when there is no earlier Ascent of this kind."""

    def _default_to_last_ascent(self) -> None:
        """Start from the last Ascent of this kind, preferring this Session's."""
        entered = self.ascent_model.objects.order_by("created_at", "id")  # pyright: ignore[reportAttributeAccessIssue]
        last = entered.filter(session=self.session).last() or entered.last()
        if not last:
            return
        if last.discipline in dict(self.fields["discipline"].choices):  # pyright: ignore[reportAttributeAccessIssue]
            self.fields["discipline"].initial = last.discipline
        if not self.chosen:
            self.fields[self.place_name].initial = last.route.place.name  # pyright: ignore[reportAttributeAccessIssue]
            self.fields["route_type"].initial = last.route.route_type  # pyright: ignore[reportAttributeAccessIssue]
            self.fields["grade"].choices = grade_choices(last.route.route_type)  # pyright: ignore[reportAttributeAccessIssue]

    def _narrow(self) -> None:
        shown = (
            self.data.get("discipline", "")
            if self.is_bound
            else self.fields["discipline"].initial or ""
        )
        narrow_results(self, shown, self.ascent_model)

    def _route_from_data(self) -> Route | None:
        if not self.is_bound:
            return None
        return route_by_id(self.route_model, self.data.get("route"))

    def existing_route(self, place_name: str, name: str) -> Route | None:
        """A Route that a new one of this name would duplicate, if names are unique."""
        return None

    def _offer_existing(self, route: Route) -> None:
        """Refuse a duplicate Route, choosing the existing one for a second try."""
        data = self.data.copy()  # pyright: ignore[reportAttributeAccessIssue]
        data["route"] = str(route.pk)
        self._choose(route)
        message = (
            f"{route.name} ({route.grade}) already exists at {route.place}. "  # pyright: ignore[reportAttributeAccessIssue]
            "It is now chosen: check the Ascent and add it again."
        )
        choices = self.fields["discipline"].choices  # pyright: ignore[reportAttributeAccessIssue]
        if data.get("discipline") not in dict(choices):
            self.fields["discipline"].choices = [("", "---------"), *choices]  # pyright: ignore[reportAttributeAccessIssue]
            data["discipline"] = data["result"] = ""
            message += " Choose the Discipline and Result again."
        self.data = data
        self._narrow()
        self.add_error(None, message)

    def _new_route(self, cleaned: dict) -> Route | None:
        """The unsaved Route described by the form, or None after adding errors."""
        place_name = cleaned[self.place_name].strip()
        name = cleaned["name"].strip()
        if not place_name:
            self.add_error(self.place_name, f"{self.place_label} is required.")
        if not name:
            self.add_error("name", "Route name is required.")
        if not cleaned["route_type"]:
            self.add_error("route_type", "Choose a Route type.")
        if self.errors:
            return None
        duplicate = self.existing_route(place_name, name)
        if duplicate:
            self._offer_existing(duplicate)
            return None
        place = self.place_model.objects.filter(name__iexact=place_name).first()  # pyright: ignore[reportAttributeAccessIssue]
        route = self.route_model(
            name=name,
            grade=cleaned["grade"],
            grade_system=cleaned["grade_system"],
            route_type=cleaned["route_type"],
            **{self.place_name: place or self.place_model(name=place_name)},
        )
        try:
            route.clean()
        except ValidationError as error:
            self._add_model_errors(error)
            return None
        return route

    def _add_model_errors(self, error: ValidationError) -> None:
        for field, messages in error.message_dict.items():
            self.add_error(field if field in self.fields else None, messages)

    def clean(self):
        cleaned = super().clean() or {}
        if self.errors:
            return cleaned
        route = self.chosen or self._new_route(cleaned)
        if route is None:
            return cleaned
        self._route = route
        self._ascent = self.ascent_model(
            session=self.session,
            route=route,
            **{
                field: cleaned[field]
                for field in (
                    "date",
                    "discipline",
                    "result",
                    "rests",
                    "notes",
                    *self.extra_ascent_fields,
                )
            },
        )
        try:
            self._ascent.clean()
        except ValidationError as error:
            self._add_model_errors(error)
        return cleaned

    def save(self) -> Ascent:
        with transaction.atomic():
            if self._route.pk is None:
                place = self._route.place  # pyright: ignore[reportAttributeAccessIssue]
                if place.pk is None:
                    place = self.place_model.objects.named(place.name)  # pyright: ignore[reportAttributeAccessIssue]
                    setattr(self._route, self.place_name, place)
                self._route.save()
            self._ascent.route = self._route  # pyright: ignore[reportAttributeAccessIssue]
            self._ascent.save()
        return self._ascent


class IndoorAscentForm(AscentForm):
    """Names are not unique within a Gym, so a new Route is never matched to an
    existing one by name: the athlete picks a search match instead."""

    place_model = Gym
    route_model = IndoorRoute
    ascent_model = IndoorAscent
    route_type_choices = INDOOR_ROUTE_TYPE_CHOICES


class OutdoorAscentForm(AscentForm):
    """A Route name is unique within its Crag, so a repeat means that Route."""

    place_model = Crag
    route_model = OutdoorRoute
    ascent_model = OutdoorAscent
    route_type_choices = OUTDOOR_ROUTE_TYPE_CHOICES
    extra_ascent_fields = ("climbed_with",)

    climbed_with = forms.CharField(max_length=200, required=False)

    def _set_blank_defaults(self) -> None:
        """Make the Discipline and grades match the Route type first shown."""
        if self.chosen:
            return
        route_type = RouteType(self.route_type_choices[0][0])
        allowed = self.ascent_model.disciplines_by_route_type[route_type]
        self.fields["discipline"].initial = allowed[0]
        self.fields["grade"].choices = grade_choices(route_type)  # pyright: ignore[reportAttributeAccessIssue]

    def existing_route(self, place_name: str, name: str) -> Route | None:
        return (
            OutdoorRoute.objects.alias(key=Lower("name"))
            .filter(crag__name__iexact=place_name, key=Lower(Value(name)))
            .select_related("crag")
            .first()
        )


ASCENT_FORMS: dict[str, type[AscentForm]] = {
    form.ascent_model.kind: form for form in (IndoorAscentForm, OutdoorAscentForm)
}


def ascent_form_class(kind: str) -> type[AscentForm]:
    """The quick-add form for a kind of Ascent; indoor unless told otherwise."""
    return ASCENT_FORMS.get(kind, IndoorAscentForm)


def default_kind(session: Session) -> str:
    """The kind last logged, preferring this Session's; indoor when there is none."""
    for scope in ({"session": session}, {}):
        latest = [
            ascent
            for form in ASCENT_FORMS.values()
            if (
                ascent := form.ascent_model.objects.filter(**scope)  # pyright: ignore[reportAttributeAccessIssue]
                .order_by("created_at", "id")
                .last()
            )
        ]
        if latest:
            return max(latest, key=lambda ascent: ascent.created_at).kind
    return IndoorAscent.kind


class AscentEditForm(forms.ModelForm):
    """Edit an existing Ascent; validates exactly like adding (Ascent.clean)."""

    class Meta:
        model = IndoorAscent
        fields = ["date", "discipline", "result", "rests", "notes"]
        widgets = {
            "date": date_input(),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        allowed = self.instance.disciplines_by_route_type[
            RouteType(self.instance.route.route_type)
        ]
        self.fields["discipline"].choices = discipline_choices(allowed)  # pyright: ignore[reportAttributeAccessIssue]
        # Blank would silently reset the date to the Session's start.
        self.fields["date"].required = True
        self.fields["date"].widget.attrs.update(
            min=self.instance.session.date.isoformat(),
            max=self.instance.session.last_date.isoformat(),
        )
        self.fields["rests"].widget.attrs["min"] = 1
        narrow_results(
            self,
            self.data.get("discipline", "")
            if self.is_bound
            else self.instance.discipline,
            type(self.instance),
        )


class OutdoorAscentEditForm(AscentEditForm):
    class Meta(AscentEditForm.Meta):
        model = OutdoorAscent
        fields = ["date", "discipline", "result", "rests", "climbed_with", "notes"]


class RouteEditForm(forms.ModelForm):
    """Edit every attribute of a Route, including moving it to another place.

    Validates through the model's `clean`; the type is locked once it has Ascents.
    """

    # The fields every kind of Route has, in the order shown after the place.
    SHARED_FIELDS: ClassVar = [
        "route_type",
        "grade_system",
        "grade",
        "stars",
        "length_m",
        "description",
        "style",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.locked = bool(self.instance.pk) and self.instance.ascents.exists()  # pyright: ignore[reportAttributeAccessIssue]
        if self.locked:
            # Offer only the current type; validation still explains a change.
            field = self.fields["route_type"]
            current = (
                self.instance.route_type,
                self.instance.get_route_type_display(),  # pyright: ignore[reportAttributeAccessIssue]
            )
            field.widget.choices = [current]  # pyright: ignore[reportAttributeAccessIssue]
            field.help_text = "Locked because this Route has Ascents."
        self._saved_type = self.instance.route_type
        # Offer the system's grades; the model still validates what is posted.
        shown = self.data if self.is_bound else self.initial
        self.fields["grade"].widget = forms.Select(
            choices=grade_choices(
                shown.get("route_type", ""), shown.get("grade_system", "")
            )
        )
        refetch_grades(self)

    def clean_route_type(self) -> str:
        route_type = self.cleaned_data["route_type"]
        if self.locked and route_type != self._saved_type:
            raise ValidationError(
                "The Route type cannot be changed because this Route has Ascents."
            )
        return route_type


class IndoorRouteEditForm(RouteEditForm):
    class Meta:
        model = IndoorRoute
        fields = [
            "name",
            "gym",
            *RouteEditForm.SHARED_FIELDS,
            "setter",
            "hold_colour",
            "date_set",
            "rope_number",
            "bolts",
            "area",
        ]
        widgets = {
            "date_set": date_input(),
            "description": forms.Textarea(attrs={"rows": 3}),
        }


class OutdoorRouteEditForm(RouteEditForm):
    class Meta:
        model = OutdoorRoute
        fields = [
            "name",
            "crag",
            *RouteEditForm.SHARED_FIELDS,
            "first_ascensionist",
            "first_ascent_date",
            "aspect",
            "bolts",
        ]
        widgets = {
            "first_ascent_date": date_input(),
            "description": forms.Textarea(attrs={"rows": 3}),
        }
        help_texts = {
            "first_ascent_date": "If only the year is known, use 1 January.",
        }


class PlaceForm(forms.ModelForm):
    """Names are unique among places of the same kind, ignoring case."""

    def clean_name(self) -> str:
        name = self.cleaned_data["name"].strip()
        model = self._meta.model
        clash = model.objects.filter(name__iexact=name).exclude(pk=self.instance.pk)  # pyright: ignore[reportAttributeAccessIssue, reportOptionalMemberAccess]
        if clash.exists():
            raise ValidationError(
                f"A {model.__name__} called {clash.first()} already exists."  # pyright: ignore[reportOptionalMemberAccess]
            )
        return name


class GymForm(PlaceForm):
    class Meta:
        model = Gym
        fields = ["name", "city", "country", "website"]


class CragForm(PlaceForm):
    class Meta:
        model = Crag
        fields = ["name", "location", "country"]
