from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from myprofile.models import StaffMember


class TeacherSubmission(models.Model):
    """Κατάσταση δήλωσης ενός διδάσκοντα για ένα ωρολόγιο."""

    PENDING = "pending"
    NOTIFIED = "notified"
    SUBMITTED = "submitted"
    STATUS_CHOICES = [
        (PENDING, _("Δεν έχει υποβάλει")),
        (NOTIFIED, _("Ειδοποιήθηκε")),
        (SUBMITTED, _("Υπέβαλε")),
    ]

    timetable = models.ForeignKey(
        "Timetable", on_delete=models.CASCADE, related_name="submissions"
    )
    staffmember = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE, related_name="submissions"
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    notified_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    comment = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["staffmember__surname", "staffmember__given_name"]
        unique_together = ("timetable", "staffmember")

    def mark_submitted(self):
        self.status = self.SUBMITTED
        self.submitted_at = timezone.now()
        self.save(update_fields=["status", "submitted_at"])

    def name(self):
        return self.staffmember.display_name or str(self.staffmember)

    def status_label(self):
        return self.get_status_display()

    def submitted_text(self):
        if not self.submitted_at:
            return "—"
        return timezone.localtime(self.submitted_at).strftime("%d/%m/%Y %H:%M")

    def timetable_label(self):
        return self.timetable.label()

    def deadline_text(self):
        return self.timetable.deadline_text()

    def __str__(self):
        return f"{self.name()} · {self.timetable.label()}"


class SlotAvailability(models.Model):
    """Ένα slot στο οποίο ο διδάσκων δηλώνει διαθεσιμότητα.
    Χωρίς εγγραφή = δεν είναι διαθέσιμος. preferred=True = το προτιμά."""

    slot = models.ForeignKey(
        "TimeSlot", on_delete=models.CASCADE, related_name="availabilities"
    )
    staffmember = models.ForeignKey(
        StaffMember, on_delete=models.CASCADE, related_name="slot_availabilities"
    )
    preferred = models.BooleanField(default=False)

    class Meta:
        unique_together = ("slot", "staffmember")

    def __str__(self):
        return f"{self.staffmember} {self.slot}{' ★' if self.preferred else ''}"
