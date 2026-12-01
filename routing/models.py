from django.db import models


class FuelStation(models.Model):
    """One truck stop from the OPIS price file, geocoded to its town's coordinates."""

    opis_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField()
    # Some stations appear on several rows with different prices; we keep the lowest.
    price = models.DecimalField(max_digits=8, decimal_places=5)
    latitude = models.FloatField(null=True)
    longitude = models.FloatField(null=True)
    geocode_source = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["opis_id"]

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state}) ${self.price}"
