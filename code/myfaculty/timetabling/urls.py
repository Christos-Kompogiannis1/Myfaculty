from django.urls import path

from . import views

app_name = "timetabling"
urlpatterns = [
    path("rooms", views.RoomList.as_view(), name="room_list"),
    path("rooms/new", views.RoomCreate.as_view(), name="room_create"),
    path("rooms/<int:pk>", views.RoomUpdate.as_view(), name="room_update"),
    path("rooms/<int:pk>/delete", views.RoomDelete.as_view(), name="room_delete"),
    path("timetables", views.TimetableList.as_view(), name="timetable_list"),
    path("timetables/new", views.TimetableCreate.as_view(), name="timetable_create"),
    path(
        "timetables/<int:pk>", views.TimetableDetail.as_view(), name="timetable_detail"
    ),
    path(
        "timetables/<int:pk>/edit",
        views.TimetableUpdate.as_view(),
        name="timetable_update",
    ),
    path(
        "timetables/<int:pk>/delete",
        views.TimetableDelete.as_view(),
        name="timetable_delete",
    ),
    path(
        "timetables/<int:pk>/generate",
        views.TimetableGenerate.as_view(),
        name="timetable_generate",
    ),
    path(
        "timetables/<int:pk>/clear",
        views.TimetableClear.as_view(),
        name="timetable_clear",
    ),
    path(
        "timetables/<int:pk>/status/<str:target>",
        views.TimetableStatus.as_view(),
        name="timetable_status",
    ),
    path(
        "timetables/<int:pk>/windows/new",
        views.WindowCreate.as_view(),
        name="window_create",
    ),
    path(
        "timetables/<int:pk>/remind",
        views.SendReminder.as_view(),
        name="timetable_remind",
    ),
    path("timetables/<int:pk>/result", views.EntryList.as_view(), name="entry_list"),
    path("timetables/<int:pk>/solve", views.SolveRun.as_view(), name="solve_run"),
    path("timetables/<int:pk>/schedule", views.ScheduleView.as_view(), name="schedule"),
    path("timetables/<int:pk>/cohorts", views.CohortEdit.as_view(), name="cohort_edit"),
    path("slots/<int:pk>/toggle", views.SlotToggle.as_view(), name="slot_toggle"),
    path("windows/<int:pk>", views.WindowUpdate.as_view(), name="window_update"),
    path("windows/<int:pk>/delete", views.WindowDelete.as_view(), name="window_delete"),
    path("sessions", views.SessionTimetableList.as_view(), name="session_timetables"),
    path(
        "timetables/<int:pk>/sessions", views.SessionList.as_view(), name="session_list"
    ),
    path(
        "timetables/<int:pk>/sessions/sync",
        views.SessionSync.as_view(),
        name="session_sync",
    ),
    path("sessions/<int:pk>", views.SessionUpdate.as_view(), name="session_update"),
    path("availability", views.AvailabilityList.as_view(), name="availability_list"),
    path(
        "availability/<int:pk>",
        views.AvailabilityDetail.as_view(),
        name="availability_detail",
    ),
    path("entries/<int:pk>/lock", views.EntryLock.as_view(), name="entry_lock"),
    path("schedule", views.ScheduleTimetableList.as_view(), name="schedule_timetables"),
    path("my-schedule", views.MyScheduleList.as_view(), name="my_schedules"),
    path("my-schedule/<int:pk>", views.MySchedule.as_view(), name="my_schedule"),
    path(
        "timetables/<int:pk>/schedule/export",
        views.ScheduleExport.as_view(),
        name="schedule_export",
    ),
    path(
        "my-schedule/<int:pk>/export",
        views.MyScheduleExport.as_view(),
        name="my_schedule_export",
    ),
    path(
        "timetables/<int:pk>/schedule/pdf",
        views.SchedulePdf.as_view(),
        name="schedule_pdf",
    ),
    path(
        "my-schedule/<int:pk>/pdf",
        views.MySchedulePdf.as_view(),
        name="my_schedule_pdf",
    ),
    path("timetables/<int:pk>/place", views.EntryPlace.as_view(), name="entry_place"),
    path(
        "timetables/<int:pk>/entries/bulk-lock",
        views.EntryBulkLock.as_view(),
        name="entry_bulk_lock",
    ),
]
