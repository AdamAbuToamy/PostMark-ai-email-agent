from django.urls import path
from . import views
from .monitor import status
urlpatterns = [path('', views.home), path('login/', views.OwnerLogin.as_view()),
    path('logout/', views.OwnerLogout.as_view()), path('auth/verify', views.verify), path('health', views.health),path('monitor/status',status)]
