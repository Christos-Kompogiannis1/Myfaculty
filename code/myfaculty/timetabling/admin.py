from django.contrib import admin

from .models import (
    CohortSize,
    CourseSession,
    ProgramTimeWindow,
    Room,
    SlotAvailability,
    TeacherSubmission,
    TimeSlot,
    Timetable,
    TimetableEntry,
)

admin.site.register(Room)
admin.site.register(Timetable)
admin.site.register(TimeSlot)
admin.site.register(ProgramTimeWindow)
admin.site.register(TeacherSubmission)
admin.site.register(SlotAvailability)
admin.site.register(CourseSession)
admin.site.register(TimetableEntry)
admin.site.register(CohortSize)
