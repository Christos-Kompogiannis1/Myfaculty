from curricula.models import Department
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from .base import DepartmentScopedModel, DepartmentScopedQuery


class Room(DepartmentScopedModel):
    name = models.CharField(max_length=100)
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="rooms"
    )
    capacity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    is_lab = models.BooleanField(default=False)
    active = models.BooleanField(default=True)

    objects = DepartmentScopedQuery.as_manager()

    class Meta:
        ordering = ["name"]
        unique_together = ("department", "name")

    def kind(self):
        return _("Εργαστηριακή") if self.is_lab else _("Κανονική")

    def __str__(self):
        return f"{self.name} ({self.capacity})"
