#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate

python manage.py shell << 'PY'
from savanna.models import Usuario, PuntoVenta
for nombre in ['Heladeria', 'Restaurant', 'Peluches', 'Tirolesa']:
    PuntoVenta.objects.get_or_create(nombre=nombre)

PuntoVenta.objects.filter(nombre='Entretenimientos').delete()

p = PuntoVenta.objects.get(nombre='Heladeria')
p2 = PuntoVenta.objects.get(nombre='Restaurant')
u, _ = Usuario.objects.get_or_create(username='cajero1', defaults={'nombre': 'Cajero Uno', 'rol': 'CAJERO', 'punto_venta': p})
u.set_password('1234')
u.save()
a, _ = Usuario.objects.get_or_create(username='admin', defaults={'nombre': 'Admin', 'rol': 'ADMIN', 'punto_venta': p2})
a.set_password('admin123')
a.save()
print("Usuarios y puntos listos")
PY