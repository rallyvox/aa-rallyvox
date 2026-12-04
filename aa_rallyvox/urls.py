from django.urls import include, path

from . import views

app_name = "aa_rallyvox"

module_urls = [
    path("activate/", views.activate, name="activate"),
    path("deactivate/", views.deactivate, name="deactivate"),
    path("alias/", views.alias, name="alias"),
    path("activity/", views.activity, name="activity"),
    path("roster/", views.roster, name="roster"),
    path("alts/", views.alts, name="alts"),
]

urlpatterns = [
    path("rallyvox/", include((module_urls, app_name), namespace=app_name)),
]
