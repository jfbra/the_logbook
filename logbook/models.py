import datetime
from typing import ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import IntegrityError, models, transaction
from django.db.models.functions import Lower
from django.urls import reverse

from .grades import GRADES_BY_SYSTEM


class ActivityType(models.TextChoices):
    """Fixed, code-defined list. No field uses it until Activities are recorded."""

    CLIMBING = "climbing", "Climbing"
    HIKING = "hiking", "Hiking"
    MOUNTAINEERING = "mountaineering", "Mountaineering"
    RUNNING = "running", "Running"
    WALKING = "walking", "Walking"


def _distinct_places(ascents) -> list:
    """The places of these Ascents' Routes, once each, ordered by name.

    Prefetch `Session.ASCENT_PREFETCH` before reading this for many Sessions.
    """
    places = {ascent.route.place for ascent in ascents}
    return sorted(places, key=lambda place: place.name.lower())


class Session(models.Model):
    """One bout of training over one or more days, made of what is recorded on it."""

    date = models.DateField("start date")
    end_date = models.DateField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    effort = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    notes = models.TextField(blank=True)

    # Set by the form when a date was rejected: the instance then still holds the
    # old value, which must not be compared with the new one.
    skip_date_checks = False

    # What `all_ascents` reads; prefetch it before reading many Sessions.
    ASCENT_PREFETCH: ClassVar = (
        "ascents__route__gym",
        "outdoor_ascents__route__crag",
    )

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self) -> str:
        if self.end_date and self.end_date != self.date:
            return f"{self.date} to {self.end_date}"
        return str(self.date)

    @property
    def last_date(self) -> datetime.date:
        return self.end_date or self.date

    @property
    def all_ascents(self) -> list["Ascent"]:
        """Indoor and outdoor Ascents together, in date then entry order."""
        ascents = [*self.ascents.all(), *self.outdoor_ascents.all()]  # pyright: ignore[reportAttributeAccessIssue]
        return sorted(ascents, key=lambda a: (a.date, a.created_at, a.pk))

    @property
    def gyms(self) -> list["Gym"]:
        """The distinct Gyms of this Session's Ascents, by name."""
        return _distinct_places(self.ascents.all())  # pyright: ignore[reportAttributeAccessIssue]

    @property
    def crags(self) -> list["Crag"]:
        """The distinct Crags of this Session's Ascents, by name."""
        return _distinct_places(self.outdoor_ascents.all())  # pyright: ignore[reportAttributeAccessIssue]

    def clean(self) -> None:
        if self.skip_date_checks or self.date is None:
            return  # The field's own error covers this.
        if self.end_date and self.end_date < self.date:
            raise ValidationError(
                {"end_date": "The end date cannot be before the start date."}
            )
        if self.pk:
            dates = (self.date, self.last_date)
            outside = sum(
                ascents.exclude(date__range=dates).count()
                for ascents in (self.ascents, self.outdoor_ascents)  # pyright: ignore[reportAttributeAccessIssue]
            )
            if outside:
                raise ValidationError(
                    f"{outside} Ascent{'s' if outside != 1 else ''} would fall "
                    "outside these dates. To move Ascents, first widen the dates "
                    "to cover both the old and new days, change each Ascent's date, "
                    "then narrow them. Otherwise delete those Ascents."
                )


class PlaceManager[P: "Place"](models.Manager[P]):
    def named(self, name: str) -> P:
        """The place with this name (ignoring case), created if it does not exist."""
        name = name.strip()
        existing = self.filter(name__iexact=name).first()
        if existing:
            return existing
        try:
            with transaction.atomic():
                return self.create(name=name)
        except IntegrityError:
            # A concurrent request created it first.
            return self.get(name__iexact=name)


class Place(models.Model):
    """Somewhere Routes are (abstract). Created by name alone; the rest follows."""

    name = models.CharField(max_length=200)
    country = models.CharField(max_length=100, blank=True)

    class Meta:
        abstract = True
        ordering = [Lower("name"), "id"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"), name="%(class)s_name_unique_ignoring_case"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Gym(Place):
    """An indoor climbing venue that holds Indoor Routes."""

    # Declared per model so that queries are typed as this kind of place.
    objects: ClassVar[PlaceManager["Gym"]] = PlaceManager()

    city = models.CharField(max_length=100, blank=True)
    website = models.URLField(blank=True)


class Crag(Place):
    """An outdoor climbing area that holds Outdoor Routes."""

    objects: ClassVar[PlaceManager["Crag"]] = PlaceManager()

    location = models.CharField(max_length=200, blank=True)


class RouteType(models.TextChoices):
    TOP_ROPE = "top_rope", "Top-rope"
    SPORT = "sport", "Sport"
    TRAD = "trad", "Trad"
    BOULDER = "boulder", "Boulder"


def _route_type_choices(*types: RouteType) -> list[tuple[str, str]]:
    return [(t.value, str(t.label)) for t in types]


INDOOR_ROUTE_TYPE_CHOICES = _route_type_choices(
    RouteType.TOP_ROPE, RouteType.SPORT, RouteType.BOULDER
)
OUTDOOR_ROUTE_TYPE_CHOICES = _route_type_choices(
    RouteType.SPORT, RouteType.TRAD, RouteType.BOULDER
)


class GradeSystem(models.TextChoices):
    EWBANK = "ewbank", "Ewbank"
    V = "v", "V"
    FONT = "font", "Font"
    FRENCH = "french", "French"


DEFAULT_GRADE_SYSTEM = {
    RouteType.BOULDER: GradeSystem.V,
    RouteType.TOP_ROPE: GradeSystem.EWBANK,
    RouteType.SPORT: GradeSystem.EWBANK,
    RouteType.TRAD: GradeSystem.EWBANK,
}


class Discipline(models.TextChoices):
    BOULDER = "boulder", "Boulder"
    TOP_ROPE = "top_rope", "Top-rope"
    SPORT = "sport", "Sport"
    TRAD = "trad", "Trad"
    SECOND = "second", "Second"


class Result(models.TextChoices):
    ONSIGHT = "onsight", "Onsight"
    FLASH = "flash", "Flash"
    REDPOINT = "redpoint", "Redpoint"
    PINKPOINT = "pinkpoint", "Pinkpoint"
    CLEAN = "clean", "Clean"
    DOGGED = "dogged", "Dogged"
    LEAD_SOLO = "lead_solo", "Lead solo"
    ROPED_SOLO = "roped_solo", "Roped solo"
    WORKING = "working", "Working"
    RETREAT = "retreat", "Retreat"
    ATTEMPT = "attempt", "Attempt"
    DAB = "dab", "Dab"
    REPEAT = "repeat", "Repeat"
    TICK = "tick", "Tick"


# The first Discipline listed for a Route type is the one offered by default.
INDOOR_DISCIPLINES_BY_ROUTE_TYPE = {
    RouteType.BOULDER: [Discipline.BOULDER],
    RouteType.TOP_ROPE: [Discipline.TOP_ROPE],
    RouteType.SPORT: [Discipline.SPORT, Discipline.TOP_ROPE],
}

OUTDOOR_DISCIPLINES_BY_ROUTE_TYPE = {
    RouteType.BOULDER: [Discipline.BOULDER],
    # A sport Route can be led on gear; a trad Route cannot be led on bolts.
    RouteType.SPORT: [
        Discipline.SPORT, Discipline.TRAD, Discipline.SECOND, Discipline.TOP_ROPE,
    ],
    RouteType.TRAD: [Discipline.TRAD, Discipline.SECOND, Discipline.TOP_ROPE],
}  # fmt: skip

INDOOR_RESULTS_BY_DISCIPLINE = {
    Discipline.BOULDER: [
        Result.ONSIGHT, Result.FLASH, Result.WORKING, Result.ATTEMPT, Result.DAB,
        Result.TICK, Result.REPEAT,
    ],
    Discipline.TOP_ROPE: [
        Result.ONSIGHT, Result.FLASH, Result.DOGGED, Result.WORKING, Result.ATTEMPT,
        Result.TICK,
    ],
    Discipline.SPORT: [
        Result.ONSIGHT, Result.FLASH, Result.REDPOINT, Result.DOGGED, Result.WORKING,
        Result.ATTEMPT, Result.TICK,
    ],
}  # fmt: skip

_OUTDOOR_LEAD_RESULTS = [
    Result.ONSIGHT, Result.FLASH, Result.REDPOINT, Result.PINKPOINT, Result.DOGGED,
    Result.LEAD_SOLO, Result.WORKING, Result.RETREAT, Result.ATTEMPT, Result.TICK,
]  # fmt: skip
OUTDOOR_RESULTS_BY_DISCIPLINE = {
    Discipline.BOULDER: [
        Result.ONSIGHT, Result.FLASH, Result.WORKING, Result.ATTEMPT, Result.DAB,
        Result.TICK,
    ],
    Discipline.TOP_ROPE: [
        Result.ONSIGHT, Result.FLASH, Result.CLEAN, Result.DOGGED, Result.ROPED_SOLO,
        Result.ATTEMPT, Result.TICK,
    ],
    Discipline.SPORT: _OUTDOOR_LEAD_RESULTS,
    Discipline.TRAD: _OUTDOOR_LEAD_RESULTS,
    Discipline.SECOND: [
        Result.ONSIGHT, Result.FLASH, Result.CLEAN, Result.DOGGED, Result.ATTEMPT,
        Result.TICK,
    ],
}  # fmt: skip


class Route(models.Model):
    """Shared fields and rules of a climb that can be attempted again (abstract)."""

    name = models.CharField(max_length=200)
    grade = models.CharField(max_length=20, blank=True)
    grade_system = models.CharField(max_length=10, choices=GradeSystem, blank=True)
    route_type = models.CharField(max_length=10, choices=RouteType)
    stars = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(3)],
    )
    length_m = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )
    description = models.TextField(blank=True)
    style = models.CharField(max_length=50, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    edit_url_name: ClassVar[str]

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return self.name

    @property
    def edit_url(self) -> str:
        return reverse(self.edit_url_name, args=[self.pk])

    def save(self, *args, **kwargs):
        self.apply_default_grade_system()
        super().save(*args, **kwargs)

    def apply_default_grade_system(self) -> None:
        if not self.grade_system and self.route_type in DEFAULT_GRADE_SYSTEM:
            self.grade_system = DEFAULT_GRADE_SYSTEM[RouteType(self.route_type)]

    def clean(self) -> None:
        self.apply_default_grade_system()
        if not self.grade:
            raise ValidationError({"grade": "A grade is required."})
        if self.grade not in GRADES_BY_SYSTEM.get(self.grade_system, []):
            raise ValidationError(
                {
                    "grade": f"{self.grade} is not a "
                    f"{self.get_grade_system_display()} grade."  # pyright: ignore[reportAttributeAccessIssue]
                }
            )


class IndoorRoute(Route):
    """A Route at a Gym. Names repeat after resets, so they are not unique."""

    edit_url_name = "route_edit"

    route_type = models.CharField(max_length=10, choices=INDOOR_ROUTE_TYPE_CHOICES)
    gym = models.ForeignKey(Gym, on_delete=models.PROTECT, related_name="routes")
    setter = models.CharField(max_length=100, blank=True)
    hold_colour = models.CharField(max_length=50, blank=True)
    date_set = models.DateField(null=True, blank=True)
    rope_number = models.CharField(max_length=20, blank=True)
    bolts = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )
    area = models.CharField(max_length=100, blank=True)

    @property
    def place(self) -> Gym:
        return self.gym

    def clean(self) -> None:
        errors: dict[str, str | list[str]] = {}
        try:
            super().clean()
        except ValidationError as error:
            errors.update(error.message_dict)
        kind = RouteType(self.route_type) if self.route_type else None
        if self.rope_number and kind == RouteType.BOULDER:
            errors["rope_number"] = "A boulder has no rope number."
        if self.bolts is not None and kind != RouteType.SPORT:
            errors["bolts"] = "Bolts only apply to sport Routes."
        if self.area and kind != RouteType.BOULDER:
            errors["area"] = "Area only applies to boulders."
        if errors:
            raise ValidationError(errors)


class Aspect(models.TextChoices):
    """The way a Route faces."""

    NORTH = "N", "N"
    NORTH_EAST = "NE", "NE"
    EAST = "E", "E"
    SOUTH_EAST = "SE", "SE"
    SOUTH = "S", "S"
    SOUTH_WEST = "SW", "SW"
    WEST = "W", "W"
    NORTH_WEST = "NW", "NW"


class OutdoorRoute(Route):
    """A Route at a Crag. Its name is unique within the Crag, ignoring case."""

    edit_url_name = "outdoor_route_edit"

    route_type = models.CharField(max_length=10, choices=OUTDOOR_ROUTE_TYPE_CHOICES)
    crag = models.ForeignKey(Crag, on_delete=models.PROTECT, related_name="routes")
    first_ascensionist = models.CharField(max_length=200, blank=True)
    # When only the year is known, 1 January of that year.
    first_ascent_date = models.DateField(null=True, blank=True)
    aspect = models.CharField(max_length=2, choices=Aspect, blank=True)
    bolts = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )

    class Meta(Route.Meta):
        abstract = False
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "crag",
                name="outdoorroute_name_unique_per_crag_ignoring_case",
                violation_error_message=(
                    "A Route with this name already exists at this Crag."
                ),
            )
        ]

    @property
    def place(self) -> Crag:
        return self.crag

    def clean(self) -> None:
        errors: dict[str, str | list[str]] = {}
        try:
            super().clean()
        except ValidationError as error:
            errors.update(error.message_dict)
        if self.bolts is not None and self.route_type != RouteType.SPORT:
            errors["bolts"] = "Bolts only apply to sport Routes."
        if errors:
            raise ValidationError(errors)


class Ascent(models.Model):
    """Shared fields and rules of one attempt-or-completion of a Route (abstract).

    Concrete subclasses add `session` and `route`, and say which Disciplines suit
    each Route type and which Results suit each Discipline.
    """

    kind: ClassVar[str]
    # The prefix of this kind's edit and delete URL names.
    url_prefix: ClassVar[str]
    disciplines_by_route_type: ClassVar[dict[RouteType, list[Discipline]]]
    results_by_discipline: ClassVar[dict[Discipline, list[Result]]]

    # Blank means "the Session's start date": see `clean_date`.
    date = models.DateField(blank=True)
    discipline = models.CharField(max_length=10, choices=Discipline)
    result = models.CharField(max_length=10, choices=Result)
    rests = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["date", "created_at", "id"]

    @property
    def edit_url(self) -> str:
        return reverse(f"{self.url_prefix}ascent_edit", args=[self.pk])

    @property
    def delete_url(self) -> str:
        return reverse(f"{self.url_prefix}ascent_delete", args=[self.pk])

    def clean_date(self, session: Session) -> dict[str, str]:
        """Default the date to the Session's start; it must lie within its dates."""
        if self.date is None:
            self.date = session.date
        if not session.date <= self.date <= session.last_date:
            return {"date": f"The date must be within the Session ({session})."}
        return {}

    def clean_discipline_result_rests(self, route: Route) -> dict[str, str]:
        errors: dict[str, str] = {}
        allowed = self.disciplines_by_route_type.get(RouteType(route.route_type), [])
        if self.discipline not in allowed:
            errors["discipline"] = (
                f"{self.get_discipline_display()} does not suit a "  # pyright: ignore[reportAttributeAccessIssue]
                f"{route.get_route_type_display().lower()} Route."  # pyright: ignore[reportAttributeAccessIssue]
            )
        elif self.result not in self.results_by_discipline[Discipline(self.discipline)]:
            errors["result"] = (
                f"{self.get_result_display()} is not a result for "  # pyright: ignore[reportAttributeAccessIssue]
                f"{self.get_discipline_display().lower()}."  # pyright: ignore[reportAttributeAccessIssue]
            )
        if self.result != Result.DOGGED:
            self.rests = None
        elif self.rests is not None and self.rests < 1:
            errors["rests"] = "Rests must be a positive whole number."
        return errors

    def save(self, *args, **kwargs):
        if self.date is None:
            self.date = self.session.date  # pyright: ignore[reportAttributeAccessIssue]
        super().save(*args, **kwargs)

    def clean(self) -> None:
        errors = self.clean_date(self.session)  # pyright: ignore[reportAttributeAccessIssue]
        errors.update(self.clean_discipline_result_rests(self.route))  # pyright: ignore[reportAttributeAccessIssue]
        if errors:
            raise ValidationError(errors)


class IndoorAscent(Ascent):
    kind = "indoor"
    url_prefix = ""
    disciplines_by_route_type = INDOOR_DISCIPLINES_BY_ROUTE_TYPE
    results_by_discipline = INDOOR_RESULTS_BY_DISCIPLINE

    session = models.ForeignKey(
        Session, on_delete=models.CASCADE, related_name="ascents"
    )
    route = models.ForeignKey(
        IndoorRoute, on_delete=models.PROTECT, related_name="ascents"
    )

    class Meta(Ascent.Meta):
        abstract = False


class OutdoorAscent(Ascent):
    kind = "outdoor"
    url_prefix = "outdoor_"
    disciplines_by_route_type = OUTDOOR_DISCIPLINES_BY_ROUTE_TYPE
    results_by_discipline = OUTDOOR_RESULTS_BY_DISCIPLINE

    session = models.ForeignKey(
        Session, on_delete=models.CASCADE, related_name="outdoor_ascents"
    )
    route = models.ForeignKey(
        OutdoorRoute, on_delete=models.PROTECT, related_name="ascents"
    )
    climbed_with = models.CharField(max_length=200, blank=True)

    class Meta(Ascent.Meta):
        abstract = False
