from core.models import TrackedModel
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from scopes.models import ScopedModelPrg, ScopedQueryPrg

DAY_CHOICES = [
    (0, _("Δευτέρα")),
    (1, _("Τρίτη")),
    (2, _("Τετάρτη")),
    (3, _("Πέμπτη")),
    (4, _("Παρασκευή")),
    (5, _("Σάββατο")),
    (6, _("Κυριακή")),
]


class DepartmentScopedQuery(ScopedQueryPrg):
    def scope_filter(self, scope):
        # Η γραμματεία προγράμματος έχει κενό scope['departments'],
        # γι' αυτό βρίσκουμε και το τμήμα από τα προγράμματά της.
        return self.filter(
            Q(department__in=scope["departments"])
            | Q(department__in=scope["programs"].values("department"))
        )


class DepartmentScopedModel(ScopedModelPrg, TrackedModel):
    """Βάση για μοντέλα με πεδίο `department` (το ScopedModelPrg υποθέτει `program`)."""

    class Meta:
        abstract = True

    def scope_query(self, scope):
        return (
            scope["departments"].filter(id=self.department_id).exists()
            or scope["programs"].filter(department_id=self.department_id).exists()
        )
