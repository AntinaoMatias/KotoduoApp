from django.urls import path, include
from kotoduoapp import views

urlpatterns = [
    path('', views.index, name='index'),
]