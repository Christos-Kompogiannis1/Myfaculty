import datetime

from core.forms import GenericForm, GenericModelForm
from curricula.models import StudyProgram
from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from ..models import DAY_CHOICES, ProgramTimeWindow
from .common import time_input

WINDOW_LABELS = {
    "program_type": _("Τύπος προγράμματος"),
    "program": _("ή συγκεκριμένο πρόγραμμα"),
    "day": _("Ημέρα"),
    "start_time": _("Από"),
    "end_time": _("Έως"),
}


class WindowGenerateForm(GenericForm):
    """Δημιουργεί έναν κανόνα για πολλές ημέρες μαζί (μία εγγραφή ανά ημέρα)."""

    submit_button_text = _("Δημιουργία κανόνα")
    submit_button_icon = "add_circle"

    program_type = forms.ChoiceField(
        label=_("Τύπος προγράμματος"),
        required=False,
        choices=[("", "---------")] + list(StudyProgram.STUDY_CHOICES.items()),
    )
    program = forms.ModelChoiceField(
        label=_("ή συγκεκριμένο πρόγραμμα"),
        required=False,
        queryset=StudyProgram.objects.none(),
    )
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
        self.fields["program"].queryset = StudyProgram.objects.filter(
            department=timetable.department
        )

    def clean(self):
        data = super().clean()
        program_type, program = data.get("program_type"), data.get("program")
        if bool(program_type) == bool(program):
            raise ValidationError(
                _(
                    "Διάλεξε είτε τύπο προγράμματος είτε συγκεκριμένο πρόγραμμα (όχι και τα δύο)."
                )
            )
        start, end = data.get("start_time"), data.get("end_time")
        if start and end and end <= start:
            self.add_error("end_time", _("Η λήξη πρέπει να είναι μετά την έναρξη."))
        return data

    def save(self):
        data = self.cleaned_data
        created = 0
        for day in sorted(int(d) for d in data["days"]):
            obj, was_created = ProgramTimeWindow.objects.get_or_create(
                timetable=self.timetable,
                program_type=data["program_type"] or "",
                program=data["program"],
                day=day,
                start_time=data["start_time"],
                end_time=data["end_time"],
            )
            created += was_created
        return created


class ProgramTimeWindowForm(GenericModelForm):
    """Επεξεργασία ενός κανόνα (μία ημέρα)."""

    class Meta:
        model = ProgramTimeWindow
        labels = WINDOW_LABELS
        fields = ["program_type", "program", "day", "start_time", "end_time"]
        widgets = {"start_time": time_input(), "end_time": time_input()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["program"].queryset = StudyProgram.objects.filter(
            department=self.instance.timetable.department
        )
