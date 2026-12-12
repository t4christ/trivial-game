from django.urls import path
from django.views.generic import RedirectView

from . import staff, views

urlpatterns = [
    path('', views.home, name='home'),
    path('register/', views.register, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('complete-profile/', views.complete_profile, name='complete_profile'),
    path('terms/', views.terms, name='terms'),
    path('play/<slug:mode>/', views.play, name='play'),
    path('play/<slug:mode>/start/', views.start, name='start'),
    path('game/<uuid:game_id>/submit/', views.submit, name='submit'),
    path('game/<uuid:game_id>/', views.result, name='result'),

    path('staff/', staff.dashboard, name='staff_dashboard'),
    path('staff/questions/', staff.questions, name='staff_questions'),
    path('staff/questions/add/', staff.question_edit, name='staff_question_add'),
    path('staff/questions/<int:pk>/', staff.question_edit, name='staff_question_edit'),
    path('staff/questions/<int:pk>/toggle/', staff.question_toggle, name='staff_question_toggle'),
    path('staff/questions/upload/', staff.question_upload, name='staff_question_upload'),
    path('staff/questions/template/', staff.question_template, name='staff_question_template'),
    path('staff/numbers/', staff.numbers, name='staff_numbers'),
    path('staff/numbers/<int:pk>/remove/', staff.number_remove, name='staff_number_remove'),
    path('staff/players/', staff.players, name='staff_players'),
    path('staff/winners/', staff.winners, name='staff_winners'),
    path('staff/winners/<int:pk>/', staff.winner_update, name='staff_winner_update'),
    path('staff/settings/', staff.settings_view, name='staff_settings'),

    # Old bookmarks: the previous game modes were replaced by Easy, Medium and Hard.
    path('recharge/<path:rest>', RedirectView.as_view(url='/')),
    path('jamb/<path:rest>', RedirectView.as_view(url='/')),
]
