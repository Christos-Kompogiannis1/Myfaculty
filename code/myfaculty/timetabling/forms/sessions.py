from core.forms import GenericModelForm
from django import forms
from django.utils.translation import gettext_lazy as _

from ..models import CourseSession


class SessionForm(GenericModelForm):
    """Επιλογή διδασκόντων συνεδρίας, μόνο από το assigned_to του μαθήματος."""

    class Meta:
        model = CourseSession
        labels = {"instructors": _("Διδάσκοντες")}
        fields = ["instructors"]
        widgets = {"instructors": forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["instructors"]
        course = self.instance.course
        source = course.assigned_to.all()
        if self.instance.kind == CourseSession.LAB:
            lab = course.lab_courses.filter(number=self.instance.group_no).first()
            if lab and lab.assigned_to.exists():
                source = lab.assigned_to.all()
                field.help_text = _(
                    "Μόνο από τους διδάσκοντες του τμήματος εργαστηρίου."
                )
        field.queryset = source.order_by("surname", "given_name")
        field.required = True
        if not field.help_text:
            field.help_text = _(
                "Μόνο από τους διδάσκοντες του μαθήματος (πεδίο «Ανάθεση»)."
            )
