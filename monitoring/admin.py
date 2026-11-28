from django.contrib import admin
from .models import DeviceeReading , Alert, DailyConsumption

admin.site.register(DeviceeReading)
admin.site.register(Alert) 
admin.site.register(DailyConsumption) 