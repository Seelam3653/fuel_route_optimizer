from django.db import models


class FuelStation(models.Model):
    """Represents a truck stop / fuel station with geocoded coordinates."""
    opis_id = models.IntegerField(db_index=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=10)
    rack_id = models.CharField(max_length=20, blank=True)
    retail_price = models.FloatField()
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=['latitude', 'longitude']),
            models.Index(fields=['state']),
        ]

    def __str__(self):
        return f"{self.name} – {self.city}, {self.state} (${self.retail_price:.3f}/gal)"
