#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate

python manage.py shell << 'PY'
from savanna.models import Usuario, PuntoVenta
p, _ = PuntoVenta.objects.get_or_create(nombre='Heladeria')
p2, _ = PuntoVenta.objects.get_or_create(nombre='Restaurant')
u, _ = Usuario.objects.get_or_create(username='cajero1', defaults={'nombre': 'Cajero Uno', 'rol': 'CAJERO', 'punto_venta': p})
u.set_password('1234')
u.save()
a, _ = Usuario.objects.get_or_create(username='admin', defaults={'nombre': 'Admin', 'rol': 'ADMIN', 'punto_venta': p2})
a.set_password('admin123')
a.save()
print("Usuarios listos")
PY