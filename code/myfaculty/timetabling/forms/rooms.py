from core.forms import GenericModelForm
from django.utils.translation import gettext_lazy as _

from ..models import Room
from .common import departments_for

ROOM_LABELS = {
    "name": _("Όνομα αίθουσας"),
    "department": _("Τμήμα"),
    "capacity": _("Χωρητικότητα (θέσεις)"),
    "is_lab": _("Εργαστηριακή αίθουσα"),
    "active": _("Ενεργή"),
}


class RoomForm(GenericModelForm):
    class Meta:
        model = Room
        labels = ROOM_LABELS
        fields = ["name", "department", "capacity", "is_lab", "active"]
        help_texts = {
            "capacity": _(
                "Αριθμός θέσεων. Ο solver τοποθετεί μαθήματα μόνο σε αίθουσες με αρκετές θέσεις."
            ),
            "is_lab": _(
                "Τα εργαστήρια μπαίνουν μόνο σε εργαστηριακές αίθουσες και οι διαλέξεις μόνο σε μη εργαστηριακές."
            ),
            "active": _("Οι ανενεργές αίθουσες δεν χρησιμοποιούνται από τον solver."),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = departments_for(self.user)
