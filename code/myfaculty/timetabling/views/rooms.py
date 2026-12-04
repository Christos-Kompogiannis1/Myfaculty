from core.views import (
    ScopedDeleteView,
    ScopedSecCreateView,
    ScopedSecListView,
    ScopedSecUpdateView,
)
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.utils.translation import gettext_lazy as _

from ..forms import RoomForm
from ..models import Room
from .common import DepartmentSecretariatMixin


class RoomList(DepartmentSecretariatMixin, ScopedSecListView):
    model = Room
    table_id = "rooms"
    table_title = _("Αίθουσες")
    table_order = '[[0, "asc"]]'
    create_text = _("Νέα αίθουσα")
    create_url = "timetabling:room_create"
    update_url = "timetabling:room_update"
    empty_text = _("Δεν έχουν καταχωρηθεί αίθουσες")
    fields = ["name", "department", "capacity", "kind"]
    headers = {
        "name": _("Όνομα"),
        "department": _("Τμήμα"),
        "capacity": _("Χωρητικότητα"),
        "kind": _("Τύπος"),
    }


class RoomCreate(DepartmentSecretariatMixin, ScopedSecCreateView):
    model = Room
    form_class = RoomForm
    success_url = "timetabling:room_list"
    headline = _("Νέα αίθουσα")


class RoomUpdate(DepartmentSecretariatMixin, ScopedSecUpdateView):
    model = Room
    form_class = RoomForm
    success_url = "timetabling:room_list"
    headline = _("Στοιχεία αίθουσας")
    delete_url = "timetabling:room_delete"


class RoomDelete(
    LoginRequiredMixin,
    DepartmentSecretariatMixin,
    UserPassesTestMixin,
    ScopedDeleteView,
):
    model = Room
    success_url = "timetabling:room_list"
