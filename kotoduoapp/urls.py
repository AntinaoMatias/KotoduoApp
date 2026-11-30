from django.urls import path, include
from kotoduoapp import views

urlpatterns = [
    path("", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("trabajos/", views.lista_trabajos, name="lista_trabajos"),
]