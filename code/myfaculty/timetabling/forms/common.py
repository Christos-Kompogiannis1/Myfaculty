from curricula.models import Department
from django import forms
from django.db.models import Q
from scopes.utils import get_secreteriat_scope

from ..models import DAY_CHOICES

DAY_NAMES = dict(DAY_CHOICES)


def time_input():
    return forms.TimeInput(format="%H:%M", attrs={"type": "time"})


def minutes_between(start, end):
    return (end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)


def departments_for(user):
    scope = get_secreteriat_scope(user)
    return Department.objects.filter(
        Q(id__in=scope["departments"].values("id"))
        | Q(id__in=scope["programs"].values("department"))
    )
