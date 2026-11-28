from django.urls import path
from . import views

urlpatterns = [
    path('', views.home_view, name='home'),
    path('devices/', views.devices_view, name='devices'),
    path('devices/live/', views.devices_live, name='devices_live'),
    path('dashboard/alerts/', views.alerts_view, name='alerts'),
    path('dashboard/alerts/<int:alert_id>/resolve/', views.alert_resolve_view, name='alert_resolve'),
    path('devices/add/', views.device_add_view, name='device_add'),
    path('devices/<str:device_id>/delete/', views.device_delete_view, name='device_delete'),
]