from django import forms
from django.utils.translation import gettext_lazy as _

from ..models import Room, TimeSlot


class PlacementForm(forms.Form):
    session = forms.ModelChoiceField(queryset=None, label=_("Συνεδρία"))
    slot = forms.ModelChoiceField(queryset=None, label=_("Ημέρα και ώρα έναρξης"))
    room = forms.ModelChoiceField(queryset=None, label=_("Αίθουσα"))

    def __init__(self, *args, timetable, **kwargs):
        super().__init__(*args, **kwargs)
        placed = set(timetable.entries.values_list("session_id", flat=True))
        sessions = (
            timetable.sessions.select_related("course", "course__program")
            .prefetch_related("instructors")
            .order_by(
                "course__program_id",
                "course__semester",
                "course__code_gr",
                "kind",
                "group_no",
            )
        )
        self.fields["session"].queryset = sessions
        self.fields["session"].label_from_instance = lambda s: "{}{}".format(
            s,
            " ✓" if s.pk in placed else "",
        )
        self.fields["slot"].queryset = TimeSlot.objects.filter(
            timetable=timetable, blocked=False
        ).order_by("day", "start_time")
        self.fields["slot"].label_from_instance = lambda s: "{} {}".format(
            s.get_day_display(),
            s.start_time.strftime("%H:%M"),
        )
        self.fields["room"].queryset = Room.objects.filter(
            department=timetable.department, active=True
        ).order_by("is_lab", "name")
        self.fields["room"].label_from_instance = lambda r: "{} ({}{})".format(
            r.name,
            r.capacity,
            ", " + str(_("εργαστήριο")) if r.is_lab else "",
        )
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-select"
        self.fields["session"].help_text = _(
            "Με ✓ σημειώνονται οι συνεδρίες που έχουν ήδη θέση· αν επιλέξεις μία από αυτές, μετακινείται."
        )
        self.fields["slot"].help_text = _(
            "Η συνεδρία καταλαμβάνει τα επόμενα slots ανάλογα με τη διάρκειά της."
        )
