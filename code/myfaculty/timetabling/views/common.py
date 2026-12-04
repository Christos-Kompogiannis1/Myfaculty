from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.translation import gettext as _
from myprofile.checks import (
    is_department_secreteriat,
    is_internal_staff_member,
    is_secreteriat,
)
from myprofile.models import StaffMember
from scopes.utils import get_secreteriat_scope

from ..models import DAY_CHOICES

DAY_NAMES = dict(DAY_CHOICES)


def get_scoped(request, model, pk):
    obj = get_object_or_404(model, pk=pk)
    obj.in_scope_or_403(request.user)
    return obj


def flash_mail(request, sent, skipped):
    text = _("Στάλθηκαν %(n)s email.") % {"n": sent}
    if skipped:
        text += " " + _("Χωρίς διεύθυνση email: %(n)s.") % {"n": skipped}
    request.session["timetabling_mail"] = text


class DepartmentSecretariatMixin:
    """Μόνο η γραμματεία τμήματος. Μπαίνει ΠΡΙΝ από τα UserPassesTestMixin/βάσεις του core."""

    def test_func(self):
        user = self.request.user
        return user.is_authenticated and is_department_secreteriat(user)


class SecretariatMixin:
    """Οποιαδήποτε γραμματεία (τμήματος ή προγράμματος)."""

    def test_func(self):
        user = self.request.user
        return user.is_authenticated and is_secreteriat(user)


class TeacherMixin:
    def test_func(self):
        user = self.request.user
        return user.is_authenticated and is_internal_staff_member(user)

    def staff(self):
        return StaffMember.objects.get(user=self.request.user)


def scope_programs(request, timetable):
    """Τα προγράμματα του τμήματος του ωρολογίου που ανήκουν στο scope του χρήστη."""
    programs = get_secreteriat_scope(request.user)["programs"].filter(
        department=timetable.department
    )
    if not programs.exists():
        raise PermissionDenied
    return programs


def detail_url(pk, tab=None):
    url = reverse("timetabling:timetable_detail", args=[pk])
    return f"{url}?tab={tab}" if tab else url


def flash(request, text):
    """Μήνυμα επιβεβαίωσης για την επόμενη σελίδα (δείχνεται στο timetable_detail)."""
    request.session["timetabling_flash"] = request.session.get(
        "timetabling_flash", []
    ) + [str(text)]
