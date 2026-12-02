from django.urls import path

from . import views

urlpatterns = [
    path("", views.chat_page, name="chat"),
    path("dashboard.html", views.dashboard_page, name="dashboard"),
    path("experiments.html", views.experiments_page, name="experiments"),
    path("schema.html", views.schema_page, name="schema"),
    path("sql.html", views.sql_page, name="sql"),
    path("api/chat", views.api_chat),
    path("api/schema", views.api_schema),
    path("api/sql", views.api_sql),
    path("api/insights/<str:kind>", views.api_insights),
    path("api/experiments", views.api_experiments),
    path("api/experiments/decode", views.api_decode),
    path("api/experiments/<str:code>", views.api_experiment_detail),
    path("api/health", views.api_health),
]
