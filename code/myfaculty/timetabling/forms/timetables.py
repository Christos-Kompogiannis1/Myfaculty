import datetime

from core.forms import GenericForm, GenericModelForm
from curricula.models import Department
from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from ..models import DAY_CHOICES, Timetable
from .common import departments_for, minutes_between, time_input

TIMETABLE_LABELS = {
    "start_year": _("Έτος έναρξης (π.χ. 2026 για 2026-27)"),
    "period": _("Περίοδος"),
    "deadline": _("Προθεσμία δηλώσεων"),
}


class TimetableCreateForm(GenericForm):
    submit_button_text = _("Δημιουργία ωρολογίου")
    submit_button_icon = "add_circle"

    department = forms.ModelChoiceField(
        label=_("Τμήμα"), queryset=Department.objects.none()
    )
    start_year = forms.IntegerField(
        label=TIMETABLE_LABELS["start_year"], min_value=2000, max_value=2100
    )
    period = forms.ChoiceField(label=_("Περίοδος"), choices=Timetable.PERIOD_CHOICES)
    deadline = forms.DateField(
        label=TIMETABLE_LABELS["deadline"],
        required=False,
        help_text=_(
            "Μέχρι πότε μπορούν οι διδάσκοντες να υποβάλουν διαθεσιμότητα (προαιρετικό)."
        ),
    )
    slot_minutes = forms.IntegerField(
        label=_("Διάρκεια slot (λεπτά)"),
        min_value=15,
        max_value=240,
        initial=60,
        help_text=_(
            "Το μικρότερο χρονικό βήμα του ωρολογίου. Κάθε διάλεξη καλύπτει ένα ή περισσότερα slots."
        ),
    )
    days = forms.MultipleChoiceField(
        label=_("Ημέρες"),
        choices=DAY_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        initial=["0", "1", "2", "3", "4"],
    )
    start_time = forms.TimeField(
        label=_("Από"), required=False, initial=datetime.time(8, 0), widget=time_input()
    )
    end_time = forms.TimeField(
        label=_("Έως"),
        required=False,
        initial=datetime.time(22, 0),
        widget=time_input(),
    )
    copy_from = forms.ModelChoiceField(
        label=_("Ή αντιγραφή ωραρίου και κανόνων από άλλο ωρολόγιο"),
        required=False,
        queryset=Timetable.objects.none(),
        help_text=_(
            "Αν διαλέξεις, τα slots και οι κανόνες ωραρίου αντιγράφονται και τα πεδία ημέρες/ώρες αγνοούνται."
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        departments = departments_for(self.user)
        self.fields["department"].queryset = departments
        self.fields["copy_from"].queryset = Timetable.objects.filter(
            department__in=departments
        )
        self.fields["start_year"].initial = timezone.localdate().year

    def clean(self):
        data = super().clean()
        department, year, period = (
            data.get("department"),
            data.get("start_year"),
            data.get("period"),
        )
        if department and year and period:
            if Timetable.objects.filter(
                department=department, start_year=year, period=period
            ).exists():
                raise ValidationError(_("Υπάρχει ήδη ωρολόγιο για αυτή την περίοδο."))

        copy_from = data.get("copy_from")
        if copy_from:
            if department and copy_from.department_id != department.id:
                self.add_error("copy_from", _("Το ωρολόγιο ανήκει σε άλλο τμήμα."))
            return data

        days, start, end = (
            data.get("days"),
            data.get("start_time"),
            data.get("end_time"),
        )
        slot_minutes = data.get("slot_minutes")
        if not days:
            self.add_error(
                "days",
                _("Διάλεξε τουλάχιστον μία ημέρα (ή αντιγραφή από άλλο ωρολόγιο)."),
            )
        if not start:
            self.add_error("start_time", _("Συμπλήρωσε ώρα έναρξης."))
        if not end:
            self.add_error("end_time", _("Συμπλήρωσε ώρα λήξης."))
        if start and end and slot_minutes:
            if end <= start:
                self.add_error("end_time", _("Η λήξη πρέπει να είναι μετά την έναρξη."))
            elif minutes_between(start, end) < slot_minutes:
                self.add_error("end_time", _("Το διάστημα δεν χωράει ούτε ένα slot."))
        return data

    @transaction.atomic
    def save(self):
        data = self.cleaned_data
        copy_from = data["copy_from"]
        timetable = Timetable.objects.create(
            department=data["department"],
            start_year=data["start_year"],
            period=data["period"],
            slot_minutes=copy_from.slot_minutes if copy_from else data["slot_minutes"],
            deadline=data["deadline"],
        )
        if copy_from:
            timetable.copy_from(copy_from)
        else:
            timetable.generate_slots(
                sorted(int(d) for d in data["days"]),
                data["start_time"],
                data["end_time"],
            )
        return timetable


class TimetableForm(GenericModelForm):
    """Επεξεργασία ωρολογίου (το τμήμα, η διάρκεια slot και η κατάσταση δεν αλλάζουν από εδώ)."""

    class Meta:
        model = Timetable
        labels = TIMETABLE_LABELS
        fields = ["start_year", "period", "deadline"]

    def clean(self):
        data = super().clean()
        year, period = data.get("start_year"), data.get("period")
        if year and period:
            clash = Timetable.objects.filter(
                department=self.instance.department, start_year=year, period=period
            ).exclude(pk=self.instance.pk)
            if clash.exists():
                raise ValidationError(_("Υπάρχει ήδη ωρολόγιο για αυτή την περίοδο."))
        return data


class SlotGenerateForm(GenericForm):
    submit_button_text = _("Δημιουργία slots")
    submit_button_icon = "add_circle"

    days = forms.MultipleChoiceField(
        label=_("Ημέρες"),
        choices=DAY_CHOICES,
        widget=forms.CheckboxSelectMultiple,
        initial=["0", "1", "2", "3", "4"],
    )
    start_time = forms.TimeField(
        label=_("Από"), initial=datetime.time(8, 0), widget=time_input()
    )
    end_time = forms.TimeField(
        label=_("Έως"), initial=datetime.time(22, 0), widget=time_input()
    )

    def __init__(self, *args, timetable=None, **kwargs):
        self.timetable = timetable
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        start, end = data.get("start_time"), data.get("end_time")
        if start and end and minutes_between(start, end) < self.timetable.slot_minutes:
            self.add_error("end_time", _("Το διάστημα δεν χωράει ούτε ένα slot."))
        return data

    def save(self):
        data = self.cleaned_data
        days = sorted(int(d) for d in data["days"])
        return self.timetable.generate_slots(days, data["start_time"], data["end_time"])
